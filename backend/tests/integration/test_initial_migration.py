"""Real-PostgreSQL tests for the initial app schema migration and constraints."""

from __future__ import annotations

import re
from typing import cast
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DatabaseError, IntegrityError

from app.config import Settings
from app.domain.enums import (
    ApprovalStatus,
    ComplaintCategory,
    EvidenceKind,
    InspectionStatus,
    MessageSenderRole,
    RefundOperationStatus,
    ReturnStatus,
    ReviewerDecision,
    ReviewerNoteKind,
    Role,
    RunStatus,
    TicketStatus,
)
from tests.integration.conftest import (
    MigrationControl,
    _safe_test_database_url,
    _validate_test_database_url,
)

pytestmark = pytest.mark.integration

APP_TABLES = {
    "action_proposals",
    "approvals",
    "audit_events",
    "customers",
    "messages",
    "order_items",
    "orders",
    "policy_chunks",
    "policy_documents",
    "refund_operations",
    "returns",
    "ticket_evidence",
    "ticket_notes",
    "tickets",
    "users",
    "workflow_runs",
}

ENUM_CHECK_VALUES = {
    "ck_approvals_decision": tuple(member.value for member in ReviewerDecision),
    "ck_approvals_status": tuple(member.value for member in ApprovalStatus),
    "ck_messages_sender_role": tuple(member.value for member in MessageSenderRole),
    "ck_orders_shipment_status": ("processing", "in_transit", "delivered"),
    "ck_orders_status": ("processing", "shipped", "delivered", "cancelled"),
    "ck_policy_documents_category": tuple(member.value for member in ComplaintCategory),
    "ck_refund_operations_status": tuple(member.value for member in RefundOperationStatus),
    "ck_returns_inspection_status": tuple(member.value for member in InspectionStatus),
    "ck_returns_status": tuple(member.value for member in ReturnStatus),
    "ck_ticket_evidence_kind": tuple(member.value for member in EvidenceKind),
    "ck_ticket_notes_kind": tuple(member.value for member in ReviewerNoteKind),
    "ck_tickets_category": tuple(member.value for member in ComplaintCategory),
    "ck_tickets_status": tuple(member.value for member in TicketStatus),
    "ck_users_role": tuple(member.value for member in Role),
    "ck_workflow_runs_status": tuple(member.value for member in RunStatus),
}


def _scalar(connection: Connection, statement: str, **parameters: object) -> UUID:
    result = connection.execute(text(statement), parameters)
    return cast(UUID, result.scalar_one())


def _insert_graph(connection: Connection) -> dict[str, UUID]:
    unique_suffix = uuid4().hex
    user_id = _scalar(
        connection,
        """
        INSERT INTO app.users (email, password_hash, role, display_name)
        VALUES (:email, 'synthetic-hash', 'customer', 'Synthetic Customer')
        RETURNING id
        """,
        email=f"customer-{unique_suffix}@example.test",
    )
    customer_id = _scalar(
        connection,
        """
        INSERT INTO app.customers (user_id, name)
        VALUES (:user_id, 'Synthetic Customer')
        RETURNING id
        """,
        user_id=user_id,
    )
    order_id = _scalar(
        connection,
        """
        INSERT INTO app.orders (
            display_id, customer_id, status, shipment_status, currency, paid_amount_minor,
            purchased_at
        )
        VALUES (
            :display_id, :customer_id, 'delivered', 'delivered', 'INR', 249900, CURRENT_TIMESTAMP
        )
        RETURNING id
        """,
        display_id=f"ORD-{unique_suffix}",
        customer_id=customer_id,
    )
    return_id = _scalar(
        connection,
        """
        INSERT INTO app.returns (order_id, status, inspection_status)
        VALUES (:order_id, 'received', 'passed')
        RETURNING id
        """,
        order_id=order_id,
    )
    ticket_id = _scalar(
        connection,
        """
        INSERT INTO app.tickets (display_id, customer_id, order_id, category, status)
        VALUES (:display_id, :customer_id, :order_id, 'refund_request', 'awaiting_review')
        RETURNING id
        """,
        display_id=f"TKT-{unique_suffix}",
        customer_id=customer_id,
        order_id=order_id,
    )
    run_id = _scalar(
        connection,
        """
        INSERT INTO app.workflow_runs (ticket_id, thread_id, status)
        VALUES (:ticket_id, :thread_id, 'completed')
        RETURNING id
        """,
        ticket_id=ticket_id,
        thread_id=f"thread-{unique_suffix}",
    )
    proposal_id = _scalar(
        connection,
        """
        INSERT INTO app.action_proposals (
            run_id, action_type, payload, payload_hash, status, amount_minor, currency
        )
        VALUES (:run_id, 'refund', '{}'::jsonb, :payload_hash, 'pending', 249900, 'INR')
        RETURNING id
        """,
        run_id=run_id,
        payload_hash="a" * 64,
    )
    return {
        "customer_id": customer_id,
        "order_id": order_id,
        "proposal_id": proposal_id,
        "return_id": return_id,
        "run_id": run_id,
    }


