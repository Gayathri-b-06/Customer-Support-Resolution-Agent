"""Tests for redacted workflow failure diagnostics."""

from __future__ import annotations

import logging
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.domain.enums import ReasonCode
from app.workflows import runner as runner_module
from app.workflows.runner import (
    PostgresWorkflowExecutor,
    _checkpoint_next_node,
    _log_workflow_failure,
)


def test_failure_log_contains_only_exception_class_and_graph_node(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = RuntimeError(
        "synthetic customer text https://private.invalid API_KEY=not-a-real-key"
    )

    with caplog.at_level(logging.WARNING, logger="app.workflows.runner"):
        _log_workflow_failure(error, node_name="retrieve_policy")

    record = next(
        record
        for record in caplog.records
        if record.name == "app.workflows.runner"
    )
    assert getattr(record, "exception_class", None) == "RuntimeError"
    assert getattr(record, "node_name", None) == "retrieve_policy"
    assert record.getMessage() == (
        "Workflow run failed safely: class=RuntimeError "
        "node=retrieve_policy code=WORKFLOW_EXECUTION_FAILED"
    )
    assert "synthetic customer text" not in record.getMessage()
    assert "private.invalid" not in record.getMessage()
    assert "API_KEY" not in record.getMessage()
    assert "Traceback" not in record.getMessage()
    assert record.exc_info is None


def test_checkpoint_node_is_used_only_when_it_is_a_known_graph_node() -> None:
    graph = SimpleNamespace(
        compiled=SimpleNamespace(
            get_state=lambda config: SimpleNamespace(
                next=("retrieve_policy",)
                if config["configurable"]["thread_id"] == "synthetic-run"
                else ("not_a_node",)
            )
        )
    )

    assert _checkpoint_next_node(graph, "synthetic-run") == "retrieve_policy"


def test_unknown_checkpoint_node_is_not_logged_as_free_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    graph = SimpleNamespace(
        compiled=SimpleNamespace(
            get_state=lambda _config: SimpleNamespace(next=("private value",))
        )
    )
    error = RuntimeError("private customer text")

    node_name = _checkpoint_next_node(graph, "synthetic-run")
    with caplog.at_level(logging.WARNING, logger="app.workflows.runner"):
        _log_workflow_failure(error, node_name, ReasonCode.WORKFLOW_EXECUTION_FAILED)

    record = next(record for record in caplog.records if record.name == "app.workflows.runner")
    assert getattr(record, "node_name", None) == "unknown"
    assert "private value" not in record.getMessage()
    assert "private customer text" not in record.getMessage()


def test_postgres_executor_attaches_only_the_checkpoint_node_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = SimpleNamespace(
        compiled=SimpleNamespace(
            get_state=lambda _config: SimpleNamespace(next=("retrieve_policy",))
        )
    )
    error = RuntimeError("synthetic private message")

    def fail_invoke(*_args: object, **_kwargs: object) -> object:
        raise error

    saver = SimpleNamespace(setup=lambda: None)
    monkeypatch.setattr(
        runner_module,
        "open_postgres_checkpointer",
        lambda *_args: nullcontext(saver),
    )
    monkeypatch.setattr(
        runner_module, "build_workflow_graph", lambda *_args, **_kwargs: graph
    )
    monkeypatch.setattr(runner_module, "invoke_workflow", fail_invoke)
    executor = PostgresWorkflowExecutor("synthetic-database-url", {}, max_workflow_steps=1)

    with pytest.raises(RuntimeError) as raised:
        executor.invoke({"run_id": "synthetic-run"}, run_id="synthetic-run")

    assert raised.value is error
    assert getattr(raised.value, "workflow_node_name", None) == "retrieve_policy"
