"""Run the guarded, synthetic Phase 1 acceptance walkthrough."""

from __future__ import annotations

import base64
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.api.deps import get_app_settings, get_clock, get_db_session
from app.clients.errors import (
    PaymentIdempotencyConflictError,
    PaymentOutcomeUnknownError,
)
from app.config import Settings
from app.db.models.models import Customer, Ticket, TicketEvidence, User
from app.domain.clock import Clock
from app.domain.enums import (
    EligibilityOutcome,
    RefundOperationStatus,
    TicketStatus,
)
from app.main import create_app
from app.services.eligibility import (
    EligibilityResult,
    NotApplicableError,
    evaluate_eligibility,
)
from app.services.eligibility_loader import load_eligibility_input
from app.services.health_service import DependencyHealth
from app.services.ticket_service import (
    InvalidTicketStatusTransitionError,
    StaleTicketStatusError,
    TicketStatusGuardError,
    change_ticket_status,
    ticket_status_text,
)
from scripts.database_guards import (
    TestDatabaseGuardError,
    safe_test_database_url,
    validate_test_database_url,
)
from scripts.ingest_policies import ingest_policies
from scripts.seed_data import seed_data

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_ROOT / "alembic.ini"
REFERENCE_TIME = datetime(2026, 10, 25, 18, 20, tzinfo=UTC)
FIXED_NOW = REFERENCE_TIME
SYNTHETIC_JWT_SECRET = "phase-one-walkthrough-synthetic-secret-" + "x" * 40
WALKTHROUGH_TIMEOUT_SECONDS = 300
MOCK_STARTUP_TIMEOUT_SECONDS = 15
TEMPORARY_CLEANUP_ATTEMPTS = 6
OUTPUT: list[str] = []


class FixedClock(Clock):
    def now_utc(self) -> datetime:
        return FIXED_NOW


def _retry_temporary_cleanup(
    cleanup: Callable[[], None], sleep: Callable[[float], None] = time.sleep
) -> None:
    """Retry only Windows sharing violations while the scanner releases a temp file."""
    for attempt in range(TEMPORARY_CLEANUP_ATTEMPTS):
        try:
            cleanup()
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) != 32 or attempt + 1 == TEMPORARY_CLEANUP_ATTEMPTS:
                raise
            sleep(0.1 * (attempt + 1))


class _RetryingTemporaryDirectory(tempfile.TemporaryDirectory[str]):
    def cleanup(self) -> None:
        _retry_temporary_cleanup(super().cleanup)


def _say(line: str) -> None:
    OUTPUT.append(line)
    print(line, flush=True)


def _guarded_settings() -> tuple[Settings, str, str]:
    settings = Settings()  # type: ignore[call-arg]
    test_url = safe_test_database_url(settings)
    development_url = settings.database_url.get_secret_value()
    database_name = validate_test_database_url(test_url, development_url)
    return settings, test_url, database_name


def _reset_seed_and_ingest(
    engine: Engine, test_url: str, development_url: str, expected_name: str
) -> None:
    checked_name = validate_test_database_url(test_url, development_url)
    if checked_name != expected_name:
        raise TestDatabaseGuardError("TEST_DATABASE_URL database changed before reset")
    # I recheck the connected database on the same connection immediately before dropping app.
    with engine.begin() as connection:
        actual_name = connection.execute(text("SELECT current_database()")).scalar_one()
        if actual_name != expected_name:
            raise TestDatabaseGuardError("Connected database does not match guarded test database")
        # The only destructive target is the app schema in the rechecked test database.
        connection.execute(text("DROP SCHEMA IF EXISTS app CASCADE"))
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    config.attributes["database_url"] = test_url
    command.upgrade(config, "head")
    with engine.begin() as connection:
        actual_name = connection.execute(text("SELECT current_database()")).scalar_one()
        if actual_name != expected_name:
            raise TestDatabaseGuardError("Connected database changed during migration")
        seed_data(connection, REFERENCE_TIME)
        ingest_policies(connection)


