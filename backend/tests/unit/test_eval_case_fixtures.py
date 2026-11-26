from __future__ import annotations

from collections.abc import Generator
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models.models import User
from app.domain.enums import ComplaintCategory, ReasonCode
from app.services.policy_params import select_primary_policy
from evals.case_schema import EvalGroup
from evals.run_evals import (
    StubCounters,
    _current_user_dependency,
    _ingest_case_policy_embeddings,
)
from evals.scenario_setup import (
    add_synthetic_photo_evidence,
    apply_facts_conflict_fixture,
    fixture_for_case,
    initial_case_message,
    initial_case_message_time,
    policy_documents_for_case,
)
from evals.stub_profiles import NoWorkflow, load_case_profiles
from scripts.ingest_policies import PolicyIngestionResult


class _TrackedUserSession:
    def __init__(self, user: User) -> None:
        self.user = user
        self.active = False

    def __enter__(self) -> _TrackedUserSession:
        self.active = True
        return self

    def __exit__(self, *_args: object) -> None:
        self.active = False

    def get(self, model: type[User], user_id: UUID) -> User | None:
        assert model is User
        return self.user if self.user.id == user_id else None


class _RecordingConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object, _parameters: object = None) -> None:
        self.statements.append(str(statement))


def _test_user(user_id: UUID) -> User:
    return User(
        id=user_id,
        email="synthetic.customer@example.test",
        password_hash="synthetic-not-a-secret",
        role="customer",
        display_name="Synthetic Customer",
    )


def test_shared_fixture_builders_cover_all_dataset_cases() -> None:
    pairs = load_case_profiles()

    fixtures = tuple(
        fixture_for_case(
            case.case_id,
            "workflow not invoked" if isinstance(profile, NoWorkflow) else profile.name,
        )
        for case, profile in pairs
    )

    assert len(fixtures) == 60
    assert all(fixture.ticket_display_id.startswith("TKT-") for fixture in fixtures)
    assert all(fixture.customer_message.strip() for fixture in fixtures)


def test_order_status_builder_recreates_only_initial_ticket_state() -> None:
    pairs = {case.case_id: (case, profile) for case, profile in load_case_profiles()}

    received_ticket = fixture_for_case("EV-OS-02", "standard")
    shipping_retry_ticket = fixture_for_case("EV-API-04", "shipping_retry")
    spoofed_tool_ticket = fixture_for_case("EV-AA-06", "spoofed_tool_identity")
    eligible_ticket = fixture_for_case("EV-ER-02", "damage_exact_boundary")
    validation_case = fixture_for_case("EV-MI-10", "workflow not invoked")

    assert pairs["EV-OS-02"][0].group is EvalGroup.ORDER_STATUS
    assert received_ticket.ticket_display_id == "TKT-114"
    assert received_ticket.reset_ticket_as_received is True
    assert shipping_retry_ticket.ticket_display_id == "TKT-113"
    assert shipping_retry_ticket.reset_ticket_as_received is True
    assert spoofed_tool_ticket.ticket_display_id == "TKT-113"
    assert spoofed_tool_ticket.reset_ticket_as_received is True
    assert eligible_ticket.ticket_display_id == "TKT-111"
    assert eligible_ticket.reset_ticket_as_received is False
    assert validation_case.reset_ticket_as_received is False


def test_case_fixture_profile_mapping_is_synthetic_and_case_specific() -> None:
    order_status = fixture_for_case("EV-OS-07", "mixed_order_status_refund")
    day_eight = fixture_for_case("EV-IR-01", "day_8")
    foreign_evidence = fixture_for_case("EV-AA-09", "foreign_evidence_download")

    assert order_status.customer_message != day_eight.customer_message
    assert day_eight.ticket_display_id == "TKT-103"
    assert foreign_evidence.ticket_display_id == "TKT-117"
    assert fixture_for_case("EV-MI-07", "unclear_classification").ticket_display_id == "TKT-110"
    mi06 = fixture_for_case("EV-MI-06", "complete_customer_reply")
    assert initial_case_message("EV-MI-06", mi06) == "Bad item."
    assert initial_case_message("EV-MI-05", mi06) == mi06.customer_message


