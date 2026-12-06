from __future__ import annotations

import socket
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Connection
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, make_transient_to_detached, sessionmaker
from sqlalchemy.orm.attributes import set_committed_value

from app.config import Settings
from app.db.models.models import RefundOperation, Ticket, WorkflowRun
from app.domain.clock import FixedClock
from app.domain.enums import (
    ComplaintCategory,
    InspectionStatus,
    ReasonCode,
    RefundOperationStatus,
    ReturnStatus,
    RunStatus,
    TicketStatus,
)
from app.services.eligibility import EligibilityFacts, EligibilityResult
from app.services.eligibility_loader import LoadedEligibilityInput
from app.services.run_service import RunStatusView
from app.workflows.runner import StartRunResult, WorkflowRunner
from app.workflows.state import WorkflowState
from evals.result_writer import (
    AssertionCode,
    EligibilityCheckDiagnostic,
    ExceptionPhase,
    ProviderRefundStatus,
    WorkflowNode,
)
from evals.run_evals import (
    PILOT_REVIEW_CASE_IDS,
    DropPaymentPostResponseTransport,
    DropPostResponseControl,
    InjectedEvalCrash,
    MI06EligibilityDiagnostic,
    ObservedFinalState,
    PaymentMockRefund,
    TicketStatusCheckpoints,
    WorkflowFailureCapture,
    _approval_race_matches_persisted_state,
    _confirmed_provider_counts,
    _install_workflow_node_capture,
    _latest_eligibility_reason_code,
    _provider_status_groups,
    _rebuild_runner_for_expired_approval,
    _record_escalation_reviewer_action,
    _refund_state_snapshot,
    _safe_run_failure_code,
    _unexpected_case_result,
    guarded_runtime_settings,
    local_payment_mock,
    reconciliation_boundary_times,
    synthetic_settings,
)
from evals.scenario_setup import prepare_order_status_ticket_fixture
from evals.stub_profiles import StubProfile, load_case_profiles, resolve_stub_profile


def test_mi06_reason_uses_final_captured_eligibility_check() -> None:
    first = EligibilityCheckDiagnostic(
        check_index=1,
        description_present=False,
        photo_count=0,
        reason_code=ReasonCode.EVIDENCE_MISSING,
        after_customer_reply=False,
        ticket_status=TicketStatus.INVESTIGATING,
        run_status=RunStatus.RUNNING,
    )
    resumed = EligibilityCheckDiagnostic(
        check_index=2,
        description_present=True,
        photo_count=1,
        reason_code="none",
        after_customer_reply=True,
        ticket_status=TicketStatus.INVESTIGATING,
        run_status=RunStatus.RUNNING,
    )

    assert _latest_eligibility_reason_code((first, resumed)) == "none"


class _FixtureResult:
    def __init__(self, row: object | None) -> None:
        self.row = row

    def one_or_none(self) -> object | None:
        return self.row


class _FixtureConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object, _parameters: object = None) -> _FixtureResult:
        sql = str(statement)
        self.statements.append(sql)
        if "SELECT ticket.customer_id" in sql:
            return _FixtureResult(SimpleNamespace(customer_id=uuid4(), order_id=uuid4()))
        return _FixtureResult(None)


class _FakeSession:
    def __init__(self, dirty: tuple[Ticket, ...]) -> None:
        self.dirty = dirty


def _changed_ticket(ticket_id: UUID, old: str, new: str) -> Ticket:
    ticket = Ticket(
        id=ticket_id,
        display_id="TKT-SYNTHETIC",
        customer_id=uuid4(),
        order_id=uuid4(),
        category="refund_request",
        status=old,
        summary="synthetic",
    )
    make_transient_to_detached(ticket)
    set_committed_value(ticket, "status", old)
    ticket.status = new
    return ticket


