"""Shared safety checks for backend tests."""

import os

import pytest


def pytest_sessionstart(session: pytest.Session) -> None:
    del session
    database_url = os.environ.get("DATABASE_URL")
    test_database_url = os.environ.get("TEST_DATABASE_URL")
    if database_url and test_database_url and database_url == test_database_url:
        raise pytest.UsageError("TEST_DATABASE_URL must not equal DATABASE_URL")
