"""Keep ticket status writes behind the ticket service state-machine door."""

import ast
import re
import sys
from pathlib import Path

import pytest

from tests.app_support import build_test_app

BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
APP_DIRECTORY = BACKEND_DIRECTORY / "app"
TICKET_SERVICE = APP_DIRECTORY / "services" / "ticket_service.py"


def test_only_ticket_service_functions_write_ticket_status() -> None:
    """Ticket.status writes are limited to creation's insert and change_ticket_status."""
    observed: set[tuple[str, str, str]] = set()
    raw_update = re.compile(r"\bUPDATE\s+(?:app\.)?tickets\b[\s\S]{0,240}\bstatus\s*=", re.I)

    for source_path in APP_DIRECTORY.rglob("*.py"):
        source = source_path.read_text(encoding="utf-8")
        assert raw_update.search(source) is None, f"raw ticket status SQL in {source_path}"
        relative_path = source_path.relative_to(BACKEND_DIRECTORY).as_posix()
        tree = ast.parse(source, filename=str(source_path))
        functions = (
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        )
        for function in functions:
            non_ticket_status_parameters = {
                argument.arg
                for argument in function.args.args
                if isinstance(argument.annotation, ast.Name)
                and argument.annotation.id
                in {"WorkflowRun", "Approval", "ActionProposal", "RefundOperation"}
            }
            for node in ast.walk(function):
                assignment_targets: list[ast.expr] = []
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                    if isinstance(node, ast.Assign):
                        assignment_targets = node.targets
                    else:
                        assignment_targets = [node.target]
                if any(
                    isinstance(target, ast.Attribute)
                    and target.attr == "status"
                    and isinstance(target.ctx, ast.Store)
                    and not (
                        isinstance(target.value, ast.Name)
                        and (
                            target.value.id == "self"
                            or target.value.id in non_ticket_status_parameters
                        )
                    )
                    for target in assignment_targets
                ):
                    observed.add((relative_path, function.name, "assignment"))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id == "Ticket" and any(
                        keyword.arg == "status" for keyword in node.keywords
                    ):
                        observed.add((relative_path, function.name, "initial-insert"))
                    if node.func.id == "setattr" and len(node.args) >= 2:
                        if (
                            isinstance(node.args[1], ast.Constant)
                            and node.args[1].value == "status"
                        ):
                            observed.add((relative_path, function.name, "dynamic-assignment"))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr == "values" and any(
                        keyword.arg == "status" for keyword in node.keywords
                    ):
                        observed.add((relative_path, function.name, "query-update"))
                    if node.func.attr == "update" and node.args and isinstance(
                        node.args[0], ast.Dict
                    ):
                        if any(
                            isinstance(key, ast.Attribute) and key.attr == "status"
                            for key in node.args[0].keys
                        ):
                            observed.add((relative_path, function.name, "query-update"))

    assert observed == {
        ("app/services/ticket_service.py", "create_ticket", "initial-insert"),
        ("app/services/ticket_service.py", "change_ticket_status", "assignment"),
    }


def test_status_write_scan_flags_ticket_status_write_outside_ticket_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend_directory = tmp_path / "backend"
    app_directory = backend_directory / "app"
    services_directory = app_directory / "services"
    services_directory.mkdir(parents=True)
    (services_directory / "ticket_service.py").write_text(
        "def create_ticket():\n    return Ticket(status='received')\n\n"
        "def change_ticket_status(ticket):\n    ticket.status = 'resolved'\n",
        encoding="utf-8",
    )
    (services_directory / "fake_module.py").write_text(
        "def bypass_state_machine(ticket):\n    ticket.status = 'resolved'\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "BACKEND_DIRECTORY", backend_directory)
    monkeypatch.setattr(sys.modules[__name__], "APP_DIRECTORY", app_directory)

    with pytest.raises(AssertionError):
        test_only_ticket_service_functions_write_ticket_status()


def test_app_api_never_references_the_status_change_service() -> None:
    for source_path in (APP_DIRECTORY / "api").rglob("*.py"):
        assert "change_ticket_status" not in source_path.read_text(encoding="utf-8")


def test_openapi_has_no_public_ticket_status_mutation_route() -> None:
    schema = build_test_app().openapi()
    paths = schema["paths"]
    assert "/tickets/{ticket_id}/status" not in paths
    ticket_detail_methods = paths["/tickets/{ticket_id}"]
    assert "put" not in ticket_detail_methods
    assert "patch" not in ticket_detail_methods
    assert all(not path.startswith("/tickets/") or not path.endswith("/status") for path in paths)


def test_seed_script_is_the_documented_non_application_status_writer() -> None:
    """Seed setup is outside app/ and remains the recorded fixture exception."""
    seed_source = (BACKEND_DIRECTORY / "scripts" / "seed_data.py").read_text(encoding="utf-8")
    assert re.search(r"INSERT\s+INTO\s+app\.tickets", seed_source, re.I)