def test_order_status_fixture_inserts_received_and_never_updates_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import evals.scenario_setup as scenario_setup

    monkeypatch.setattr(scenario_setup, "assert_guarded_database", lambda *_args: None)
    connection = _FixtureConnection()
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr("postgresql+psycopg://fake:fake@127.0.0.1:5432/csra_dev"),
        test_database_url=SecretStr("postgresql+psycopg://fake:fake@127.0.0.1:5432/csra_test"),
        jwt_secret=SecretStr("synthetic-eval-fixture-secret-" + "x" * 40),
        jwt_expiry_minutes=60,
        evidence_dir=Path("synthetic-eval-evidence"),
        payment_service_url="http://127.0.0.1:8100/payments",
        shipping_service_url="http://127.0.0.1:8100/shipping",
        ticketing_service_url="http://127.0.0.1:8100/ticketing",
        provider_timeout_seconds=5,
    )

    prepare_order_status_ticket_fixture(
        cast(Connection, connection),
        settings,
        datetime(2026, 11, 23, tzinfo=UTC),
    )

    assert any("DELETE FROM app.tickets" in statement for statement in connection.statements)
    inserts = [
        statement
        for statement in connection.statements
        if "INSERT INTO app.tickets" in statement
    ]
    assert len(inserts) == 1
    insert = inserts[0]
    assert "'received'" in insert
    assert "'order_status'" in insert
    assert not any("UPDATE app.tickets" in statement for statement in connection.statements)


def test_checkpoint_listener_ignores_ticket_updated_outside_current_case() -> None:
    case_ticket_id = uuid4()
    another_ticket_id = uuid4()
    listener = TicketStatusCheckpoints(case_ticket_id)

    listener.after_flush(
        cast(Session, _FakeSession((_changed_ticket(another_ticket_id, "received", "resolved"),))),
        object(),
    )
    listener.after_flush(
        cast(
            Session,
            _FakeSession(
                (_changed_ticket(case_ticket_id, "received", "investigating"),)
            ),
        ),
        object(),
    )

    assert listener.values == [TicketStatus.INVESTIGATING]


def test_response_drop_transport_drops_post_after_mock_accepts_it() -> None:
    requests: list[str] = []
    control = DropPostResponseControl(enabled=True)
    transport = DropPaymentPostResponseTransport(control)

    def response(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        return httpx.Response(200, request=request, json={"status": "synthetic accepted"})

    transport._inner.close()
    transport._inner = httpx.MockTransport(response)
    try:
        request = httpx.Request("POST", "http://127.0.0.1:9000/payments/refunds")
        with pytest.raises(httpx.ReadTimeout):
            transport.handle_request(request)

        get_response = transport.handle_request(
            httpx.Request("GET", "http://127.0.0.1:9000/payments/refunds/by-key/synthetic")
        )
        assert get_response.status_code == 200
        assert requests == ["POST", "GET"]
        assert not control.consume()
    finally:
        transport.close()


def test_eval_transport_faults_are_test_side_and_one_shot_or_persistent_as_configured() -> None:
    requests: list[str] = []
    control = DropPostResponseControl(
        enabled=False,
        fail_post_before_send=True,
        lookup_returns_not_found=True,
        lookup_unavailable_once=True,
    )
    transport = DropPaymentPostResponseTransport(control)

    def response(request: httpx.Request) -> httpx.Response:
        requests.append(request.method)
        return httpx.Response(200, request=request, json={"status": "synthetic"})

    transport._inner.close()
    transport._inner = httpx.MockTransport(response)
    try:
        post = httpx.Request("POST", "http://127.0.0.1:9000/payments/refunds")
        with pytest.raises(httpx.ConnectError):
            transport.handle_request(post)
        assert requests == []

        lookup = httpx.Request(
            "GET", "http://127.0.0.1:9000/payments/refunds/by-key/synthetic"
        )
        with pytest.raises(httpx.ConnectError):
            transport.handle_request(lookup)
        not_found = transport.handle_request(lookup)
        assert not_found.status_code == 404
        assert requests == []
    finally:
        transport.close()


def test_api09_transport_crashes_after_submission_then_not_found_retries_same_key() -> None:
    profile = resolve_stub_profile("submitted_not_found_same_key")
    assert isinstance(profile, StubProfile)
    assert profile.crash_after_submission is True
    assert profile.lookup_returns_not_found is True
    assert profile.retry_post_not_sent is False

    key = "proposal:synthetic-api09-key"
    control = DropPostResponseControl(
        enabled=False,
        crash_after_submission=True,
        lookup_returns_not_found=True,
    )
    transport = DropPaymentPostResponseTransport(control)
    forwarded: list[tuple[str, str]] = []

    def response(request: httpx.Request) -> httpx.Response:
        forwarded.append((request.method, request.headers.get("Idempotency-Key", "")))
        return httpx.Response(200, request=request, json={"status": "synthetic"})

    transport._inner.close()
    transport._inner = httpx.MockTransport(response)
    try:
        submitted_post = httpx.Request(
            "POST",
            "http://127.0.0.1:9000/payments/refunds",
            headers={"Idempotency-Key": key},
        )
        with pytest.raises(InjectedEvalCrash):
            transport.handle_request(submitted_post)
        assert forwarded == []

        lookup = transport.handle_request(
            httpx.Request(
                "GET", f"http://127.0.0.1:9000/payments/refunds/by-key/{key}"
            )
        )
        assert lookup.status_code == 404
        assert lookup.json()["error"]["code"] == "NOT_FOUND"

        retry_response = transport.handle_request(
            httpx.Request(
                "POST",
                "http://127.0.0.1:9000/payments/refunds",
                headers={"Idempotency-Key": key},
            )
        )
        assert retry_response.status_code == 200
        assert control.crashed_submission_keys == (key,)
        assert control.not_found_lookup_keys == (key,)
        assert control.retry_post_keys == (key,)
        assert forwarded == [("POST", key)]
    finally:
        transport.close()


def test_api10_clock_points_come_from_the_loaded_policy_limit() -> None:
    started_at = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)

    before, after = reconciliation_boundary_times(started_at, 24)

    assert before == datetime(2026, 11, 24, 9, 59, tzinfo=UTC)
    assert after == datetime(2026, 11, 24, 10, 1, tzinfo=UTC)
    with pytest.raises(ValueError):
        reconciliation_boundary_times(datetime(2026, 11, 23, 10, 0), 24)


