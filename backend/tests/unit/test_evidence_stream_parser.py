"""Small-stream tests for the bounded multipart upload parser."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from starlette.requests import ClientDisconnect

from app.services import evidence_service
from app.services.evidence_service import (
    EvidenceUploadRejected,
    parse_multipart_stream,
    sanitize_original_filename,
)

BOUNDARY = b"evidence-test-boundary"
CONTENT_TYPE = "multipart/form-data; boundary=evidence-test-boundary"
PNG_BYTES = b"\x89PNG\r\n\x1a\nsynthetic image bytes"


def _file_part(
    data: bytes = PNG_BYTES,
    *,
    field_name: str = "file",
    filename: str = "photo.png",
    content_type: str = "image/png",
    extra_headers: tuple[bytes, ...] = (),
) -> bytes:
    headers = (
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode()
        + f"Content-Type: {content_type}\r\n".encode()
        + b"".join(header + b"\r\n" for header in extra_headers)
    )
    return b"--" + BOUNDARY + b"\r\n" + headers + b"\r\n" + data + b"\r\n"


def _field_part(name: str, value: bytes) -> bytes:
    return (
        b"--"
        + BOUNDARY
        + b"\r\n"
        + f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        + value
        + b"\r\n"
    )


def _body(*parts: bytes) -> bytes:
    return b"".join(parts) + b"--" + BOUNDARY + b"--\r\n"


async def _chunks(data: bytes, chunk_size: int = 64 * 1024) -> AsyncIterator[bytes]:
    for start in range(0, len(data), chunk_size):
        yield data[start : start + chunk_size]


def test_parser_accepts_upload_without_kind_or_content_length(tmp_path: Path) -> None:
    body = _body(_file_part())
    staged = asyncio.run(
        parse_multipart_stream(_chunks(body), CONTENT_TYPE, None, tmp_path / "evidence", 128)
    )

    assert staged.temporary_path.read_bytes() == PNG_BYTES
    assert staged.declared_content_type == "image/png"
    assert staged.original_filename == "photo.png"
    assert staged.size_bytes == len(PNG_BYTES)
    staged.temporary_path.unlink()


def test_parser_uses_actual_streamed_size_when_content_length_is_false(tmp_path: Path) -> None:
    body = _body(_file_part(data=b"x" * 2048))
    with pytest.raises(EvidenceUploadRejected, match="larger than the allowed limit"):
        asyncio.run(
            parse_multipart_stream(_chunks(body), CONTENT_TYPE, "1", tmp_path / "evidence", 64)
        )
    evidence_directory = tmp_path / "evidence"
    assert not evidence_directory.exists() or list(evidence_directory.iterdir()) == []


def test_parser_rejects_a_very_large_stream_without_writing_past_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = _body(_file_part(data=b"x" * (2 * 1024 * 1024)))
    written_sizes: list[int] = []
    original_remove = evidence_service._remove_file

    def record_written_size(path: Path) -> None:
        if path.exists():
            written_sizes.append(path.stat().st_size)
        original_remove(path)

    monkeypatch.setattr(evidence_service, "_remove_file", record_written_size)
    with pytest.raises(EvidenceUploadRejected, match="larger than the allowed limit"):
        asyncio.run(
            parse_multipart_stream(
                _chunks(body, chunk_size=128),
                CONTENT_TYPE,
                "1",
                tmp_path / "evidence",
                128,
            )
        )

    assert sum(written_sizes) <= 128
    evidence_directory = tmp_path / "evidence"
    assert not evidence_directory.exists() or list(evidence_directory.iterdir()) == []


def test_parser_removes_partial_file_when_client_disconnects(tmp_path: Path) -> None:
    async def disconnecting_stream() -> AsyncIterator[bytes]:
        yield b"--" + BOUNDARY + b"\r\n"
        yield b'Content-Disposition: form-data; name="file"; filename="photo.png"\r\n'
        yield b"Content-Type: image/png\r\n\r\n"
        yield PNG_BYTES[:6]
        raise ClientDisconnect()

    with pytest.raises(ClientDisconnect):
        asyncio.run(
            parse_multipart_stream(
                disconnecting_stream(), CONTENT_TYPE, None, tmp_path / "evidence", 128
            )
        )
    evidence_directory = tmp_path / "evidence"
    assert not evidence_directory.exists() or list(evidence_directory.iterdir()) == []


@pytest.mark.parametrize(
    "body",
    [
        _body(_file_part(), _file_part(filename="second.png")),
        _body(_field_part("kind", b"photo")),
        _body(_file_part(field_name="wrong")),
        _body(_file_part(), _field_part("kind", b"x" * 33)),
        _body(_file_part(), _field_part("kind", b"photo"), _field_part("kind", b"photo")),
        _body(_file_part(), _field_part("extra", b"x")),
        _body(_file_part(extra_headers=(b"X-One: 1", b"X-Two: 2", b"X-Three: 3"))),
        _body(_file_part(filename="x" * 5000)),
    ],
)
def test_parser_rejects_invalid_part_shapes_and_cleans_temporary_files(
    tmp_path: Path, body: bytes
) -> None:
    with pytest.raises(EvidenceUploadRejected):
        asyncio.run(
            parse_multipart_stream(_chunks(body), CONTENT_TYPE, None, tmp_path / "evidence", 8192)
        )
    evidence_directory = tmp_path / "evidence"
    if evidence_directory.exists():
        assert list(evidence_directory.iterdir()) == []


def test_parser_rejects_explicit_non_photo_kind(tmp_path: Path) -> None:
    body = _body(_file_part(), _field_part("kind", b"description"))
    with pytest.raises(EvidenceUploadRejected, match="Only photo evidence"):
        asyncio.run(
            parse_multipart_stream(_chunks(body), CONTENT_TYPE, None, tmp_path / "evidence", 128)
        )
    evidence_directory = tmp_path / "evidence"
    assert not evidence_directory.exists() or list(evidence_directory.iterdir()) == []


@pytest.mark.parametrize(
    "content_type",
    ["application/octet-stream", "multipart/form-data", "multipart/form-data; boundary="],
)
def test_parser_rejects_missing_or_invalid_multipart_metadata(
    tmp_path: Path, content_type: str
) -> None:
    with pytest.raises(EvidenceUploadRejected):
        asyncio.run(
            parse_multipart_stream(_chunks(b"unused"), content_type, None, tmp_path, 128)
        )


def test_parser_rejects_malformed_content_type_without_server_error(tmp_path: Path) -> None:
    with pytest.raises(EvidenceUploadRejected):
        asyncio.run(
            parse_multipart_stream(
                _chunks(b"unused"), 'multipart/form-data; boundary="', None, tmp_path, 128
            )
        )


def test_parser_decodes_encoded_controls_before_filename_sanitization(
    tmp_path: Path,
) -> None:
    body = _body(_file_part(filename="bad%00name.png"))
    staged = asyncio.run(
        parse_multipart_stream(_chunks(body), CONTENT_TYPE, None, tmp_path, 128)
    )

    assert sanitize_original_filename(staged.original_filename) == "badname.png"
    staged.temporary_path.unlink()
