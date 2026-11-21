"""Stream, validate, store, and serve customer photo evidence."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import unicodedata
from collections.abc import AsyncIterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO
from urllib.parse import unquote_to_bytes
from uuid import UUID, uuid4

from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from sqlalchemy.orm import Session

from app.db.models.models import Ticket, TicketEvidence
from app.db.repositories import (
    eligibility_repository,
    evidence_repository,
    message_repository,
    reviewer_repository,
)
from app.domain.clock import Clock
from app.domain.enums import ComplaintCategory, EligibilityOutcome, EvidenceKind
from app.services.message_service import add_evidence_system_message_in_transaction
from app.services.ownership import (
    MAX_DISPLAY_ID_LENGTH,
    MAX_UUID_TEXT_LENGTH,
    NotFoundError,
    evidence_for_customer_ticket,
    order_for_customer_ticket,
    ticket_for_customer,
)
from app.services.policy_params import parse_rule_params, select_primary_policy

if TYPE_CHECKING:
    from python_multipart.multipart import MultipartCallbacks

logger = logging.getLogger(__name__)

MAX_PHOTOS_PER_TICKET = 10
MULTIPART_FRAMING_ALLOWANCE_BYTES = 64 * 1024
MAX_MULTIPART_PARTS = 2
MAX_NON_FILE_FIELD_BYTES = 32
MAX_PART_HEADERS = 4
MAX_PART_HEADER_BYTES = 4096
MAX_MULTIPART_BOUNDARY_BYTES = 200
MAX_REQUEST_CHUNK_BYTES = 64 * 1024
MAX_ORIGINAL_NAME_CHARACTERS = 255
JPEG_PREFIX = b"\xff\xd8\xff"
PNG_PREFIX = b"\x89PNG\r\n\x1a\n"
STORAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}$")
DAMAGE_DESCRIPTION_MINIMUM_CHARACTERS = 20


class EvidenceUploadRejected(Exception):
    """An upload failed a safe client-input check."""


class EvidencePolicyUnavailable(Exception):
    """No unique, valid policy provides this ticket's upload limits."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True)
class UploadContext:
    ticket: Ticket
    max_bytes: int
    allowed_types: tuple[str, ...]


@dataclass(frozen=True)
class StagedUpload:
    temporary_path: Path
    original_filename: str
    declared_content_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class EvidenceDownload:
    evidence: TicketEvidence
    file_handle: BinaryIO


def list_customer_evidence(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    limit: int,
    offset: int,
) -> tuple[tuple[evidence_repository.EvidenceMetadata, ...], int]:
    """Use the shared ownership guard before listing evidence metadata."""
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    return evidence_repository.list_metadata_for_ticket(session, ticket.id, limit, offset)


def capture_damage_description_from_message(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    source_message_id: UUID,
) -> EligibilityOutcome | None:
    """Save adequate customer text as evidence without interpreting its contents."""
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    if ComplaintCategory(ticket.category) is not ComplaintCategory.DAMAGED_ITEM:
        raise ValueError("damage descriptions apply only to damaged-item tickets")
    session.rollback()
    with session.begin():
        locked_ticket = evidence_repository.lock_customer_ticket_by_display_id(
            session, ticket_display_id, customer_id
        )
        if locked_ticket is None:
            raise NotFoundError
        message = evidence_repository.customer_message_for_ticket(
            session, locked_ticket.id, source_message_id
        )
        if message is None:
            raise NotFoundError
        trimmed_length = len(message.body.strip())
        if trimmed_length < DAMAGE_DESCRIPTION_MINIMUM_CHARACTERS:
            return EligibilityOutcome.NEEDS_INFORMATION

        # I keep the original message as untrusted data and link the evidence row to its source.
        evidence_repository.save_description_for_message(
            session,
            ticket_id=locked_ticket.id,
            message=message,
            storage_key=f"message-{message.id.hex}",
            size_bytes=len(message.body.encode("utf-8")),
            sha256=hashlib.sha256(message.body.encode("utf-8")).hexdigest(),
        )
    return None