def test_local_payment_mock_is_loopback_only_and_always_stops() -> None:
    with local_payment_mock() as mock:
        assert mock.server.started
        assert mock.listener.getsockname()[0] == "127.0.0.1"
        with httpx.Client(trust_env=False, timeout=3) as client:
            response = client.get(f"http://127.0.0.1:{mock.port}/health")
        assert response.status_code == 200
        thread = mock.thread
        listener = mock.listener

    assert not thread.is_alive()
    assert listener.fileno() == -1


def test_local_payment_mock_stops_even_when_a_case_raises() -> None:
    thread: threading.Thread | None = None
    listener: socket.socket | None = None
    with pytest.raises(RuntimeError, match="synthetic case failure"):
        with local_payment_mock() as mock:
            thread = mock.thread
            listener = mock.listener
            raise RuntimeError("synthetic case failure")

    assert thread is not None and not thread.is_alive()
    assert listener is not None and listener.fileno() == -1


def test_unexpected_exception_is_a_fixed_assertion_code() -> None:
    assert AssertionCode.UNEXPECTED_EXCEPTION.value == "unexpected_exception"


def test_unexpected_case_result_keeps_the_safe_final_state_snapshot() -> None:
    case, _profile = next(
        pair for pair in load_case_profiles() if pair[0].case_id == "EV-IR-03"
    )
    observed = ObservedFinalState(
        ticket_status=TicketStatus.ESCALATED,
        run_status=RunStatus.ESCALATED,
        run_failure_code=None,
        reason_code=ReasonCode.AMOUNT_EXCEEDS_BALANCE,
        refund_state="none",
        refund_count=0,
        provider_count=0,
    )

    result = _unexpected_case_result(
        case,
        exception_class="EvalCaseSetupFailure",
        exception_phase=ExceptionPhase.REVIEWER_STEP,
        observed_final=observed,
    )

    assert result.observed_ticket_status is TicketStatus.ESCALATED
    assert result.observed_run_status is RunStatus.ESCALATED
    assert result.observed_run_failure_code is None
    assert result.observed_reason_code is ReasonCode.AMOUNT_EXCEEDS_BALANCE
    assert result.observed_refund_count == 0
    assert result.observed_provider_count == 0