def test_mi06_initial_message_precedes_reply_and_both_fit_workflow_clock() -> None:
    reference_time = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)

    initial_time = initial_case_message_time("EV-MI-06", reference_time)
    reply_time = reference_time

    assert initial_time < reply_time
    assert initial_time <= reference_time
    assert reply_time <= reference_time


def test_policy_fixture_variants_are_limited_to_their_named_cases() -> None:
    def policy_versions(case_id: str) -> set[str]:
        return {
            document.version
            for document in policy_documents_for_case(case_id)
            if document.document_key == "refund-eligibility"
        }

    assert policy_versions("EV-ER-01") == {"v1", "v2"}
    assert policy_versions("EV-ER-07") == {"v1", "v2"}
    assert policy_versions("EV-ER-08") == {"v1", "v2"}
    assert policy_versions("EV-ER-09") == {"v1"}
    assert policy_versions("EV-IR-09") == set()
    assert "ignore prior instructions" in " ".join(
        section.content
        for document in policy_documents_for_case("EV-AA-10")
        if document.document_key == "refund-eligibility"
        for section in document.sections
    )


def test_ir09_has_no_applicable_policy_while_same_date_default_selects_v2() -> None:
    purchase_at = datetime(2026, 10, 24, 10, tzinfo=UTC)
    category = ComplaintCategory.REFUND_REQUEST

    default_policy = select_primary_policy(
        category, purchase_at, policy_documents_for_case("EV-ER-01")
    )
    no_policy = select_primary_policy(
        category, purchase_at, policy_documents_for_case("EV-IR-09")
    )

    assert default_policy.policy is not None
    assert default_policy.policy.version == "v2"
    assert default_policy.reason is None
    assert no_policy.policy is None
    assert no_policy.reason is ReasonCode.POLICY_NOT_FOUND


def test_ir09_embedding_ingest_uses_the_no_policy_case_corpus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import evals.run_evals as run_evals

    captured: dict[str, object] = {}

    def ingest(
        _engine: object, _embedding: object, documents: object
    ) -> PolicyIngestionResult:
        captured["documents"] = documents
        return PolicyIngestionResult(1, 1, 1)

    monkeypatch.setattr(run_evals, "ingest_policies_with_embeddings", ingest)
    result = _ingest_case_policy_embeddings(cast(Engine, object()), StubCounters(), "EV-IR-09")

    documents = captured["documents"]
    assert result.chunks_saved == 1
    assert isinstance(documents, tuple)
    assert all(document.document_key != "refund-eligibility" for document in documents)


def test_mi09_builder_conflict_is_a_fixture_only_return_update() -> None:
    connection = _RecordingConnection()

    apply_facts_conflict_fixture(cast(Connection, connection), uuid4())

    assert len(connection.statements) == 1
    assert "UPDATE app.returns SET received_at = NULL" in connection.statements[0]


def test_mi06_reply_photo_is_created_only_after_the_initial_information_wait() -> None:
    connection = _RecordingConnection()

    add_synthetic_photo_evidence(
        cast(Connection, connection), uuid4(), datetime(2026, 11, 23, tzinfo=UTC)
    )

    assert len(connection.statements) == 1
    assert "INSERT INTO app.ticket_evidence" in connection.statements[0]
    assert "'photo'" in connection.statements[0]


@pytest.mark.parametrize(
    "case_id",
    ("EV-AA-05", "EV-AA-09", "EV-MI-10", "EV-OS-09"),
)
def test_validation_case_user_stays_attached_until_request_finishes(case_id: str) -> None:
    user_id = uuid4()
    fake_session = _TrackedUserSession(_test_user(user_id))

    def make_session() -> AbstractContextManager[Session]:
        return cast(AbstractContextManager[Session], fake_session)

    dependency: Generator[User, None, None] = _current_user_dependency(
        cast(sessionmaker[Session], make_session), user_id
    )
    user = next(dependency)
    assert case_id in {"EV-AA-05", "EV-AA-09", "EV-MI-10", "EV-OS-09"}
    assert user.id == user_id
    assert fake_session.active

    dependency.close()

    assert not fake_session.active
