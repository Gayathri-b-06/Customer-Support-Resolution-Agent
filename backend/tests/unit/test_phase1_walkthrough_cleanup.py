"""Focused checks for transient Windows sharing violations in walkthrough cleanup."""

from __future__ import annotations

import pytest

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