async def upload_customer_photo(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    evidence_directory: Path,
    content_type: str | None,
    content_length: str | None,
    body_stream: AsyncIterable[bytes],
    clock: Clock,
) -> TicketEvidence:
    """Check access and policy before reading, then commit metadata and message together."""
    context = get_upload_context(session, customer_id, ticket_display_id)
    ticket_id = context.ticket.id
    staged = await parse_multipart_stream(
        body_stream,
        content_type,
        content_length,
        evidence_directory,
        context.max_bytes,
    )
    final_path: Path | None = None
    moved_file = False
    try:
        detected_type = detect_content_type(staged.temporary_path)
        if detected_type not in context.allowed_types:
            raise EvidenceUploadRejected("Only policy-approved photo types are accepted.")
        if staged.declared_content_type != detected_type:
            raise EvidenceUploadRejected("The declared file type does not match its contents.")
        display_name = sanitize_original_filename(staged.original_filename)
        storage_key = uuid4().hex
        base_directory = evidence_directory.resolve()
        final_path = _safe_storage_path(base_directory, storage_key)
        created_at = clock.now_utc()

        # I lock the ticket and recount so simultaneous requests cannot exceed the photo cap.
        session.rollback()
        try:
            with session.begin():
                locked_ticket = evidence_repository.lock_customer_ticket(
                    session, ticket_id, customer_id
                )
                if locked_ticket is None:
                    raise NotFoundError
                if (
                    evidence_repository.count_photos_for_ticket(session, locked_ticket.id)
                    >= MAX_PHOTOS_PER_TICKET
                ):
                    raise EvidenceUploadRejected(
                        "This ticket already has the maximum number of photos."
                    )

                os.rename(staged.temporary_path, final_path)
                moved_file = True
                evidence = TicketEvidence(
                    ticket_id=locked_ticket.id,
                    kind=EvidenceKind.PHOTO.value,
                    storage_key=storage_key,
                    original_name=display_name,
                    content_type=detected_type,
                    size_bytes=staged.size_bytes,
                    sha256=staged.sha256,
                    created_at=created_at,
                )
                session.add(evidence)
                session.flush()
                add_evidence_system_message_in_transaction(
                    session, locked_ticket.id, evidence.id, created_at
                )
                updated = message_repository.advance_ticket_updated_at(
                    session, locked_ticket.id, created_at, customer_id
                )
                if not updated:
                    raise NotFoundError
        except BaseException:
            if moved_file and final_path is not None:
                _remove_file(final_path)
            raise
        return evidence
    finally:
        _remove_file(staged.temporary_path)


def get_upload_context(
    session: Session, customer_id: UUID, ticket_display_id: str
) -> UploadContext:
    """Verify ownership and load category-specific upload limits before reading a body."""
    ticket = ticket_for_customer(session, customer_id, ticket_display_id)
    order = order_for_customer_ticket(session, customer_id, ticket_display_id)
    category = ComplaintCategory(ticket.category)
    lookup = select_primary_policy(
        category, order.purchased_at, eligibility_repository.list_policy_versions(session)
    )
    if lookup.policy is None:
        reason_code = lookup.reason.value if lookup.reason is not None else "POLICY_NOT_FOUND"
        logger.warning("Evidence policy unavailable reason_code=%s", reason_code)
        raise EvidencePolicyUnavailable(reason_code)
    try:
        parameters = parse_rule_params(lookup.policy.rule_params)
    except ValueError:
        logger.warning("Evidence policy unavailable reason_code=POLICY_PARAMETERS_INVALID")
        raise EvidencePolicyUnavailable("POLICY_PARAMETERS_INVALID") from None
    photo_count = evidence_repository.count_photos_for_ticket(session, ticket.id)
    if photo_count >= MAX_PHOTOS_PER_TICKET:
        raise EvidenceUploadRejected("This ticket already has the maximum number of photos.")
    return UploadContext(
        ticket=ticket,
        max_bytes=parameters.evidence_max_bytes,
        allowed_types=parameters.evidence_allowed_types,
    )