def _local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _start_mock(log_path: Path) -> tuple[subprocess.Popen[bytes], int, httpx.Client]:
    port = _local_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            raise RuntimeError("chosen mock port is not free") from error
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(PROJECT_ROOT)
    log_handle = log_path.open("wb")
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "mock_services.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "info",
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    log_handle.close()
    client = httpx.Client(timeout=0.5, trust_env=False)
    deadline = time.monotonic() + MOCK_STARTUP_TIMEOUT_SECONDS
    try:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("mock service exited before readiness")
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
            startup_seen = f"Uvicorn running on http://127.0.0.1:{port}" in log_text
            try:
                healthy = client.get(f"http://127.0.0.1:{port}/health").status_code == 200
            except httpx.HTTPError:
                healthy = False
            if startup_seen and healthy:
                return process, port, client
            time.sleep(0.1)
        raise RuntimeError("mock service readiness deadline expired")
    except BaseException:
        client.close()
        _stop_mock(process)
        raise


def _stop_mock(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _status_counts(session: Session) -> tuple[int, int, int, int]:
    names = ("action_proposals", "approvals", "refund_operations", "workflow_runs")
    values = tuple(
        int(session.execute(text(f"SELECT count(*) FROM app.{name}")).scalar_one())
        for name in names
    )
    return values  # type: ignore[return-value]


def _ticket(session: Session, display_id: str) -> Ticket:
    ticket = session.scalar(select(Ticket).where(Ticket.display_id == display_id))
    if ticket is None:
        raise AssertionError("expected seeded ticket is missing")
    return ticket


def _evaluate_ticket(
    session: Session, display_id: str, signed_in_customer_id: UUID
) -> EligibilityResult:
    loaded = load_eligibility_input(session, display_id, signed_in_customer_id)
    if isinstance(loaded, EligibilityResult):
        return loaded
    return evaluate_eligibility(loaded.facts, loaded.policies, now=FIXED_NOW)


def _require_reason(result: EligibilityResult, reason_code: str) -> None:
    if result.reason is None or result.reason.value != reason_code:
        raise AssertionError("walkthrough result did not match the expected reason")


def _required_test_url(settings: Settings) -> str:
    if settings.test_database_url is None:
        raise TestDatabaseGuardError("TEST_DATABASE_URL must be configured")
    return settings.test_database_url.get_secret_value()


def _run_checks(
    engine: Engine,
    settings: Settings,
    database_name: str,
    port: int,
    evidence_directory: Path,
) -> None:
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        actual_name = session.execute(text("SELECT current_database()")).scalar_one()
        assert actual_name == database_name
    app_settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(_required_test_url(settings)),
        test_database_url=SecretStr(_required_test_url(settings)),
        jwt_secret=SecretStr(SYNTHETIC_JWT_SECRET),
        jwt_expiry_minutes=60,
        auth_cookie_secure=False,
        evidence_dir=evidence_directory,
        payment_service_url=f"http://127.0.0.1:{port}/payments",
        shipping_service_url=f"http://127.0.0.1:{port}/shipping",
        ticketing_service_url=f"http://127.0.0.1:{port}/ticketing",
        provider_timeout_seconds=2,
        max_retries=0,
    )
    app_settings.evidence_dir.mkdir(parents=True, exist_ok=True)
    async def walkthrough_health() -> DependencyHealth:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            database = "ok"
        except Exception:
            database = "fail"
        from app.clients.payment_client import PaymentClient

        try:
            with PaymentClient(app_settings.payment_service_url, 1, 0) as payment:
                provider = "ok" if payment.ping() else "fail"
        except Exception:
            provider = "fail"
        return DependencyHealth(database=database, mock_service=provider)  # type: ignore[arg-type]

    application = create_app(health_checker=walkthrough_health)
    def session_dependency() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    application.dependency_overrides[get_db_session] = session_dependency
    application.dependency_overrides[get_app_settings] = lambda: app_settings
    application.dependency_overrides[get_clock] = lambda: FixedClock()
    app_session = session_dependency()
    try:
        connected_session = next(app_session)
        connected_name = connected_session.execute(
            text("SELECT current_database()")
        ).scalar_one()
        assert connected_name == database_name
    finally:
        app_session.close()
    with TestClient(application) as client:
        login = client.post(
            "/auth/login",
            json={"email": "ananya.customer@example.test", "password": "FakeCustomerOne!2026"},
        )
        assert login.status_code == 200
        assert client.get("/auth/me").status_code == 200
        assert client.get("/health").json()["status"] == "healthy"
        order_list = client.get("/orders", params={"limit": 100})
        ticket_list = client.get("/tickets", params={"limit": 100})
        assert order_list.status_code == ticket_list.status_code == 200
        assert order_list.json()["total"] == 15
        assert ticket_list.json()["total"] == 15
        assert all(item["display_id"] != "ORD117" for item in order_list.json()["items"])
        assert all(item["order_id"] != "ORD117" for item in ticket_list.json()["items"])
        _say("CUSTOMER A LISTS: 15 owned orders and 15 owned tickets; no ORD117 rows")
        with factory() as session:
            signed_in_customer_id = session.scalar(
                select(Customer.id)
                .join(User, User.id == Customer.user_id)
                .where(User.email == "ananya.customer@example.test")
            )
            assert signed_in_customer_id is not None

        with factory.begin() as session:
            before = _status_counts(session)
            try:
                load_eligibility_input(session, "TKT-114", signed_in_customer_id)
            except NotApplicableError:
                pass
            else:
                raise AssertionError("order-status eligibility should be not applicable")
            assert _status_counts(session) == before
        _say("ORDER STATUS ROW COUNTS: unchanged")

        created_tickets: dict[str, str] = {}
        for order_id, category, message in (
            ("ORD102", "refund_request", "Please review this return request."),
            ("ORD103", "refund_request", "This return arrived after the window."),
            ("ORD104", "refund_request", "The returned item is awaiting inspection."),
        ):
            created = client.post(
                "/tickets",
                json={"category": category, "order_id": order_id, "message": message},
            )
            assert created.status_code == 201
            created_tickets[order_id] = created.json()["display_id"]
        with factory() as session:
            expected_results = {
                "ORD102": (EligibilityOutcome.ELIGIBLE, None),
                "ORD103": (EligibilityOutcome.INELIGIBLE, "RETURN_WINDOW_EXPIRED"),
                "ORD104": (EligibilityOutcome.NOT_YET_ELIGIBLE, "INSPECTION_PENDING"),
            }
            for order_id, ticket_id in created_tickets.items():
                result = _evaluate_ticket(session, ticket_id, signed_in_customer_id)
                expected_outcome, expected_reason = expected_results[order_id]
                assert result.outcome is expected_outcome
                actual_reason = result.reason.value if result.reason is not None else None
                assert actual_reason == expected_reason
                _say(
                    f"ELIGIBILITY {order_id}: {result.outcome.value} "
                    f"{actual_reason or ''}".rstrip()
                )

        eligible_id = created_tickets["ORD102"]
        ineligible_id = created_tickets["ORD103"]
        pending_id = created_tickets["ORD104"]
        with factory.begin() as session:
            eligible_ticket = _ticket(session, eligible_id)
            try:
                change_ticket_status(
                    session,
                    eligible_ticket.id,
                    TicketStatus.RECEIVED,
                    TicketStatus.RESOLVED,
                    FIXED_NOW,
                )
            except InvalidTicketStatusTransitionError:
                pass
            else:
                raise AssertionError("illegal status transition was accepted")
            change_ticket_status(
                session,
                eligible_ticket.id,
                TicketStatus.RECEIVED,
                TicketStatus.INVESTIGATING,
                FIXED_NOW,
            )
            try:
                change_ticket_status(
                    session,
                    eligible_ticket.id,
                    TicketStatus.RECEIVED,
                    TicketStatus.INVESTIGATING,
                    FIXED_NOW,
                )
            except StaleTicketStatusError:
                pass
            else:
                raise AssertionError("stale status was accepted")
            change_ticket_status(
                session,
                eligible_ticket.id,
                TicketStatus.INVESTIGATING,
                TicketStatus.AWAITING_REVIEW,
                FIXED_NOW,
            )
            assert ticket_status_text(TicketStatus.AWAITING_REVIEW) == (
                "Your refund request is awaiting approval."
            )
            # Stand-in: Phase 2 has not saved a proposal for this awaiting_review ticket.
            assert session.execute(
                text(
                    "SELECT count(*) FROM app.action_proposals WHERE run_id IN "
                    "(SELECT id FROM app.workflow_runs WHERE ticket_id = :ticket_id)"
                ),
                {"ticket_id": eligible_ticket.id},
            ).scalar_one() == 0
            _say("STAND-IN: awaiting_review ticket without a saved proposal")

            for ticket_id, final_status, customer_detail in (
                (ineligible_id, TicketStatus.NOT_ELIGIBLE, "The return window has passed."),
                (pending_id, TicketStatus.WAITING, "The returned item needs inspection."),
            ):
                ticket = _ticket(session, ticket_id)
                change_ticket_status(
                    session, ticket.id, TicketStatus.RECEIVED,
                    TicketStatus.INVESTIGATING, FIXED_NOW,
                )
                change_ticket_status(
                    session, ticket.id, TicketStatus.INVESTIGATING,
                    final_status, FIXED_NOW,
                )
                customer_text = ticket_status_text(
                    final_status, detail=customer_detail
                )
                _say(f"STATUS TEXT {final_status.value}: {customer_text}")

            # I reuse the P1-15 helper so the resolved guard reads a real-shaped stand-in operation.
            from tests.integration.test_ticket_status_service import _add_operation

            _add_operation(
                session, eligible_ticket, RefundOperationStatus.RESERVED, FIXED_NOW
            )
            _say("STAND-IN: reserved operation made by the P1-15 test helper")
            change_ticket_status(
                session,
                eligible_ticket.id,
                TicketStatus.AWAITING_REVIEW,
                TicketStatus.PROCESSING,
                FIXED_NOW,
            )
            try:
                change_ticket_status(
                    session,
                    eligible_ticket.id,
                    TicketStatus.PROCESSING,
                    TicketStatus.RESOLVED,
                    FIXED_NOW,
                )
            except TicketStatusGuardError:
                pass
            else:
                raise AssertionError("resolved status without succeeded refund was accepted")
        public_status = client.post(
            f"/tickets/{eligible_id}/status", json={"status": "resolved"}
        )
        assert public_status.status_code == 404

        with factory() as session:
            _require_reason(
                _evaluate_ticket(session, "TKT-110", signed_in_customer_id),
                "EVIDENCE_MISSING",
            )
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMAASsJTYQAAAAASUVORK5CYII="
        )
        upload = client.post(
            "/tickets/TKT-110/evidence",
            files={"file": ("synthetic.png", png, "image/png")},
            data={"kind": "photo"},
        )
        if upload.status_code != 201:
            raise AssertionError(
                f"synthetic photo upload returned HTTP {upload.status_code}: "
                f"{upload.json().get('error', {}).get('message', 'unknown error')}"
            )
        assert upload.json()["kind"] == "photo"
        with factory() as session:
            _require_reason(
                _evaluate_ticket(session, "TKT-110", signed_in_customer_id),
                "EVIDENCE_MISSING",
            )
        bad_photo = client.post(
            "/tickets/TKT-110/evidence",
            files={"file": ("renamed.png", b"plain text, not an image", "image/png")},
            data={"kind": "photo"},
        )
        assert bad_photo.status_code == 400
        with factory() as session:
            photo_rows = session.query(TicketEvidence).filter_by(
                ticket_id=_ticket(session, "TKT-110").id, kind="photo"
            ).count()
            assert photo_rows == 1
        with factory.begin() as session:
            ticket = _ticket(session, "TKT-110")
            # Stand-in: Phase 2 supplies the customer damage description through its evidence flow.
            description = TicketEvidence(
                ticket_id=ticket.id,
                kind="description",
                storage_key=f"walkthrough-description-{ticket.id}",
                original_name="description.txt",
                content_type="text/plain",
                size_bytes=27,
                sha256="0" * 64,
                created_at=FIXED_NOW,
            )
            session.add(description)
            _say("STAND-IN: damage description row for the later evidence workflow")
        with factory() as session:
            ticket = _ticket(session, "TKT-110")
            loaded = load_eligibility_input(session, ticket.display_id, ticket.customer_id)
            result = evaluate_eligibility(loaded.facts, loaded.policies, now=FIXED_NOW)  # type: ignore[union-attr]
            assert result.outcome is EligibilityOutcome.ELIGIBLE

        posted = client.post(
            "/tickets/TKT-110/messages", json={"body": "Walkthrough customer message"}
        )
        assert posted.status_code == 201
        messages = client.get("/tickets/TKT-110/messages")
        assert messages.status_code == 200
        assert any(item["sender_role"] == "system" for item in messages.json()["items"])

        second_login = client.post(
            "/auth/logout",
        )
        assert second_login.status_code == 204
        other = TestClient(application)
        try:
            second = other.post(
                "/auth/login",
                json={"email": "bharat.customer@example.test", "password": "FakeCustomerTwo!2026"},
            )
            assert second.status_code == 200
            evidence_id = upload.json()["id"]
            foreign_responses = (
                (other.get("/orders/ORD110"), other.get("/orders/ORD999")),
                (other.get("/tickets/TKT-110"), other.get("/tickets/TKT-999")),
                (
                    other.get("/tickets/TKT-110/messages"),
                    other.get("/tickets/TKT-999/messages"),
                ),
                (
                    other.get(f"/tickets/TKT-110/evidence/{evidence_id}"),
                    other.get(f"/tickets/TKT-999/evidence/{uuid4()}"),
                ),
            )
            for foreign, missing in foreign_responses:
                assert foreign.status_code == missing.status_code == 404
                assert foreign.content == missing.content
                assert dict(foreign.headers) == dict(missing.headers)
        finally:
            other.close()

        from app.clients.payment_client import PaymentClient
        from app.clients.shipping_client import ShippingClient
        from app.clients.ticketing_client import TicketingClient
        with PaymentClient(app_settings.payment_service_url, 2, 0) as payment:
            first = payment.create_refund(
                "walkthrough-demo-c", "ORD102", "RET102", 249900, "INR"
            )
            replay = payment.create_refund(
                "walkthrough-demo-c", "ORD102", "RET102", 249900, "INR"
            )
            assert replay.provider_reference == first.provider_reference
            try:
                payment.create_refund(
                    "walkthrough-demo-c", "ORD102", "RET102", 249899, "INR"
                )
            except PaymentIdempotencyConflictError:
                pass
            else:
                raise AssertionError("changed payload reused a refund key")

            admin_base = f"http://127.0.0.1:{port}/admin"
            with httpx.Client(timeout=1, trust_env=False) as admin:
                behavior = admin.put(
                    f"{admin_base}/payments/next-behavior",
                    json={"behavior": "timeout_after_accept", "delay_seconds": 0.4},
                )
                assert behavior.status_code == 200
            timeout_error: PaymentOutcomeUnknownError | None = None
            try:
                with PaymentClient(app_settings.payment_service_url, 0.1, 0) as short_payment:
                    short_payment.create_refund(
                        "walkthrough-demo-timeout", "ORD102", "RET102", 249900, "INR"
                    )
            except PaymentOutcomeUnknownError as error:
                timeout_error = error
            assert timeout_error is not None
            uncertain = payment.get_refund_by_key("walkthrough-demo-timeout")
            assert uncertain.status == "accepted"
            timeout_replay = payment.create_refund(
                "walkthrough-demo-timeout", "ORD102", "RET102", 249900, "INR"
            )
            assert timeout_replay.provider_reference == uncertain.provider_reference
            assert timeout_replay.status == "accepted"
            assert payment.get_refund_by_key("walkthrough-demo-timeout").provider_reference == (
                uncertain.provider_reference
            )
            _say(
                "DEMO C: replay kept one provider reference; the per-key lookup returned its "
                "single recorded operation as accepted"
            )
        with ShippingClient(app_settings.shipping_service_url, 2, 0) as shipping:
            assert shipping.get_tracking("ORD114").order_reference == "ORD114"
        with httpx.Client(timeout=1, trust_env=False) as admin:
            behavior = admin.put(
                f"http://127.0.0.1:{port}/admin/ticketing/next-behavior",
                json={"behavior": "fail"},
            )
            assert behavior.status_code == 200
        with TicketingClient(
            app_settings.ticketing_service_url, 2, 1, sleep=lambda _delay: None
        ) as ticketing:
            ticketing_result = ticketing.update_ticket_status("TKT-900", TicketStatus.RESOLVED)
            assert ticketing_result.status is TicketStatus.RESOLVED


