"""Fixtures for isolated in-memory mock-service API tests."""

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mock_services.app.main import create_app


@pytest.fixture
def mock_app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(mock_app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(mock_app, client=("127.0.0.1", 41234)) as test_client:
        yield test_client
