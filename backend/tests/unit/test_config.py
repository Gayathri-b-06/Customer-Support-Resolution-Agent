"""Tests for validated, secret-safe application settings."""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, Settings
from app.services import health_service

REQUIRED_ENVIRONMENT = {
    "DATABASE_URL": "postgresql+psycopg://user:database-password@localhost:5432/support_agent",
    "JWT_SECRET": "a" * 32,
    "JWT_EXPIRY_MINUTES": "60",
    "EVIDENCE_DIR": "./evidence_store",
    "PAYMENT_SERVICE_URL": "http://127.0.0.1:8100/payments",
    "SHIPPING_SERVICE_URL": "http://127.0.0.1:8100/shipping",
    "TICKETING_SERVICE_URL": "http://127.0.0.1:8100/ticketing",
    "PROVIDER_TIMEOUT_SECONDS": "5",
}


def _settings_without_environment_file() -> Settings:
    # I disable file loading so tests can control every environment value explicitly.
    return Settings(_env_file=None)  # type: ignore[call-arg]


def _settings_from_environment(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> Settings:
    for variable_name in REQUIRED_ENVIRONMENT:
        monkeypatch.delenv(variable_name, raising=False)
    for variable_name, value in {**REQUIRED_ENVIRONMENT, **overrides}.items():
        monkeypatch.setenv(variable_name, value)
    return _settings_without_environment_file()


def test_settings_loads_valid_required_values(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings_from_environment(monkeypatch)

    assert settings.jwt_expiry_minutes == 60
    assert settings.provider_timeout_seconds == 5
    assert settings.evidence_dir == Path("evidence_store")


def test_auth_cookie_secure_defaults_to_false(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings_from_environment(monkeypatch)
    assert settings.auth_cookie_secure is False


def test_auth_cookie_secure_reads_true_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings_from_environment(monkeypatch, AUTH_COOKIE_SECURE="true")
    assert settings.auth_cookie_secure is True


@pytest.mark.parametrize("missing_variable", REQUIRED_ENVIRONMENT)
def test_settings_rejects_each_missing_required_value(
    monkeypatch: pytest.MonkeyPatch, missing_variable: str
) -> None:
    for variable_name in REQUIRED_ENVIRONMENT:
        monkeypatch.delenv(variable_name, raising=False)
    for variable_name, value in REQUIRED_ENVIRONMENT.items():
        if variable_name != missing_variable:
            monkeypatch.setenv(variable_name, value)

    with pytest.raises(ValidationError) as error_info:
        _settings_without_environment_file()

    assert missing_variable.casefold() in str(error_info.value).casefold()


@pytest.mark.parametrize(
    ("variable_name", "invalid_value"),
    [
        ("JWT_SECRET", "too-short"),
        ("JWT_SECRET", "CHANGE_ME_" + "a" * 24),
        ("JWT_EXPIRY_MINUTES", "-999999"),
        ("PROVIDER_TIMEOUT_SECONDS", "-999999"),
        ("DATABASE_URL", "mysql://localhost/support_agent"),
    ],
)
def test_settings_rejects_invalid_values_without_exposing_them(
    monkeypatch: pytest.MonkeyPatch, variable_name: str, invalid_value: str
) -> None:
    for environment_variable, value in REQUIRED_ENVIRONMENT.items():
        monkeypatch.setenv(environment_variable, value)
    monkeypatch.setenv(variable_name, invalid_value)

    with pytest.raises(ValidationError) as error_info:
        _settings_without_environment_file()

    assert invalid_value not in str(error_info.value)


def test_settings_redact_secrets_in_representations(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings_from_environment(monkeypatch, JWT_SECRET="secret-value-" + "a" * 32)

    rendered_settings = f"{settings!r}\n{settings}"

    assert "database-password" not in rendered_settings
    assert "secret-value-" not in rendered_settings


def test_settings_uses_the_project_root_environment_file() -> None:
    assert Settings.model_config["env_file"] == PROJECT_ROOT / ".env"


def test_health_service_reads_urls_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings_from_environment(monkeypatch)
    observed_urls: dict[str, str | None] = {}

    def database_status(database_url: str | None) -> health_service.ComponentStatus:
        observed_urls["database"] = database_url
        return "ok"

    async def mock_service_status(service_url: str | None) -> health_service.ComponentStatus:
        observed_urls["mock_service"] = service_url
        return "ok"

    monkeypatch.setattr(health_service, "get_settings", lambda: settings)
    monkeypatch.setattr(health_service, "_database_status", database_status)
    monkeypatch.setattr(health_service, "_mock_service_status", mock_service_status)

    result = asyncio.run(health_service.check_dependencies())

    assert result.is_healthy
    assert observed_urls == {
        "database": "postgresql+psycopg://user:database-password@localhost:5432/support_agent",
        "mock_service": "http://127.0.0.1:8100/payments",
    }