def main() -> int:
    """Run eight synthetic acceptance steps, returning 0 only when all pass."""
    started = time.monotonic()
    OUTPUT.clear()
    engine: Engine | None = None
    mock_process: subprocess.Popen[bytes] | None = None
    mock_client: httpx.Client | None = None
    try:
        settings, test_url, database_name = _guarded_settings()
        development_url = settings.database_url.get_secret_value()
        # The guard runs before engine creation, directory creation, reset, or process startup.
        validate_test_database_url(test_url, development_url)
        engine = create_engine(test_url, pool_pre_ping=True)
        temporary_base = BACKEND_ROOT / ".pytest-tmp"
        temporary_base.mkdir(parents=True, exist_ok=True)
        with _RetryingTemporaryDirectory(
            prefix="csra-phase1-", dir=temporary_base
        ) as temporary:
            temporary_path = Path(temporary)
            _reset_seed_and_ingest(engine, test_url, development_url, database_name)
            _say("STEP 1 PASS: guarded test schema reset, migration, seed, and policy ingest")
            log_path = temporary_path / "mock-uvicorn.log"
            mock_process, port, mock_client = _start_mock(log_path)
            assert mock_client.get(f"http://127.0.0.1:{port}/health").status_code == 200
            _say("STEP 2 PASS: mock started on a free loopback port and /health is ready")
            try:
                _run_checks(
                    engine,
                    settings,
                    database_name,
                    port,
                    temporary_path / "evidence",
                )
                _say(
                    "STEP 3 PASS: owned customer lists and API ticket creation"
                )
                _say(
                    "STEP 4 PASS: eligibility, legal status changes, and expected refusals"
                )
                _say("STEP 5 PASS: evidence upload, rejected fake image, and description stand-in")
                _say("STEP 6 PASS: customer message and photo system message are visible")
                _say("STEP 7 PASS: foreign and missing ownership responses match")
                _say("STEP 8 PASS: payment, shipping, and ticketing client checks")
                if time.monotonic() - started > WALKTHROUGH_TIMEOUT_SECONDS:
                    raise TimeoutError("walkthrough exceeded its overall time limit")
                _say("SUMMARY TABLE:")
                for number, label in enumerate(
                    (
                        "guarded reset and seed",
                        "mock and backend health",
                        "customer lists and ticket creation",
                        "eligibility and status transitions",
                        "damaged-item evidence",
                        "messages",
                        "ownership denial",
                        "provider clients",
                    ),
                    start=1,
                ):
                    _say(f"{number} | PASS | {label}")
                _say("SUMMARY: 8/8 steps passed")
                _say("PHASE 1 WALKTHROUGH: PASS")
            finally:
                if mock_client is not None:
                    mock_client.close()
                    mock_client = None
                if mock_process is not None:
                    _stop_mock(mock_process)
                    mock_process = None
        return 0
    except Exception as error:
        if isinstance(error, TestDatabaseGuardError):
            _say(f"TEST DATABASE GUARD: {error}")
        _say(f"PHASE 1 WALKTHROUGH: FAIL ({type(error).__name__})")
        return 1
    finally:
        if mock_client is not None:
            mock_client.close()
        if mock_process is not None:
            _stop_mock(mock_process)
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