def test_run_failure_diagnostic_keeps_only_safe_codes() -> None:
    assert (
        _safe_run_failure_code("WORKFLOW_EXECUTION_FAILED", RunStatus.FAILED)
        == "WORKFLOW_EXECUTION_FAILED"
    )
    assert (
        _safe_run_failure_code("EVIDENCE_MISSING", RunStatus.FAILED)
        is ReasonCode.EVIDENCE_MISSING
    )
    assert (
        _safe_run_failure_code("customer data or exception message", RunStatus.FAILED)
        == "WORKFLOW_EXECUTION_FAILED"
    )
    assert _safe_run_failure_code("private text", RunStatus.RUNNING) is None


def test_api08_diagnostics_mark_the_known_product_gap_without_changing_the_case() -> None:
    case, _profile = next(
        pair for pair in load_case_profiles() if pair[0].case_id == "EV-API-08"
    )
    observed = ObservedFinalState(
        ticket_status=TicketStatus.FAILED,
        run_status=RunStatus.AWAITING_RECONCILIATION,
        run_failure_code=None,
        reason_code=None,
        refund_state=RefundOperationStatus.FAILED,
        refund_count=1,
        provider_count=1,
    )

    result = _unexpected_case_result(
        case,
        exception_class="EvalCaseSetupFailure",
        exception_phase=ExceptionPhase.ASSERTION,
        observed_final=observed,
    )

    assert result.known_gap is True


def test_ir08_reports_current_run_refund_and_ticket_operation_total() -> None:
    current_run_id = uuid4()
    prior_run_id = uuid4()
    order_id, return_id = uuid4(), uuid4()
    prior = RefundOperation(
        id=uuid4(), order_id=order_id, return_id=return_id, proposal_id=uuid4(),
        amount_minor=100, currency="INR", idempotency_key="prior-key", status="failed",
    )
    current = RefundOperation(
        id=uuid4(), order_id=order_id, return_id=return_id, proposal_id=uuid4(),
        amount_minor=100, currency="INR", idempotency_key="current-key", status="succeeded",
    )

    snapshot = _refund_state_snapshot(
        "EV-IR-08", ((prior, prior_run_id), (current, current_run_id)), current_run_id
    )

    assert snapshot.ticket_operation_count == 2
    assert snapshot.state is RefundOperationStatus.SUCCEEDED
    assert snapshot.idempotency_key == "current-key"
    assert snapshot.states_by_return == (
        (RefundOperationStatus.FAILED, RefundOperationStatus.SUCCEEDED),
    )


def test_runner_refund_detail_capture_is_stable_and_redacted() -> None:
    return_ids = (UUID(int=1), UUID(int=2))
    order_id = uuid4()
    return_two = RefundOperation(
        id=uuid4(),
        order_id=order_id,
        return_id=return_ids[1],
        proposal_id=uuid4(),
        amount_minor=100,
        currency="INR",
        idempotency_key="synthetic-key-two",
        status="reserved",
    )
    return_one_failed = RefundOperation(
        id=uuid4(),
        order_id=order_id,
        return_id=return_ids[0],
        proposal_id=uuid4(),
        amount_minor=100,
        currency="INR",
        idempotency_key="synthetic-key-failed",
        status="failed",
    )
    return_one_succeeded = RefundOperation(
        id=uuid4(),
        order_id=order_id,
        return_id=return_ids[0],
        proposal_id=uuid4(),
        amount_minor=100,
        currency="INR",
        idempotency_key="synthetic-key-succeeded",
        status="succeeded",
    )
    operation_rows = (
        (return_two, uuid4()),
        (return_one_succeeded, uuid4()),
        (return_one_failed, uuid4()),
    )
    reference_one = f"RET-{return_ids[0].hex}"
    reference_two = f"RET-{return_ids[1].hex}"
    reference_three = f"RET-{UUID(int=3).hex}"
    return_references = (reference_one, reference_two, reference_three)
    first_operation_groups = _refund_state_snapshot(
        "EV-IR-08", operation_rows, None, return_references
    ).states_by_return
    second_operation_groups = _refund_state_snapshot(
        "EV-IR-08", tuple(reversed(operation_rows)), None, return_references
    ).states_by_return
    provider_records: dict[str, object] = {
        "synthetic-provider-key-c": SimpleNamespace(
            status="confirmed", payload=SimpleNamespace(return_reference=reference_three)
        ),
        "synthetic-provider-key-b": SimpleNamespace(
            status="private unknown value", payload=SimpleNamespace(return_reference=reference_one)
        ),
        "synthetic-provider-key-a": SimpleNamespace(
            status="rejected", payload=SimpleNamespace(return_reference=reference_one)
        ),
    }
    typed_records = cast(Mapping[str, PaymentMockRefund], provider_records)
    first_provider_groups = _provider_status_groups(typed_records, return_references)
    second_provider_groups = _provider_status_groups(
        cast(Mapping[str, PaymentMockRefund], dict(reversed(tuple(provider_records.items())))),
        return_references,
    )

    assert first_operation_groups == second_operation_groups
    assert first_operation_groups == (
        (RefundOperationStatus.FAILED, RefundOperationStatus.SUCCEEDED),
        (RefundOperationStatus.RESERVED,),
        (),
    )
    assert first_provider_groups == second_provider_groups
    assert first_provider_groups == (
        (ProviderRefundStatus.REJECTED, ProviderRefundStatus.UNKNOWN),
        (),
        (ProviderRefundStatus.CONFIRMED,),
    )
    assert _confirmed_provider_counts(first_provider_groups) == (0, 0, 1)
    assert "private unknown value" not in repr(first_provider_groups)
    assert return_ids[0].hex not in repr(first_operation_groups)
    assert reference_one not in repr(first_provider_groups)
    assert reference_three not in repr(first_provider_groups)


