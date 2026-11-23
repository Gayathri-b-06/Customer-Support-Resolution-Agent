"""Tests for guarded test-only construction of the FastAPI application."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.services import health_service
from app.services.health_service import DependencyHealth
from tests import app_support
from tests.app_support import build_test_app

TESTS_DIRECTORY = Path(__file__).resolve().parent
HELPER_PATH = TESTS_DIRECTORY / "app_support.py"


def _find_direct_app_factory_calls(source: str) -> tuple[int, ...]:
    tree = ast.parse(source)
    factory_names: set[str] = set()
    module_names: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "app.main":
            for imported in node.names:
                if imported.name == "create_app":
                    factory_names.add(imported.asname or imported.name)
        elif isinstance(node, ast.Import):
            for imported in node.names:
                if imported.name == "app.main":
                    module_names.add(imported.asname or "app.main")

    calls: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        if isinstance(function, ast.Name) and function.id in factory_names:
            calls.append(node.lineno)
        elif (
            isinstance(function, ast.Attribute)
            and function.attr == "create_app"
            and isinstance(function.value, ast.Name)
            and function.value.id in module_names
        ):
            calls.append(node.lineno)
    return tuple(sorted(calls))


def test_backend_tests_build_apps_only_through_the_shared_helper() -> None:
    direct_calls: list[str] = []
    for source_path in TESTS_DIRECTORY.rglob("*.py"):
        if source_path.resolve() == HELPER_PATH.resolve():
            continue
        source = source_path.read_text(encoding="utf-8")
        direct_calls.extend(
            f"{source_path.relative_to(TESTS_DIRECTORY)}:{line}"
            for line in _find_direct_app_factory_calls(source)
        )

    assert direct_calls == []
    assert _find_direct_app_factory_calls(
        "from app.main import create_app as make_app\nmake_app()\n"
    ) == (2,)


def _settings(database_url: str, test_database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(database_url),
        test_database_url=SecretStr(test_database_url),
        jwt_secret=SecretStr("synthetic-p3-13-secret-" + "x" * 40),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-p3-13-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


def test_real_health_refuses_an_unguarded_url_before_building_the_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_calls = 0

    def unexpected_build(*args: object, **kwargs: object) -> object:
        nonlocal build_calls
        build_calls += 1
        return None

    monkeypatch.setattr(app_support, "_create_app", unexpected_build)
    unsafe = _settings(
        "postgresql+psycopg://fake:fake@127.0.0.1:5432/app_test",
        "postgresql+psycopg://fake:fake@203.0.113.9:5432/development",
    )

    with pytest.raises(ValueError):
        build_test_app(real_health_settings=unsafe)

    assert build_calls == 0


def test_default_test_app_health_is_synthetic_and_opens_no_database_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False
    connection_attempts = 0

    async def fake_health() -> DependencyHealth:
        nonlocal called
        called = True
        return DependencyHealth(database="ok", mock_service="ok")

    def forbid_database_connection(*args: object, **kwargs: object) -> object:
        nonlocal connection_attempts
        connection_attempts += 1
        raise AssertionError("Synthetic health must not open a database connection")

    monkeypatch.setattr(health_service, "create_engine", forbid_database_connection)
    monkeypatch.setattr(app_support, "_synthetic_health", fake_health)
    app = build_test_app()

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "database": "ok",
        "mock_service": "ok",
    }
    assert called is True
    assert connection_attempts == 0