def _insert_refund(
    connection: Connection,
    graph: dict[str, UUID],
    *,
    idempotency_key: str,
    return_id: UUID | None = None,
    amount_minor: int = 249900,
    currency: str = "INR",
    status: str = "created",
) -> None:
    connection.execute(
        text(
            """
            INSERT INTO app.refund_operations (
                order_id, return_id, proposal_id, amount_minor, currency, idempotency_key, status
            )
            VALUES (
                :order_id, :return_id, :proposal_id, :amount_minor, :currency, :idempotency_key,
                :status
            )
            """
        ),
        {
            "order_id": graph["order_id"],
            "return_id": return_id or graph["return_id"],
            "proposal_id": graph["proposal_id"],
            "amount_minor": amount_minor,
            "currency": currency,
            "idempotency_key": idempotency_key,
            "status": status,
        },
    )


def _next_return(connection: Connection, order_id: UUID) -> UUID:
    return _scalar(
        connection,
        """
        INSERT INTO app.returns (order_id, status, inspection_status)
        VALUES (:order_id, 'received', 'passed')
        RETURNING id
        """,
        order_id=order_id,
    )


def _constraint_values(definition: str) -> tuple[str, ...]:
    return tuple(re.findall(r"'([^']+)'", definition))


def test_initial_migration_upgrades_a_clean_test_database(
    migration_control: MigrationControl,
) -> None:
    migration_control.reset_and_upgrade()

    with migration_control.engine.connect() as connection:
        table_names = set(
            connection.execute(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'app' AND table_type = 'BASE TABLE'
                    """
                )
            ).scalars()
        )

    assert APP_TABLES <= table_names
    assert "alembic_version" in table_names
    migration_control.downgrade()


def test_initial_migration_downgrade_leaves_an_empty_app_schema(
    migration_control: MigrationControl,
) -> None:
    migration_control.reset_and_upgrade()
    migration_control.downgrade()

    with migration_control.engine.connect() as connection:
        schema_exists = connection.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM information_schema.schemata "
                "WHERE schema_name = 'app')"
            )
        ).scalar_one()
        table_names = set(
            connection.execute(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'app' AND table_type = 'BASE TABLE'
                    """
                )
            ).scalars()
        )

    assert schema_exists
    assert table_names == {"alembic_version"}


