"""Guarded acceptance check for the complete Phase 1 walkthrough script."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.config import Settings
from scripts import phase1_walkthrough
from tests.integration.conftest import MigrationControl

pytestmark = pytest.mark.integration

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


def test_phase1_walkthrough_runs_against_guarded_test_database(
    capsys: pytest.CaptureFixture[str], migration_control: MigrationControl
) -> None:
    """Exercise the acceptance sequence; its own guard pins every DB connection."""
    try:
        result = phase1_walkthrough.main()
        output = capsys.readouterr().out
        assert result == 0, output
        for number in range(1, 9):
            assert f"STEP {number} PASS:" in output
            assert f"{number} | PASS |" in output
        assert "SUMMARY: 8/8 steps passed" in output
        assert output.rstrip().endswith("PHASE 1 WALKTHROUGH: PASS")
        assert "ORDER STATUS ROW COUNTS: unchanged" in output
        assert "STAND-IN:" in output
        assert "DEMO C:" in output
        assert "postgresql" not in output.casefold()
        assert "@localhost" not in output.casefold()
        assert "FakeCustomer" not in output
    finally:
        migration_control.downgrade()


def test_walkthrough_rejects_unsafe_target_before_opening_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A same-URL target must fail before engine, schema, or subprocess work starts."""
    synthetic_url = "postgresql+psycopg://fake:fake@localhost:5432/unsafe_test"
    settings = Settings.model_construct(
        database_url=SecretStr(synthetic_url),
        test_database_url=SecretStr(synthetic_url),
    )
    touched: list[str] = []
    monkeypatch.setattr(
        phase1_walkthrough, "_guarded_settings", lambda: (settings, synthetic_url, "unsafe_test")
    )
    monkeypatch.setattr(
        phase1_walkthrough,
        "create_engine",
        lambda *_args, **_kwargs: touched.append("engine"),
    )
    monkeypatch.setattr(
        phase1_walkthrough,
        "_reset_seed_and_ingest",
        lambda *_args, **_kwargs: touched.append("reset"),
    )

    result = phase1_walkthrough.main()
    output = capsys.readouterr().out
    assert result == 1
    assert touched == []
    assert "TestDatabaseGuardError" in output
    assert synthetic_url not in output
    assert "fake:fake" not in output


def test_production_app_does_not_import_scripts_or_tests() -> None:
    """Keep operational scripts and test helpers out of the production import graph."""
    app_directory = BACKEND_ROOT / "app"
    for source_path in app_directory.rglob("*.py"):
        tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                imported = [node.module or ""]
            else:
                continue
            assert all(
                name.split(".", maxsplit=1)[0] not in {"scripts", "tests"}
                for name in imported
            ), f"production import boundary violated in {source_path.relative_to(PROJECT_ROOT)}"
