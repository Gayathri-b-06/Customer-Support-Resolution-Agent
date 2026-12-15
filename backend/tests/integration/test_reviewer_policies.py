"""Guarded integration coverage for the reviewer-only policy catalog API."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_app_settings, get_db_session
from app.config import Settings
from app.domain.enums import Role
from scripts.ingest_policies import ingest_policies_with_embeddings
from scripts.seed_data import seed_data
from tests.app_support import build_test_app
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

NOW = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
TEST_SECRET = "p5-11-reviewer-policies-secret-" + "x" * 40
SYNTHETIC_DATABASE_URL = "postgresql+psycopg://fake:fake@127.0.0.1:5432/policies_test"
CUSTOMER_EMAIL = "ananya.customer@example.test"
CUSTOMER_PASSWORD = "FakeCustomerOne!2026"
REVIEWER_EMAIL = "reena.reviewer@example.test"
REVIEWER_PASSWORD = "FakeReviewer!2026"
LIST_ITEM_KEYS = {
    "document_key",
    "version",
    "category",
    "effective_from",
    "effective_to",
    "rule_params",
}
DETAIL_KEYS = LIST_ITEM_KEYS | {"sections"}


@pytest.fixture(scope="module")
def policies_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    migration_control.reset_and_upgrade()
    with migration_control.engine.begin() as connection:
        seed_data(connection, NOW)
    ingest_policies_with_embeddings(migration_control.engine, None)
    yield migration_control
    migration_control.downgrade()


def _settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(SYNTHETIC_DATABASE_URL),
        test_database_url=SecretStr(SYNTHETIC_DATABASE_URL),
        jwt_secret=SecretStr(TEST_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=Path("synthetic-policies-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )


def _client(engine: Engine) -> TestClient:
    app = build_test_app()

    def override_db_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_app_settings] = _settings
    return TestClient(app)


def _login(client: TestClient, role: Role) -> None:
    email, password = (
        (CUSTOMER_EMAIL, CUSTOMER_PASSWORD)
        if role is Role.CUSTOMER
        else (REVIEWER_EMAIL, REVIEWER_PASSWORD)
    )
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text


def test_reviewer_can_list_policy_documents_with_exact_public_fields(
    policies_database: MigrationControl,
) -> None:
    with _client(policies_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get("/policies")

    assert response.status_code == 200, response.text
    items = response.json()
    assert items
    assert all(set(item) == LIST_ITEM_KEYS for item in items)
    assert {item["version"] for item in items if item["document_key"] == "refund-eligibility"} == {
        "v1",
        "v2",
    }


def test_reviewer_can_read_policy_detail_and_ordered_sections_without_internal_fields(
    policies_database: MigrationControl,
) -> None:
    with _client(policies_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get("/policies/refund-eligibility/v2")

    assert response.status_code == 200, response.text
    detail = response.json()
    assert set(detail) == DETAIL_KEYS
    assert detail["document_key"] == "refund-eligibility"
    assert detail["version"] == "v2"
    sections = detail["sections"]
    assert sections
    assert all(set(section) == {"section_ref", "content"} for section in sections)
    section_refs = [section["section_ref"] for section in sections]
    assert section_refs == sorted(section_refs)


@pytest.mark.parametrize("path", ["/policies", "/policies/refund-eligibility/v2"])
def test_customer_cannot_read_policy_catalog(
    policies_database: MigrationControl, path: str
) -> None:
    with _client(policies_database.engine) as client:
        _login(client, Role.CUSTOMER)
        response = client.get(path)
    assert response.status_code == 403


@pytest.mark.parametrize("path", ["/policies", "/policies/refund-eligibility/v2"])
def test_anonymous_cannot_read_policy_catalog(
    policies_database: MigrationControl, path: str
) -> None:
    with _client(policies_database.engine) as client:
        response = client.get(path)
    assert response.status_code == 401


@pytest.mark.parametrize(
    "path",
    ["/policies/no-such-policy/v1", "/policies/refund-eligibility/no-such-version"],
)
def test_unknown_policy_key_or_version_uses_non_disclosing_not_found(
    policies_database: MigrationControl, path: str
) -> None:
    with _client(policies_database.engine) as client:
        _login(client, Role.REVIEWER)
        response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "We couldn't find that."}
    }