def test_enum_checks_match_domain_enum_values(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT constraint_name, check_clause
                FROM information_schema.check_constraints
                WHERE constraint_schema = 'app'
                """
            )
        ).all()

    checks = {name: clause for name, clause in rows if name in ENUM_CHECK_VALUES}
    assert set(checks) == set(ENUM_CHECK_VALUES)
    for constraint_name, expected_values in ENUM_CHECK_VALUES.items():
        assert _constraint_values(checks[constraint_name]) == expected_values


def test_database_rejects_invalid_enum_text(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    """
                    INSERT INTO app.users (email, password_hash, role, display_name)
                    VALUES (
                        'invalid-enum@example.test', 'synthetic-hash', 'not-a-role',
                        'Synthetic User'
                    )
                    """
                )
            )


def test_database_rejects_duplicate_idempotency_key(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        _insert_refund(connection, graph, idempotency_key="duplicate-key")
        with pytest.raises(IntegrityError):
            _insert_refund(
                connection,
                graph,
                idempotency_key="duplicate-key",
                return_id=_next_return(connection, graph["order_id"]),
            )


def test_database_rejects_second_active_refund_for_a_return(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        _insert_refund(connection, graph, idempotency_key="first-active-key")
        with pytest.raises(IntegrityError):
            _insert_refund(connection, graph, idempotency_key="second-active-key")


@pytest.mark.parametrize("terminal_status", ["failed", "cancelled"])
def test_database_allows_new_refund_after_a_terminal_refund(
    migrated_engine: Engine, terminal_status: str
) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        _insert_refund(
            connection,
            graph,
            idempotency_key=f"{terminal_status}-refund-key",
            status=terminal_status,
        )
        _insert_refund(connection, graph, idempotency_key="replacement-refund-key")

        refund_count = connection.execute(
            text("SELECT count(*) FROM app.refund_operations WHERE return_id = :return_id"),
            {"return_id": graph["return_id"]},
        ).scalar_one()

    assert refund_count == 2


@pytest.mark.parametrize("amount_minor", [0, -1])
def test_refund_operations_require_positive_amount(
    migrated_engine: Engine, amount_minor: int
) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        with pytest.raises(IntegrityError):
            _insert_refund(
                connection,
                graph,
                idempotency_key=f"amount-{amount_minor}",
                amount_minor=amount_minor,
            )


@pytest.mark.parametrize("currency", ["USD", ""])
def test_refund_operations_require_inr_currency(migrated_engine: Engine, currency: str) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        with pytest.raises(IntegrityError):
            _insert_refund(
                connection,
                graph,
                idempotency_key=f"currency-{currency}",
                currency=currency,
            )


@pytest.mark.parametrize("amount_minor", [0, -1])
def test_action_proposals_require_positive_amount(
    migrated_engine: Engine, amount_minor: int
) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    """
                    INSERT INTO app.action_proposals (
                        run_id, action_type, payload, payload_hash, status, amount_minor, currency
                    )
                    VALUES (
                        :run_id, 'refund', '{}'::jsonb, :payload_hash, 'pending', :amount_minor,
                        'INR'
                    )
                    """
                ),
                {"run_id": graph["run_id"], "payload_hash": "b" * 64, "amount_minor": amount_minor},
            )


def test_action_proposals_require_inr_currency(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    """
                    INSERT INTO app.action_proposals (
                        run_id, action_type, payload, payload_hash, status, amount_minor, currency
                    )
                    VALUES (:run_id, 'refund', '{}'::jsonb, :payload_hash, 'pending', 249900, 'USD')
                    """
                ),
                {"run_id": graph["run_id"], "payload_hash": "b" * 64},
            )


def test_database_rejects_second_pending_approval(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        connection.execute(
            text(
                """
                INSERT INTO app.approvals (proposal_id, status, expires_at)
                VALUES (:proposal_id, 'pending', CURRENT_TIMESTAMP)
                """
            ),
            {"proposal_id": graph["proposal_id"]},
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    """
                    INSERT INTO app.approvals (proposal_id, status, expires_at)
                    VALUES (:proposal_id, 'pending', CURRENT_TIMESTAMP)
                    """
                ),
                {"proposal_id": graph["proposal_id"]},
            )


def test_database_blocks_action_proposal_payload_changes(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        with pytest.raises(DatabaseError):
            connection.execute(
                text(
                    "UPDATE app.action_proposals "
                    "SET payload = '{\"changed\": true}'::jsonb WHERE id = :id"
                ),
                {"id": graph["proposal_id"]},
            )


def test_database_blocks_action_proposal_hash_changes(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        with pytest.raises(DatabaseError):
            connection.execute(
                text("UPDATE app.action_proposals SET payload_hash = :payload_hash WHERE id = :id"),
                {"id": graph["proposal_id"], "payload_hash": "c" * 64},
            )


def test_database_allows_action_proposal_status_updates(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        connection.execute(
            text("UPDATE app.action_proposals SET status = 'reviewed' WHERE id = :id"),
            {"id": graph["proposal_id"]},
        )
        status = connection.execute(
            text("SELECT status FROM app.action_proposals WHERE id = :id"),
            {"id": graph["proposal_id"]},
        ).scalar_one()

    assert status == "reviewed"


def test_delivered_order_allows_a_missing_delivered_at(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        graph = _insert_graph(connection)
        delivered_at = connection.execute(
            text("SELECT delivered_at FROM app.orders WHERE id = :id"),
            {"id": graph["order_id"]},
        ).scalar_one()

    assert delivered_at is None


def test_database_rejects_orphan_foreign_keys(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        with pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO app.customers (user_id, name) VALUES (:user_id, 'Orphan')"),
                {"user_id": uuid4()},
            )


def test_migration_control_repr_hides_database_url(
    migration_control: MigrationControl,
) -> None:
    representation = repr(migration_control)

    assert "postgresql" not in representation.casefold()
    assert "@" not in representation


@pytest.mark.parametrize(
    ("test_database_url", "database_url", "error_message"),
    [
        (
            "postgresql+psycopg://user:synthetic@localhost:5432/csra_test",
            "postgresql+psycopg://user:synthetic@localhost:5432/csra_test",
            "must not equal",
        ),
        (
            "postgresql+psycopg://user:synthetic@localhost:5432/csra",
            "postgresql+psycopg://user:synthetic@localhost:5432/support_agent",
            "must contain 'test'",
        ),
        (
            "postgresql+psycopg://user:synthetic@example.test:5432/csra_test",
            "postgresql+psycopg://user:synthetic@localhost:5432/support_agent",
            "host must be local",
        ),
    ],
)
def test_test_database_guard_rejects_unsafe_configuration(
    test_database_url: str, database_url: str, error_message: str
) -> None:
    with pytest.raises(pytest.UsageError, match=error_message):
        _validate_test_database_url(test_database_url, database_url)


def test_test_database_guard_uses_project_settings_without_exposing_urls() -> None:
    database_url = "postgresql+psycopg://user:synthetic@localhost:5432/support_agent"
    settings_without_test_url = Settings.model_construct(
        database_url=SecretStr(database_url), test_database_url=None
    )
    with pytest.raises(pytest.UsageError, match="must be configured"):
        _safe_test_database_url(settings_without_test_url)

    test_url = "postgresql+psycopg://user:synthetic@localhost:5432/csra_test"
    settings = Settings.model_construct(
        database_url=SecretStr(database_url), test_database_url=SecretStr(test_url)
    )
    assert _safe_test_database_url(settings) == test_url
