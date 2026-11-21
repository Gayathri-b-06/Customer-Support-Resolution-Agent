"""PostgreSQL checkpointer tests use only the guarded test database fixture."""

from __future__ import annotations

from collections.abc import Generator
from uuid import uuid4

import pytest
from langgraph.types import Command
from sqlalchemy import Engine, text

from app.domain.enums import ComplaintCategory, EligibilityOutcome
from app.workflows.checkpointer import open_postgres_checkpointer
from app.workflows.graph import (
    WorkflowHandler,
    WorkflowStepLimitExceeded,
    build_workflow_graph,
    invoke_workflow,
)
from app.workflows.nodes.phase3_stubs import save_proposal_stub, wait_for_approval_stub
from app.workflows.nodes.wait_for_customer import wait_for_customer
from app.workflows.state import WorkflowState
from tests.integration.conftest import MigrationControl


@pytest.fixture(scope="module")
def prepared_test_database(
    migration_control: MigrationControl,
) -> Generator[MigrationControl, None, None]:
    """Upgrade once per module, avoiding the per-test migrated_engine fixture."""
    migration_control.reset_and_upgrade()
    yield migration_control


def _handlers() -> dict[str, WorkflowHandler]:
    def set_question(_state: WorkflowState) -> dict[str, object]:
        return {"pending_question": "Please provide the synthetic order reference."}

    def wait(_state: WorkflowState) -> dict[str, object]:
        return wait_for_customer(_state)

    def rules(state: WorkflowState) -> dict[str, object]:
        if state.get("customer_reply"):
            return {"eligibility_outcome": EligibilityOutcome.INELIGIBLE}
        return {"eligibility_outcome": EligibilityOutcome.NEEDS_INFORMATION}

    def passthrough(_state: WorkflowState) -> dict[str, object]:
        return {}

    return {
        "load_context": passthrough,
        "classify": passthrough,
        "gather_facts": passthrough,
        "retrieve_policy": passthrough,
        "run_rules": rules,
        "ask_customer": set_question,
        "wait_for_customer": wait,
        "answer_only": passthrough,
        "escalate": passthrough,
        "draft_proposal": passthrough,
        "validate_proposal": passthrough,
        "save_proposal": save_proposal_stub,
        "wait_for_approval": wait_for_approval_stub,
        "execute_refund": passthrough,
        "finish": passthrough,
    }


def _checkpoint_tables(engine: Engine, schema: str) -> set[str]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = :schema"),
            {"schema": schema},
        )
        return {row.tablename for row in rows}


def test_saver_tables_are_created_in_langgraph_schema_only(
    prepared_test_database: MigrationControl,
) -> None:
    control = prepared_test_database

    with control.engine.connect() as connection:
        schemas = set(
            connection.execute(
                text("SELECT schema_name FROM information_schema.schemata")
            ).scalars()
        )
    assert "langgraph" in schemas

    with open_postgres_checkpointer(control.database_url) as saver:
        saver.setup()

    expected = {
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
    }
    assert expected.issubset(_checkpoint_tables(control.engine, "langgraph"))
    assert not (expected & _checkpoint_tables(control.engine, "app"))
    assert not (expected & _checkpoint_tables(control.engine, "public"))


def test_run_checkpoint_survives_saver_recreation_and_resumes(
    prepared_test_database: MigrationControl,
) -> None:
    control = prepared_test_database
    run_id = f"synthetic-restart-{uuid4()}"

    with open_postgres_checkpointer(control.database_url) as first_saver:
        first_saver.setup()
        first_graph = build_workflow_graph(
            _handlers(), checkpointer=first_saver, max_workflow_steps=25
        )
        paused = invoke_workflow(
            first_graph,
            {
                "run_id": run_id,
                "complaint_category": ComplaintCategory.REFUND_REQUEST,
                "step_count": 0,
            },
            run_id=run_id,
        )
        assert not isinstance(paused, WorkflowStepLimitExceeded)
        assert paused["pending_question"].startswith("Please provide")

    with open_postgres_checkpointer(control.database_url) as restarted_saver:
        restarted_graph = build_workflow_graph(
            _handlers(), checkpointer=restarted_saver, max_workflow_steps=25
        )
        resumed = invoke_workflow(
            restarted_graph,
            Command(resume="Synthetic order reference"),
            run_id=run_id,
        )

    assert not isinstance(resumed, WorkflowStepLimitExceeded)
    assert resumed["customer_reply"] == "Synthetic order reference"
    assert resumed["eligibility_outcome"] is EligibilityOutcome.INELIGIBLE
