"""Guarded PostgreSQL tests for customer photo evidence endpoints."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from collections.abc import AsyncGenerator, Generator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from httpx import Response as HttpxResponse
from pydantic import SecretStr
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_clock, get_db_session
from app.config import Settings
from app.db.models.models import Message, PolicyDocument, Ticket, TicketEvidence
from app.db.repositories import eligibility_repository
from app.domain.clock import FixedClock
from app.domain.enums import ComplaintCategory, MessageSenderRole
from app.services import evidence_service
from scripts.ingest_policies import ingest_policies
from scripts.seed_data import seed_data
from tests.app_support import build_test_app

pytestmark = pytest.mark.integration

FIXED_NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
FIXED_CLOCK = FixedClock(FIXED_NOW)
TEST_SECRET = "P1-12-synthetic-test-secret-" + "r" * 48
UNUSED_DATABASE_URL = "postgresql+psycopg://fake:fake@localhost:5432/evidence_test"
CUSTOMER_A_EMAIL = "ananya.customer@example.test"
CUSTOMER_A_PASSWORD = "FakeCustomerOne!2026"
CUSTOMER_B_EMAIL = "bharat.customer@example.test"
CUSTOMER_B_PASSWORD = "FakeCustomerTwo!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMAASsJTYQAAAAASUVORK5CYII="
)
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00"
IMAGE_CONTENTS = {"image/png": PNG_BYTES, "image/jpeg": JPEG_BYTES}
UNSAFE_STORAGE_MARKER = b"outside evidence directory"


@pytest.fixture
def seeded_evidence_engine(migrated_engine: Engine) -> Engine:
    with migrated_engine.begin() as connection:
        seed_data(connection, FIXED_NOW)
        ingest_policies(connection)
    return migrated_engine


def _test_settings(evidence_directory: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(UNUSED_DATABASE_URL),
        test_database_url=SecretStr(UNUSED_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=evidence_directory,
        payment_service_url="http://localhost:8100/payments",
        shipping_service_url="http://localhost:8100/shipping",
        ticketing_service_url="http://localhost:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _client(engine: Engine, evidence_directory: Path, clock: FixedClock) -> TestClient:
    app = build_test_app()

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = lambda: _test_settings(evidence_directory)
    app.dependency_overrides[get_clock] = lambda: clock
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def evidence_client(
    seeded_evidence_engine: Engine, tmp_path: Path
) -> Generator[TestClient, None, None]:
    evidence_directory = tmp_path / "evidence"
    with _client(seeded_evidence_engine, evidence_directory, FIXED_CLOCK) as client:
        yield client


def _login(client: TestClient, email: str, password: str) -> HttpxResponse:
    return cast(
        HttpxResponse,
        client.post("/auth/login", json={"email": email, "password": password}),
    )


def _upload(
    client: TestClient,
    ticket_id: str = "TKT-102",
    filename: str = "photo.png",
    content: bytes = PNG_BYTES,
    content_type: str = "image/png",
    kind: str | None = "photo",
) -> HttpxResponse:
    data = {"kind": kind} if kind is not None else None
    return cast(
        HttpxResponse,
        client.post(
            f"/tickets/{ticket_id}/evidence",
            files={"file": (filename, content, content_type)},
            data=data,
        ),
    )


def _ticket_values(engine: Engine, ticket_id: str) -> tuple[datetime, str, UUID]:
    with Session(engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == ticket_id))
        assert ticket is not None
        return ticket.updated_at, ticket.status, ticket.id


def _counts(engine: Engine) -> tuple[int, int]:
    with Session(engine) as session:
        return (
            session.scalar(select(func.count()).select_from(TicketEvidence)) or 0,
            session.scalar(select(func.count()).select_from(Message)) or 0,
        )


def _evidence_directory(client: TestClient) -> Path:
    app = cast(FastAPI, client.app)
    settings = app.dependency_overrides[get_app_settings]()
    return cast(Settings, settings).evidence_dir


def _set_policy_max_bytes(engine: Engine, category: ComplaintCategory, limit: int) -> None:
    policy_keys = {
        ComplaintCategory.ORDER_STATUS: "shipping-delays",
        ComplaintCategory.REFUND_REQUEST: "refund-eligibility",
        ComplaintCategory.DAMAGED_ITEM: "damaged-products",
    }
    with Session(engine) as session:
        policies = session.scalars(
            select(PolicyDocument).where(
                PolicyDocument.document_key == policy_keys[category]
            )
        ).all()
        assert policies
        for policy in policies:
            policy.rule_params = {**policy.rule_params, "evidence_max_bytes": limit}
        session.commit()


def test_valid_jpeg_and_png_are_saved_with_exact_metadata(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    for content_type, content in IMAGE_CONTENTS.items():
        filename = f"sample.{content_type.rsplit('/', maxsplit=1)[-1]}"
        response = _upload(
            evidence_client,
            filename=filename,
            content=content,
            content_type=content_type,
        )
        assert response.status_code == 201
        body = response.json()
        assert body["kind"] == "photo"
        assert body["original_name"] == filename
        assert body["content_type"] == content_type
        assert body["size_bytes"] == len(content)
        assert set(body) == {
            "id",
            "kind",
            "original_name",
            "content_type",
            "size_bytes",
            "created_at",
        }
        with Session(seeded_evidence_engine) as session:
            row = session.get(TicketEvidence, UUID(body["id"]))
            assert row is not None
            assert row.storage_key not in response.text
            assert row.sha256 not in response.text
            assert row.content_type == content_type
            assert row.size_bytes == len(content)
            assert row.sha256 == hashlib.sha256(content).hexdigest()
            assert row.storage_key == Path(row.storage_key).name
            assert re.fullmatch(r"[0-9a-f]{32}", row.storage_key)
            stored_path = _evidence_directory(evidence_client) / row.storage_key
            assert stored_path.resolve().parent == _evidence_directory(evidence_client).resolve()
            assert stored_path.read_bytes() == content


def test_upload_uses_real_policy_limit_and_allows_photo_on_order_status_ticket(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = _upload(evidence_client, ticket_id="TKT-113")
    assert response.status_code == 201
    assert response.json()["kind"] == "photo"
    with Session(seeded_evidence_engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-113"))
        assert ticket is not None
        policy_key = "shipping-delays"
        policy = session.scalar(
            select(PolicyDocument).where(PolicyDocument.document_key == policy_key)
        )
        assert policy is not None
        max_bytes = policy.rule_params["evidence_max_bytes"]
        assert isinstance(max_bytes, int)
        assert len(PNG_BYTES) <= max_bytes


def test_exact_small_policy_limit_is_accepted_and_one_byte_over_is_rejected(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    limit = len(PNG_BYTES)
    _set_policy_max_bytes(seeded_evidence_engine, ComplaintCategory.REFUND_REQUEST, limit)
    accepted = _upload(evidence_client)
    assert accepted.status_code == 201
    before = _counts(seeded_evidence_engine)
    rejected = _upload(evidence_client, content=PNG_BYTES + b"x")
    assert rejected.status_code == 400
    assert _counts(seeded_evidence_engine) == before


@pytest.mark.parametrize(
    ("content", "declared_type"),
    [
        (b"GIF89a" + b"x" * 20, "image/gif"),
        (b"<svg><script>bad</script></svg>", "image/svg+xml"),
        (b"<html>bad</html>", "text/html"),
        (b"%PDF-1.7", "application/pdf"),
        (b"MZ\x00\x00fake executable", "image/png"),
        (b"\x89PNG\r\n", "image/png"),
        (b"", "image/png"),
    ],
)
def test_non_images_renamed_or_truncated_files_are_rejected(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
    content: bytes,
    declared_type: str,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before = _counts(seeded_evidence_engine)
    response = _upload(
        evidence_client,
        filename="photo.png",
        content=content,
        content_type=declared_type,
    )
    assert response.status_code == 400
    assert _counts(seeded_evidence_engine) == before
    directory = _evidence_directory(evidence_client)
    assert not directory.exists() or list(directory.iterdir()) == []


def test_declared_type_must_match_detected_signature(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before = _counts(seeded_evidence_engine)
    response = _upload(evidence_client, content=PNG_BYTES, content_type="image/jpeg")
    assert response.status_code == 400
    assert _counts(seeded_evidence_engine) == before


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("../../x.png", "x.png"),
        (r"..\..\x.png", "x.png"),
        ("bad\x00name.png", "badname.png"),
        ("n" * 300 + ".png", "n" * 255),
        ("café📷.png", "café📷.png"),
    ],
)
def test_hostile_file_names_are_display_metadata_only(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
    tmp_path: Path,
    filename: str,
    expected: str,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = _upload(evidence_client, filename=filename)
    assert response.status_code == 201
    assert response.json()["original_name"] == expected
    with Session(seeded_evidence_engine) as session:
        row = session.get(TicketEvidence, UUID(response.json()["id"]))
        assert row is not None
        assert row.storage_key != filename
        assert row.original_name == expected
    directory = _evidence_directory(evidence_client).resolve()
    assert all(path.resolve().parent == directory for path in directory.iterdir())
    assert not (tmp_path / "x.png").exists()


def test_eleven_photos_on_one_ticket_are_rejected(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    for _ in range(evidence_service.MAX_PHOTOS_PER_TICKET):
        assert _upload(evidence_client).status_code == 201
    before = _counts(seeded_evidence_engine)
    rejected = _upload(evidence_client)
    assert rejected.status_code == 400
    assert _counts(seeded_evidence_engine) == before


def test_owner_downloads_exact_bytes_with_safe_headers(
    evidence_client: TestClient,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    uploaded = _upload(evidence_client)
    evidence_id = uploaded.json()["id"]
    response = evidence_client.get(f"/tickets/TKT-102/evidence/{evidence_id}")
    assert response.status_code == 200
    assert response.content == PNG_BYTES
    assert response.headers["content-type"].startswith("image/png")
    assert response.headers["content-disposition"] == 'inline; filename="evidence"'
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store"


def test_evidence_pair_mismatch_missing_file_and_malformed_ids_are_same_404(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    uploaded = _upload(evidence_client)
    evidence_id = uploaded.json()["id"]
    wrong_pair = evidence_client.get(f"/tickets/TKT-103/evidence/{evidence_id}")
    missing = evidence_client.get(f"/tickets/TKT-999/evidence/{uuid4()}")
    malformed = evidence_client.get("/tickets/TKT-102/evidence/not-a-uuid")
    assert wrong_pair.status_code == missing.status_code == malformed.status_code == 404
    assert wrong_pair.content == missing.content == malformed.content
    with Session(seeded_evidence_engine) as session:
        row = session.get(TicketEvidence, UUID(evidence_id))
        assert row is not None
        storage_path = _evidence_directory(evidence_client) / row.storage_key
        storage_path.unlink()
    warning_calls: list[tuple[str, tuple[object, ...]]] = []

    def record_warning(message: str, *args: object) -> None:
        warning_calls.append((message, args))

    monkeypatch.setattr(evidence_service.logger, "warning", record_warning)
    missing_on_disk = evidence_client.get(f"/tickets/TKT-102/evidence/{evidence_id}")
    assert missing_on_disk.status_code == 404
    assert missing_on_disk.content == missing.content
    assert warning_calls == [("Evidence file missing", ())]
    assert str(_evidence_directory(evidence_client)) not in repr(warning_calls)


def test_other_customer_and_missing_ticket_share_404_for_upload_and_download(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(evidence_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    original_stream = Request.stream
    reads: list[int] = []

    async def observed_stream(
        self: Request, *args: object, **kwargs: object
    ) -> AsyncGenerator[bytes, None]:
        async for chunk in original_stream(self):
            reads.append(len(chunk))
            yield chunk

    monkeypatch.setattr(Request, "stream", observed_stream)
    other_upload = evidence_client.post(
        "/tickets/TKT-102/evidence", files={"file": ("x.png", PNG_BYTES, "image/png")}
    )
    missing_upload = evidence_client.post(
        "/tickets/TKT-999/evidence", files={"file": ("x.png", PNG_BYTES, "image/png")}
    )
    assert other_upload.status_code == missing_upload.status_code == 404
    assert other_upload.content == missing_upload.content
    assert reads == []

    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_evidence_engine) as session:
        ticket = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-117"))
        assert ticket is not None
        row = TicketEvidence(
            ticket_id=ticket.id,
            kind="photo",
            storage_key=uuid4().hex,
            original_name="other.png",
            content_type="image/png",
            size_bytes=len(PNG_BYTES),
            sha256=hashlib.sha256(PNG_BYTES).hexdigest(),
            created_at=FIXED_NOW,
        )
        session.add(row)
        session.commit()
        other_evidence_id = row.id
    owner_mismatch = evidence_client.get(f"/tickets/TKT-102/evidence/{other_evidence_id}")
    missing_download = evidence_client.get(f"/tickets/TKT-102/evidence/{uuid4()}")
    assert owner_mismatch.status_code == missing_download.status_code == 404
    assert owner_mismatch.content == missing_download.content

def test_unauthenticated_and_reviewer_upload_are_denied(
    evidence_client: TestClient,
) -> None:
    assert evidence_client.post(
        "/tickets/TKT-102/evidence", files={"file": ("x.png", PNG_BYTES, "image/png")}
    ).status_code == 401
    assert evidence_client.get(f"/tickets/TKT-102/evidence/{uuid4()}").status_code == 401
    assert _login(evidence_client, REVIEWER_EMAIL, REVIEWER_PASSWORD).status_code == 200
    assert evidence_client.post(
        "/tickets/TKT-102/evidence", files={"file": ("x.png", PNG_BYTES, "image/png")}
    ).status_code == 403
    assert evidence_client.get(f"/tickets/TKT-102/evidence/{uuid4()}").status_code == 404


@pytest.mark.parametrize("ticket_id", ["TKT-102", "TKT-113"])
def test_upload_keeps_status_and_moves_updated_at_only_forward(
    seeded_evidence_engine: Engine,
    tmp_path: Path,
    ticket_id: str,
) -> None:
    evidence_directory = tmp_path / "evidence"
    later = FixedClock(FIXED_NOW + timedelta(days=3))
    with _client(seeded_evidence_engine, evidence_directory, later) as client:
        assert _login(client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
        old_updated_at, status_before, _ = _ticket_values(seeded_evidence_engine, ticket_id)
        first = _upload(client, ticket_id=ticket_id)
        assert first.status_code == 201
        forward_updated_at, status_after_first, _ = _ticket_values(
            seeded_evidence_engine, ticket_id
        )
        assert forward_updated_at == later.now_utc()
        assert status_after_first == status_before
        earlier_client = _client(
            seeded_evidence_engine,
            evidence_directory,
            FixedClock(FIXED_NOW - timedelta(days=3)),
        )
        with earlier_client:
            assert _login(earlier_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
            earlier_upload = _upload(earlier_client, ticket_id=ticket_id)
            assert earlier_upload.status_code == 201
        never_backwards, final_status, _ = _ticket_values(seeded_evidence_engine, ticket_id)
        assert never_backwards == forward_updated_at
        assert final_status == status_before
        assert forward_updated_at > old_updated_at


def test_upload_failure_after_file_move_rolls_back_rows_and_removes_file(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    before_counts = _counts(seeded_evidence_engine)

    def fail_system_message(*_args: object, **_kwargs: object) -> Message:
        raise RuntimeError("synthetic system message failure")

    monkeypatch.setattr(
        evidence_service,
        "add_evidence_system_message_in_transaction",
        fail_system_message,
    )
    response = _upload(evidence_client)
    assert response.status_code == 500
    assert _counts(seeded_evidence_engine) == before_counts
    directory = _evidence_directory(evidence_client)
    assert not directory.exists() or list(directory.iterdir()) == []


def test_upload_creates_system_message_with_attachment_and_response_has_no_private_fields(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    response = _upload(evidence_client, filename="secret-name.png")
    assert response.status_code == 201
    assert "storage_key" not in response.text
    assert "sha256" not in response.text
    with Session(seeded_evidence_engine) as session:
        evidence = session.get(TicketEvidence, UUID(response.json()["id"]))
        assert evidence is not None
        message = session.scalar(
            select(Message).where(Message.attachment_id == evidence.id)
        )
        assert message is not None
        assert message.sender_role == MessageSenderRole.SYSTEM.value
        assert message.body == "Photo evidence uploaded."
        assert message.attachment_id == evidence.id
        assert "secret-name.png" not in message.body


def test_upload_logs_neither_file_content_nor_original_name(
    evidence_client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    caplog.set_level(logging.INFO)
    marker = "synthetic-private-filename-marker.png"
    response = _upload(evidence_client, filename=marker, content=PNG_BYTES + b"private-marker")
    assert response.status_code == 201
    assert marker not in caplog.text
    assert "private-marker" not in caplog.text


def test_upload_policy_missing_or_conflicting_fails_before_reading_body(
    evidence_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    original_list = eligibility_repository.list_policy_versions
    reads: list[int] = []
    warning_calls: list[tuple[str, tuple[object, ...]]] = []
    original_stream = Request.stream

    def record_warning(message: str, *args: object) -> None:
        warning_calls.append((message, args))

    async def observed_stream(
        self: Request, *args: object, **kwargs: object
    ) -> AsyncGenerator[bytes, None]:
        async for chunk in original_stream(self):
            reads.append(len(chunk))
            yield chunk

    monkeypatch.setattr(Request, "stream", observed_stream)
    monkeypatch.setattr(
        eligibility_repository, "list_policy_versions", lambda _session: ()
    )
    monkeypatch.setattr(evidence_service.logger, "warning", record_warning)
    missing_policy = _upload(evidence_client)
    assert missing_policy.status_code == 503
    assert (
        missing_policy.json()["error"]["message"]
        == "Evidence upload is not available right now."
    )
    assert reads == []
    assert warning_calls == [
        ("Evidence policy unavailable reason_code=%s", ("POLICY_NOT_FOUND",))
    ]
    assert "photo.png" not in repr(warning_calls)
    assert "TKT-102" not in repr(warning_calls)

    monkeypatch.setattr(
        eligibility_repository,
        "list_policy_versions",
        lambda session: (original_list(session)[0], original_list(session)[0]),
    )
    conflict = _upload(evidence_client)
    assert conflict.status_code == 503
    assert conflict.json()["error"]["message"] == "Evidence upload is not available right now."
    assert reads == []
    assert len(warning_calls) == 2
    assert warning_calls[1][0] == "Evidence policy unavailable reason_code=%s"
    assert "photo.png" not in repr(warning_calls)
    assert "TKT-102" not in repr(warning_calls)


def test_declared_huge_content_length_is_rejected_before_body_read(
    evidence_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    original_stream = Request.stream
    reads: list[int] = []

    async def observed_stream(
        self: Request, *args: object, **kwargs: object
    ) -> AsyncGenerator[bytes, None]:
        async for chunk in original_stream(self):
            reads.append(len(chunk))
            yield chunk

    monkeypatch.setattr(Request, "stream", observed_stream)
    response = evidence_client.post(
        "/tickets/TKT-102/evidence",
        content=b"unused",
        headers={
            "Content-Type": "multipart/form-data; boundary=abc",
            "Content-Length": str(6 * 1024 * 1024),
        },
    )
    assert response.status_code == 400
    assert reads == []


def test_upload_form_body_and_real_app_openapi_are_documented(
    evidence_client: TestClient,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    app = cast(FastAPI, evidence_client.app)
    operation = app.openapi()["paths"]["/tickets/{ticket_id}/evidence"]["post"]
    request_body = operation["requestBody"]
    multipart_schema = request_body["content"]["multipart/form-data"]["schema"]
    assert multipart_schema["required"] == ["file"]
    assert multipart_schema["properties"]["file"] == {
        "type": "string",
        "format": "binary",
    }
    assert multipart_schema["properties"]["kind"]["enum"] == ["photo"]
    assert "requestBody" in json.dumps(operation)
    assert all("internal" not in path for path in app.openapi()["paths"])


def test_real_app_has_no_reviewer_evidence_route(evidence_client: TestClient) -> None:
    paths = cast(FastAPI, evidence_client.app).openapi()["paths"]
    assert set(paths["/tickets/{ticket_id}/evidence"]) == {"get", "post"}
    assert set(paths["/tickets/{ticket_id}/evidence/{evidence_id}"]) == {"get"}


def test_owner_lists_evidence_oldest_first_with_paging_and_no_private_fields(
    evidence_client: TestClient,
    seeded_evidence_engine: Engine,
) -> None:
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    with Session(seeded_evidence_engine) as session:
        ticket_a = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-102"))
        ticket_b = session.scalar(select(Ticket).where(Ticket.display_id == "TKT-117"))
        assert ticket_a is not None and ticket_b is not None
        evidence_rows: list[TicketEvidence] = []
        for offset, original_name in enumerate(("old.png", "middle.png", "new.png")):
            evidence_rows.append(
                TicketEvidence(
                    ticket_id=ticket_a.id,
                    kind="photo",
                    storage_key=uuid4().hex,
                    original_name=original_name,
                    content_type="image/png",
                    size_bytes=len(PNG_BYTES),
                    sha256=hashlib.sha256(PNG_BYTES).hexdigest(),
                    created_at=FIXED_NOW + timedelta(hours=offset),
                )
            )
        ticket_b_photo = TicketEvidence(
            ticket_id=ticket_b.id,
            kind="photo",
            storage_key=uuid4().hex,
            original_name="bharat.png",
            content_type="image/png",
            size_bytes=len(PNG_BYTES),
            sha256=hashlib.sha256(PNG_BYTES).hexdigest(),
            created_at=FIXED_NOW,
        )
        session.add_all([*evidence_rows, ticket_b_photo])
        session.commit()
        evidence_ids = [str(row.id) for row in evidence_rows]

    first_page = evidence_client.get(
        "/tickets/TKT-102/evidence", params={"limit": 2, "offset": 0}
    )
    second_page = evidence_client.get(
        "/tickets/TKT-102/evidence", params={"limit": 2, "offset": 2}
    )
    assert first_page.status_code == second_page.status_code == 200
    assert [row["id"] for row in first_page.json()["items"]] == evidence_ids[:2]
    assert [row["id"] for row in second_page.json()["items"]] == evidence_ids[2:]
    assert first_page.json()["total"] == second_page.json()["total"] == 3
    assert first_page.json()["limit"] == 2
    assert first_page.json()["offset"] == 0
    public_fields = {
        "id",
        "kind",
        "original_name",
        "content_type",
        "size_bytes",
        "created_at",
    }
    assert all(set(item) == public_fields for item in first_page.json()["items"])
    assert not any(
        field in first_page.text
        for field in ("storage_key", "sha256", "ticket_id", "customer_id")
    )


def test_evidence_list_hides_foreign_ticket_like_missing_and_enforces_role(
    evidence_client: TestClient,
) -> None:
    assert _login(evidence_client, CUSTOMER_B_EMAIL, CUSTOMER_B_PASSWORD).status_code == 200
    own = evidence_client.get("/tickets/TKT-117/evidence")
    foreign = evidence_client.get("/tickets/TKT-102/evidence")
    missing = evidence_client.get("/tickets/TKT-999/evidence")
    assert own.status_code == 200
    assert own.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}
    assert foreign.status_code == missing.status_code == 404
    assert foreign.content == missing.content

    assert _login(evidence_client, REVIEWER_EMAIL, REVIEWER_PASSWORD).status_code == 200
    assert evidence_client.get("/tickets/TKT-102/evidence").status_code == 403


def test_evidence_list_requires_login_and_valid_paging(
    evidence_client: TestClient,
) -> None:
    assert evidence_client.get("/tickets/TKT-102/evidence").status_code == 401
    assert _login(evidence_client, CUSTOMER_A_EMAIL, CUSTOMER_A_PASSWORD).status_code == 200
    invalid = evidence_client.get("/tickets/TKT-102/evidence", params={"limit": 101})
    assert invalid.status_code == 422
    assert invalid.json() == {
        "error": {"code": "INVALID_REQUEST", "message": "Request validation failed."}
    }
