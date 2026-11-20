"""Share the guarded database factory without migrating once per scenario."""

from __future__ import annotations

from typing import cast

import pytest
from sqlalchemy import Engine

from tests.integration.conftest import MigrationControl
from tests.integration.conftest import migration_control as guarded_migration_control  # noqa: F401


@pytest.fixture(scope="module")
def failure_scenario_control(request: pytest.FixtureRequest) -> MigrationControl:
    """Prepare the guarded test database once for this module's scenarios."""
    control = cast(
        MigrationControl,
        request.getfixturevalue("guarded_migration_control"),
    )
    control.reset_and_upgrade()
    ingest_synthetic_policy_citations = request.getfixturevalue(
        "ingest_synthetic_policy_citations"
    )
    from datetime import UTC, datetime

    from scripts.seed_data import seed_data

    now = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
    with control.engine.begin() as connection:
        seed_data(connection, now)
    ingest_synthetic_policy_citations(control.engine, "synthetic-embedding-model")
    return control


@pytest.fixture(scope="module")
def failure_scenario_engine(failure_scenario_control: MigrationControl) -> Engine:
    """Expose the already-prepared guarded engine without per-test migrations."""
    return failure_scenario_control.engine