def test_upload_predicate_results_expose_only_fixed_boolean_fields() -> None:
    from evals.run_evals import UploadPredicateResults

    predicates = UploadPredicateResults(True, False, True, False, True)

    assert predicates.passed is False
    assert predicates.as_result_fields() == {
        "status_201": True,
        "metadata_saved": False,
        "display_name_kept": True,
        "storage_key_safe": False,
        "ticket_unchanged": True,
    }


def test_path_style_upload_name_is_sanitized_before_storage() -> None:
    from app.services.evidence_service import sanitize_original_filename

    raw_path = "..\\..\\x.png"
    display_name = sanitize_original_filename(raw_path)

    assert display_name == "x.png"
    assert display_name != raw_path


def test_aa08_race_requires_persisted_refund_and_payment_mock_operation() -> None:
    run_view = cast(
        RunStatusView,
        SimpleNamespace(status=RunStatus.COMPLETED, ticket_status=TicketStatus.RESOLVED),
    )
    outcomes = (
        StartRunResult(run=run_view, completed_within_request=True),
        StartRunResult(run=run_view, completed_within_request=True),
    )

    assert _approval_race_matches_persisted_state(
        outcomes,
        (),
        approval_consumed=True,
        run_status=RunStatus.COMPLETED,
        ticket_status=TicketStatus.RESOLVED,
        refund_operation_count=1,
        refund_status=RefundOperationStatus.SUCCEEDED,
        idempotency_key="synthetic-operation-key",
        payment_records={"synthetic-operation-key": object()},
    )
    assert not _approval_race_matches_persisted_state(
        outcomes,
        (),
        approval_consumed=True,
        run_status=RunStatus.COMPLETED,
        ticket_status=TicketStatus.RESOLVED,
        refund_operation_count=1,
        refund_status=RefundOperationStatus.SUCCEEDED,
        idempotency_key="synthetic-operation-key",
        payment_records={},
    )
    assert not _approval_race_matches_persisted_state(
        outcomes,
        (),
        approval_consumed=False,
        run_status=RunStatus.WAITING_FOR_APPROVAL,
        ticket_status=TicketStatus.AWAITING_REVIEW,
        refund_operation_count=0,
        refund_status=None,
        idempotency_key="",
        payment_records={},
    )


def test_er06_reissue_clock_is_the_clock_used_by_run_resume() -> None:
    original = FixedClock(datetime(2026, 11, 23, 10, 0, tzinfo=UTC))
    closed: list[bool] = []

    class FakeRunner:
        def __init__(self, clock: FixedClock) -> None:
            self.clock = clock
            self.executor = SimpleNamespace(clock=clock)

        def close(self) -> None:
            closed.append(True)

    first_runner = cast(WorkflowRunner, FakeRunner(original))
    rebuilt, reissue_clock = _rebuild_runner_for_expired_approval(
        first_runner,
        lambda clock: cast(WorkflowRunner, FakeRunner(clock)),
    )

    assert closed == [True]
    assert rebuilt is not first_runner
    assert rebuilt.clock is reissue_clock
    assert getattr(rebuilt.executor, "clock") is reissue_clock
    assert reissue_clock.now_utc() == datetime(2026, 11, 24, 11, 0, tzinfo=UTC)


