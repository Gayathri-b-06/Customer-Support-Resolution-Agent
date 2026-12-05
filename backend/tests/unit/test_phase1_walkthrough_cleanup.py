"""Focused checks for transient Windows sharing violations in walkthrough cleanup."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.config import Settings
from scripts import phase1_walkthrough
from scripts.phase1_walkthrough import _retry_temporary_cleanup


def _sharing_violation() -> PermissionError:
    return PermissionError(13, "file is temporarily in use", None, 32)


def test_temporary_cleanup_retries_a_windows_sharing_violation() -> None:
    attempts = 0
    delays: list[float] = []

    def cleanup() -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise _sharing_violation()

    _retry_temporary_cleanup(cleanup, delays.append)

    assert attempts == 3
    assert delays == [0.1, 0.2]


def test_temporary_cleanup_does_not_retry_other_permission_errors() -> None:
    attempts = 0

    def cleanup() -> None:
        nonlocal attempts
        attempts += 1
        raise PermissionError(5, "access denied")

    with pytest.raises(PermissionError):
        _retry_temporary_cleanup(cleanup, lambda _delay: None)

    assert attempts == 1


def test_temporary_cleanup_stops_after_its_bounded_retries() -> None:
    from scripts.phase1_walkthrough import TEMPORARY_CLEANUP_ATTEMPTS

    attempts = 0

    def cleanup() -> None:
        nonlocal attempts
        attempts += 1
        raise _sharing_violation()

    with pytest.raises(PermissionError):
        _retry_temporary_cleanup(cleanup, lambda _delay: None)

    assert attempts == TEMPORARY_CLEANUP_ATTEMPTS


def test_walkthrough_temp_uses_system_temp_not_pytest_temp(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The walkthrough must avoid a stale, ACL-protected backend pytest temp folder."""
    captured: dict[str, str | None] = {}
    database_url = "postgresql+psycopg://synthetic:synthetic@127.0.0.1:1/csra_dev"
    test_url = "postgresql+psycopg://synthetic:synthetic@127.0.0.1:1/csra_test"
    settings = Settings.model_construct(database_url=SecretStr(database_url))

    class FakeEngine:
        def dispose(self) -> None:
            pass

    class FakeClient:
        def get(self, *_args: object, **_kwargs: object) -> object:
            return type("Health", (), {"status_code": 200})()

        def close(self) -> None:
            pass

    class FakeProcess:
        pass

    def temporary_directory_factory(
        *, prefix: str, dir: str | None = None
    ) -> tempfile.TemporaryDirectory[str]:
        captured["dir"] = dir
        return tempfile.TemporaryDirectory(prefix=prefix, dir=tmp_path)

    monkeypatch.setattr(
        phase1_walkthrough,
        "_guarded_settings",
        lambda: (settings, test_url, "csra_test"),
    )
    monkeypatch.setattr(
        phase1_walkthrough, "validate_test_database_url", lambda *_args: "csra_test"
    )
    monkeypatch.setattr(phase1_walkthrough, "create_engine", lambda *_args, **_kwargs: FakeEngine())
    monkeypatch.setattr(phase1_walkthrough, "_reset_seed_and_ingest", lambda *_args: None)
    monkeypatch.setattr(
        phase1_walkthrough,
        "_RetryingTemporaryDirectory",
        temporary_directory_factory,
    )
    monkeypatch.setattr(
        phase1_walkthrough,
        "_start_mock",
        lambda _log_path: (FakeProcess(), 8100, FakeClient()),
    )
    monkeypatch.setattr(phase1_walkthrough, "_run_checks", lambda *_args: None)
    monkeypatch.setattr(phase1_walkthrough, "_stop_mock", lambda _process: None)

    assert phase1_walkthrough.main() == 0
    assert captured["dir"] is None