async def parse_multipart_stream(
    body_stream: AsyncIterable[bytes],
    content_type: str | None,
    content_length: str | None,
    evidence_directory: Path,
    max_file_bytes: int,
) -> StagedUpload:
    """Parse one bounded multipart stream; callbacks write only accepted file bytes."""
    if content_type is None:
        raise EvidenceUploadRejected("A multipart photo upload is required.")
    try:
        media_type, content_parameters = parse_options_header(content_type)
    except ValueError as error:
        raise EvidenceUploadRejected("The multipart upload is invalid.") from error
    if media_type.lower() != b"multipart/form-data":
        raise EvidenceUploadRejected("A multipart photo upload is required.")
    boundary = content_parameters.get(b"boundary")
    if not boundary or len(boundary) > MAX_MULTIPART_BOUNDARY_BYTES:
        raise EvidenceUploadRejected("The multipart upload is invalid.")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError as error:
            raise EvidenceUploadRejected("The multipart upload is invalid.") from error
        if declared_length < 0:
            raise EvidenceUploadRejected("The multipart upload is invalid.")
        if declared_length > max_file_bytes + MULTIPART_FRAMING_ALLOWANCE_BYTES:
            raise EvidenceUploadRejected("The file is larger than the allowed limit.")

    base_directory = evidence_directory.resolve()
    temporary_path: Path | None = None
    file_handle: BinaryIO | None = None
    current_headers: dict[bytes, bytes] = {}
    header_name = bytearray()
    header_value = bytearray()
    field_value = bytearray()
    part_count = 0
    file_count = 0
    kind_count = 0
    current_part: str | None = None
    original_filename = ""
    declared_file_type = ""
    file_size = 0
    digest = hashlib.sha256()
    saw_final_boundary = False

    def on_part_begin() -> None:
        nonlocal part_count, current_headers
        part_count += 1
        if part_count > MAX_MULTIPART_PARTS:
            raise EvidenceUploadRejected("The multipart upload has too many parts.")
        current_headers = {}
        header_name.clear()
        header_value.clear()

    def on_header_begin() -> None:
        header_name.clear()
        header_value.clear()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_name.extend(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        header_value.extend(data[start:end])

    def on_header_end() -> None:
        key = bytes(header_name).lower()
        if not key or key in current_headers:
            raise EvidenceUploadRejected("The multipart upload is invalid.")
        current_headers[key] = bytes(header_value)

    def on_headers_finished() -> None:
        nonlocal current_part, file_count, kind_count, file_handle
        nonlocal temporary_path, original_filename, declared_file_type
        disposition_header = current_headers.get(b"content-disposition")
        if disposition_header is None:
            raise EvidenceUploadRejected("The multipart upload is invalid.")
        try:
            disposition, options = parse_options_header(disposition_header)
        except ValueError as error:
            raise EvidenceUploadRejected("The multipart upload is invalid.") from error
        if disposition.lower() != b"form-data":
            raise EvidenceUploadRejected("The multipart upload is invalid.")
        field_name = options.get(b"name")
        if field_name == b"file" and b"filename" in options:
            file_count += 1
            if file_count != 1 or current_part is not None:
                raise EvidenceUploadRejected("Exactly one file part is allowed.")
            if set(current_headers) != {b"content-disposition", b"content-type"}:
                raise EvidenceUploadRejected("The multipart upload is invalid.")
            file_content_type = current_headers[b"content-type"].decode(
                "ascii", errors="ignore"
            ).strip().lower()
            if not file_content_type:
                raise EvidenceUploadRejected("The uploaded file type is missing.")
            original_filename = unquote_to_bytes(options[b"filename"]).decode(
                "utf-8", errors="replace"
            )
            declared_file_type = file_content_type
            candidate = base_directory / f".{uuid4().hex}.uploading"
            if candidate.resolve().parent != base_directory:
                raise EvidenceUploadRejected("The multipart upload is invalid.")
            temporary_path = candidate
            current_part = "file"
        elif field_name == b"kind" and b"filename" not in options:
            kind_count += 1
            if kind_count != 1 or current_part is not None:
                raise EvidenceUploadRejected("The multipart upload has duplicate fields.")
            if set(current_headers) != {b"content-disposition"}:
                raise EvidenceUploadRejected("The multipart upload is invalid.")
            current_part = "kind"
        else:
            raise EvidenceUploadRejected("The multipart upload contains an unexpected part.")

    def on_part_data(data: bytes, start: int, end: int) -> None:
        nonlocal file_handle, file_size
        part_data = data[start:end]
        if current_part == "file":
            if temporary_path is None:
                raise EvidenceUploadRejected("The multipart upload is invalid.")
            if file_size + len(part_data) > max_file_bytes:
                raise EvidenceUploadRejected("The file is larger than the allowed limit.")
            if file_handle is None:
                base_directory.mkdir(parents=True, exist_ok=True)
                file_handle = temporary_path.open("xb")
            file_handle.write(part_data)
            digest.update(part_data)
            file_size += len(part_data)
        elif current_part == "kind":
            if len(field_value) + len(part_data) > MAX_NON_FILE_FIELD_BYTES:
                raise EvidenceUploadRejected("The multipart field is too large.")
            field_value.extend(part_data)
        else:
            raise EvidenceUploadRejected("The multipart upload is invalid.")

    def on_part_end() -> None:
        nonlocal current_part, file_handle
        if current_part == "file" and file_handle is not None:
            file_handle.flush()
            file_handle.close()
            file_handle = None
        elif current_part == "kind":
            if bytes(field_value) != b"photo":
                raise EvidenceUploadRejected("Only photo evidence is accepted.")
            field_value.clear()
        current_part = None

    def on_end() -> None:
        nonlocal saw_final_boundary
        saw_final_boundary = True

    callbacks: MultipartCallbacks = {
        "on_part_begin": on_part_begin,
        "on_header_begin": on_header_begin,
        "on_header_field": on_header_field,
        "on_header_value": on_header_value,
        "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data,
        "on_part_end": on_part_end,
        "on_end": on_end,
    }
    parser = MultipartParser(
        boundary,
        callbacks,
        max_size=max_file_bytes + MULTIPART_FRAMING_ALLOWANCE_BYTES,
        max_header_count=MAX_PART_HEADERS,
        max_header_size=MAX_PART_HEADER_BYTES,
    )
    received_bytes = 0
    try:
        async for incoming in body_stream:
            for offset in range(0, len(incoming), MAX_REQUEST_CHUNK_BYTES):
                chunk = incoming[offset : offset + MAX_REQUEST_CHUNK_BYTES]
                received_bytes += len(chunk)
                if received_bytes > max_file_bytes + MULTIPART_FRAMING_ALLOWANCE_BYTES:
                    raise EvidenceUploadRejected("The file is larger than the allowed limit.")
                parser.write(chunk)
        parser.finalize()
        if not saw_final_boundary or file_count != 1 or file_size == 0:
            raise EvidenceUploadRejected("The multipart upload is incomplete or empty.")
        if temporary_path is None or file_handle is not None:
            raise EvidenceUploadRejected("The multipart upload is incomplete.")
        return StagedUpload(
            temporary_path=temporary_path,
            original_filename=original_filename,
            declared_content_type=declared_file_type,
            size_bytes=file_size,
            sha256=digest.hexdigest(),
        )
    except EvidenceUploadRejected:
        if file_handle is not None:
            file_handle.close()
        if temporary_path is not None:
            _remove_file(temporary_path)
        raise
    except MultipartParseError as error:
        if file_handle is not None:
            file_handle.close()
        if temporary_path is not None:
            _remove_file(temporary_path)
        raise EvidenceUploadRejected("The multipart upload is invalid.") from error
    except BaseException:
        if file_handle is not None:
            file_handle.close()
        if temporary_path is not None:
            _remove_file(temporary_path)
        raise


def detect_content_type(file_path: Path) -> str:
    """Identify JPEG or PNG from bytes rather than customer-provided metadata."""
    with file_path.open("rb") as file_handle:
        prefix = file_handle.read(len(PNG_PREFIX))
    if prefix.startswith(PNG_PREFIX):
        return "image/png"
    if prefix.startswith(JPEG_PREFIX):
        return "image/jpeg"
    raise EvidenceUploadRejected("Only JPEG and PNG photos are accepted.")


def sanitize_original_filename(filename: str) -> str:
    """Keep a short display label; file names never become paths, headers, or logs."""
    leaf_name = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    normalized = unicodedata.normalize("NFC", leaf_name)
    safe_name = "".join(
        character for character in normalized if unicodedata.category(character) != "Cc"
    )
    safe_name = safe_name.strip()[:MAX_ORIGINAL_NAME_CHARACTERS]
    return safe_name or "evidence"


def open_customer_evidence(
    session: Session,
    customer_id: UUID,
    ticket_display_id: str,
    evidence_id: str,
    evidence_dir: Path,
) -> EvidenceDownload:
    """Check the ticket-and-evidence pair before opening a file from the private store."""
    evidence = _evidence_for_customer(session, customer_id, ticket_display_id, evidence_id)
    return _open_evidence_file(evidence, evidence_dir)


def open_reviewer_evidence(
    session: Session,
    ticket_display_id: str,
    evidence_id: str,
    evidence_dir: Path,
) -> EvidenceDownload:
    """Allow reviewer downloads only while the ticket is visible in the queue."""
    if (
        len(ticket_display_id) > MAX_DISPLAY_ID_LENGTH
        or len(evidence_id) > MAX_UUID_TEXT_LENGTH
    ):
        raise NotFoundError
    try:
        parsed_evidence_id = UUID(evidence_id)
    except ValueError as error:
        raise NotFoundError from error
    evidence = reviewer_repository.evidence_for_queue_ticket(
        session, ticket_display_id, parsed_evidence_id
    )
    if evidence is None:
        raise NotFoundError
    return _open_evidence_file(evidence, evidence_dir)


def _open_evidence_file(evidence: TicketEvidence, evidence_dir: Path) -> EvidenceDownload:
    base_directory = evidence_dir.resolve()
    file_path = _safe_storage_path(base_directory, evidence.storage_key)
    try:
        file_handle = file_path.open("rb")
    except FileNotFoundError:
        logger.warning("Evidence file missing")
        raise NotFoundError from None
    return EvidenceDownload(evidence=evidence, file_handle=file_handle)


def _evidence_for_customer(
    session: Session, customer_id: UUID, ticket_display_id: str, evidence_id: str
) -> TicketEvidence:
    return evidence_for_customer_ticket(session, customer_id, ticket_display_id, evidence_id)


def _safe_storage_path(base_directory: Path, storage_key: str) -> Path:
    if STORAGE_KEY_PATTERN.fullmatch(storage_key) is None:
        raise NotFoundError
    resolved_base = base_directory.resolve()
    resolved_path = (resolved_base / storage_key).resolve()
    if resolved_path.parent != resolved_base:
        raise NotFoundError
    return resolved_path


def _remove_file(file_path: Path) -> None:
    try:
        file_path.unlink(missing_ok=True)
    except FileNotFoundError:
        # A parser failure can happen before the lazy evidence directory exists.
        return
    except OSError:
        logger.warning("Evidence temporary file cleanup failed")