def test_workflow_failure_capture_keeps_only_exception_class_and_node(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    from types import SimpleNamespace

    capture = WorkflowFailureCapture()

    def build_handlers() -> dict[str, object]:
        def fail(_state: object) -> dict[str, object]:
            raise RuntimeError("synthetic private exception detail")

        return {"gather_facts": fail}

    module = SimpleNamespace(_build_handlers=build_handlers)
    monkeypatch.setitem(sys.modules, "app.workflows.production", module)
    restore = _install_workflow_node_capture(capture)
    try:
        handlers = cast(dict[str, object], module._build_handlers())
        handler = cast(Callable[[WorkflowState], dict[str, object]], handlers["gather_facts"])
        with pytest.raises(RuntimeError):
            handler(cast(WorkflowState, {}))
    finally:
        restore()

    assert capture.exception_class == "RuntimeError"
    assert capture.phase is WorkflowNode.GATHER_FACTS
    assert capture.node is WorkflowNode.GATHER_FACTS
    assert not hasattr(capture, "exception_message")


def test_workflow_failure_capture_ignores_graph_interrupt_control_flow() -> None:
    from langgraph.errors import GraphInterrupt

    capture = WorkflowFailureCapture()
    capture.record(GraphInterrupt(), WorkflowNode.WAIT_FOR_APPROVAL)

    assert capture.exception_class is None
    assert capture.node is None
    assert capture.phase is ExceptionPhase.WORKFLOW


def test_workflow_failure_capture_keeps_only_relative_app_origin() -> None:
    from app.workflows.nodes.wait_for_approval import wait_for_approval

    capture = WorkflowFailureCapture()
    try:
        wait_for_approval({})
    except Exception as error:
        capture.record(error, WorkflowNode.WAIT_FOR_APPROVAL)
    else:
        pytest.fail("approval wait without an id should fail")

    assert capture.exception_class == "InvalidApprovalResume"
    assert capture.origin == "app/workflows/nodes/wait_for_approval.py:20"


def test_workflow_failure_capture_keeps_unbound_variable_name_only() -> None:
    capture = WorkflowFailureCapture()

    def fail_with_unbound_local() -> None:
        raise UnboundLocalError("synthetic private detail", name="payment_result")

    try:
        fail_with_unbound_local()
    except UnboundLocalError as error:
        capture.record(error)
    else:
        pytest.fail("expected synthetic UnboundLocalError")

    assert capture.exception_class == "UnboundLocalError"
    assert capture.variable_name == "payment_result"
    assert capture.origin is None


@pytest.mark.parametrize("case_id", ("EV-IR-06", "EV-OS-10"))
def test_ir06_and_os10_report_ticket_level_existing_refund_state(case_id: str) -> None:
    prior_run_id, current_run_id = uuid4(), uuid4()
    existing = RefundOperation(
        id=uuid4(), order_id=uuid4(), return_id=uuid4(), proposal_id=uuid4(),
        amount_minor=100, currency="INR", idempotency_key="existing-key", status="succeeded",
    )

    snapshot = _refund_state_snapshot(case_id, ((existing, prior_run_id),), current_run_id)

    assert snapshot.ticket_operation_count == 1
    assert snapshot.state is RefundOperationStatus.SUCCEEDED
    assert snapshot.idempotency_key == "existing-key"


def test_other_case_ignores_a_prior_run_refund_state() -> None:
    prior = RefundOperation(
        id=uuid4(), order_id=uuid4(), return_id=uuid4(), proposal_id=uuid4(),
        amount_minor=100, currency="INR", idempotency_key="prior-key", status="succeeded",
    )

    snapshot = _refund_state_snapshot("EV-ER-01", ((prior, uuid4()),), uuid4())

    assert snapshot.ticket_operation_count == 1
    assert snapshot.state == "none"
    assert snapshot.idempotency_key == ""


def test_escalation_reviewer_action_uses_ticket_note_service_without_approval_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import nullcontext

    import evals.run_evals as run_evals
    from app.domain.enums import NoteKind

    observed: list[tuple[object, ...]] = []
    fake_session = object()

    class Sessions:
        def __call__(self) -> object:
            return nullcontext(fake_session)

    def record_note(*args: object) -> None:
        observed.append(args)

    monkeypatch.setattr(run_evals.reviewer_service, "add_reviewer_note", record_note)

    _record_escalation_reviewer_action(
        cast(sessionmaker[Session], Sessions()),
        "TKT-SYNTHETIC",
        UUID(int=7),
    )

    assert len(observed) == 1
    assert observed[0][0] is fake_session
    assert observed[0][1] == "TKT-SYNTHETIC"
    assert observed[0][2] == UUID(int=7)
    assert observed[0][3] is NoteKind.HANDLED_MANUALLY
    assert observed[0][4] == "Synthetic evaluation reviewer marked the escalation handled."


def test_crash_recovery_orchestration_resumes_through_runner_and_reuses_provider_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    import evals.run_evals as run_evals

    run_id = UUID(int=10)
    operation_id = UUID(int=11)
    proposal_id = UUID(int=12)
    approval_id = UUID(int=13)
    expected_approval_id = approval_id
    idempotency_key = "proposal:synthetic"
    states = [
        (
            SimpleNamespace(
                id=run_id, ticket_id=UUID(int=14), status=RunStatus.RUNNING
            ),
            SimpleNamespace(
                id=operation_id,
                proposal_id=proposal_id,
                idempotency_key=idempotency_key,
                status=RefundOperationStatus.RESERVED,
            ),
            SimpleNamespace(status=TicketStatus.PROCESSING),
        ),
        (
            SimpleNamespace(
                id=run_id, ticket_id=UUID(int=14), status=RunStatus.COMPLETED
            ),
            SimpleNamespace(
                id=operation_id,
                proposal_id=proposal_id,
                idempotency_key=idempotency_key,
                status=RefundOperationStatus.SUCCEEDED,
            ),
            SimpleNamespace(status=TicketStatus.RESOLVED),
        ),
    ]

    class FakeSession:
        def __init__(self, _engine: object) -> None:
            self.read_index = 0

        def __enter__(self) -> FakeSession:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def scalar(self, _statement: object) -> object:
            pair = states[0]
            self.read_index += 1
            return pair[0] if self.read_index == 1 else pair[1]

        def get(self, model: object, _identity: object) -> object:
            pair = (
                states[0]
                if model is Ticket and self.read_index == 2
                else states[-1]
            )
            if model is WorkflowRun:
                return pair[0]
            if model is Ticket:
                return pair[2]
            return pair[1]

    monkeypatch.setattr(run_evals, "Session", FakeSession)

    class InitialRunner:
        def __init__(self) -> None:
            self.resume_called = False
            self.closed = False
            self.events: list[str] = []

        def close(self) -> None:
            self.closed = True
            self.events.append("crashed_runner_closed")

        def resume_after_approval(self, _session: object, *, approval_id: UUID) -> None:
            self.resume_called = approval_id == expected_approval_id
            run_evals.refund_repository.for_id(
                cast(Session, _session), operation_id, for_update=True
            )

    class RecoveryRunner:
        def __init__(self, payment_state: object, events: list[str]) -> None:
            self.recovered = False
            self.payment_state = payment_state
            self.events = events

        def recover_unfinished(self) -> int:
            assert self.events == ["crashed_runner_closed"]
            self.recovered = True
            self.events.append("startup_recovery_called")
            cast(MockState, self.payment_state).payment_by_key[idempotency_key] = object()
            return 1

        def _get_future(self, requested_run_id: UUID) -> object:
            assert requested_run_id == run_id
            return SimpleNamespace(result=lambda timeout: None)

    class MockState:
        payment_by_key: dict[str, object] = {}

    initial = InitialRunner()
    mock_state = MockState()
    recovery = RecoveryRunner(mock_state, initial.events)

    result = run_evals._crash_after_reservation_then_recover(
        engine=cast(Engine, object()),
        approval_id=approval_id,
        runner=cast(WorkflowRunner, initial),
        recovery_runner=cast(WorkflowRunner, recovery),
        clock=FixedClock(datetime(2026, 11, 24, tzinfo=UTC)),
        mock_state=cast(run_evals.PaymentMockState, mock_state),
    )

    assert result is True
    assert issubclass(run_evals.InjectedEvalCrash, BaseException)
    assert not issubclass(run_evals.InjectedEvalCrash, Exception)
    assert initial.resume_called
    assert initial.closed
    assert recovery.recovered
    assert initial.events == ["crashed_runner_closed", "startup_recovery_called"]
    assert len(mock_state.payment_by_key) == 1


def test_mi06_diagnostic_uses_the_eligibility_session_without_opening_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticket_id = UUID(int=20)
    now = datetime(2026, 11, 23, 10, 0, tzinfo=UTC)
    facts = EligibilityFacts(
        category=ComplaintCategory.DAMAGED_ITEM,
        purchase_at=now,
        delivered_at=now,
        ticket_created_at=now,
        return_status=ReturnStatus.RECEIVED,
        requested_at=now,
        received_at=now,
        inspection_status=InspectionStatus.PASSED,
        has_description=True,
        photo_count=1,
        item_amounts_paise=(100,),
        order_paid_amount_paise=100,
        succeeded_refunds_paise=0,
        reserved_other_operations_paise=0,
        active_refund_for_return=False,
        ownership_verified=True,
        order_verified=True,
        facts_verified=True,
    )
    loaded = LoadedEligibilityInput(facts=facts, policies=())

    class ExistingEligibilitySession:
        def connection(self) -> object:
            return object()

        def get(self, model: object, identity: object) -> object:
            assert model is Ticket
            assert identity == ticket_id
            return SimpleNamespace(status=TicketStatus.INVESTIGATING.value)

        def scalar(self, _statement: object) -> object:
            return SimpleNamespace(status=RunStatus.RUNNING.value)

    def forbidden_new_session(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the diagnostic must reuse the loader's session")

    import evals.run_evals as run_evals

    monkeypatch.setattr(run_evals, "Session", forbidden_new_session)
    guarded_settings_seen: list[Settings] = []

    def check_guard(_connection: object, settings: Settings) -> None:
        guarded_settings_seen.append(settings)

    monkeypatch.setattr(run_evals, "assert_guarded_database", check_guard)
    guard_settings = synthetic_settings(
        "postgresql+psycopg://synthetic:fake@127.0.0.1:5432/csra_test",
        payment_port=8100,
    )
    diagnostic = MI06EligibilityDiagnostic(guard_settings, ticket_id)

    def load_facts(
        session: Session,
        ticket_display_id: str,
        signed_in_customer_id: UUID,
        *,
        excluded_refund_operation_id: UUID | None = None,
    ) -> LoadedEligibilityInput | EligibilityResult:
        assert ticket_display_id == "TKT-110"
        assert signed_in_customer_id == UUID(int=21)
        assert session is not None
        assert excluded_refund_operation_id is None
        return loaded

    diagnostic._original_load = load_facts
    result = diagnostic._load(
        cast(Session, ExistingEligibilitySession()), "TKT-110", UUID(int=21)
    )

    assert result is loaded
    assert guarded_settings_seen == [guard_settings]
    assert guard_settings.database_url != guard_settings.test_database_url
    assert diagnostic._pending == [
        run_evals._EligibilityCheckSnapshot(
            description_present=True,
            photo_count=1,
            ticket_status=TicketStatus.INVESTIGATING,
            run_status=RunStatus.RUNNING,
        )
    ]


def test_both_eligible_pilot_cases_require_the_real_reviewer_service() -> None:
    assert PILOT_REVIEW_CASE_IDS == frozenset({"EV-ER-01", "EV-API-05"})


def test_workflow_runtime_settings_use_only_the_guarded_test_database() -> None:
    settings = synthetic_settings(
        "postgresql+psycopg://synthetic:fake@127.0.0.1:5432/csra_test",
        payment_port=8100,
    )

    runner_settings = guarded_runtime_settings(settings)

    assert runner_settings.database_url == settings.test_database_url
    assert runner_settings.database_url != settings.database_url
