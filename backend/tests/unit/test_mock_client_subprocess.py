"""Exercise backend clients against the mock app in a separate process."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app.clients.errors import PaymentOutcomeUnknownError
from app.clients.payment_client import PaymentClient
from app.clients.shipping_client import ShippingClient
from app.clients.ticketing_client import TicketingClient
from app.domain.enums import TicketStatus

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_STARTUP_PORT_PATTERN = re.compile(r"Uvicorn running on http://127\.0\.0\.1:(\d+)")
_STARTUP_DEADLINE_SECONDS = 30.0


def _read_startup_port(log_path: Path) -> int | None:
    try:
        output = log_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    match = _STARTUP_PORT_PATTERN.search(output)
    return int(match.group(1)) if match else None


def _wait_until_ready(process: subprocess.Popen[bytes], log_path: Path) -> int:
    deadline = time.monotonic() + _STARTUP_DEADLINE_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("The mock server exited before becoming ready.")
        port = _read_startup_port(log_path)
        if port is not None:
            try:
                response = httpx.get(
                    f"http://127.0.0.1:{port}/health", timeout=0.2, trust_env=False
                )
            except httpx.HTTPError:
                time.sleep(0.05)
                continue
            if response.status_code == 200:
                return port
        time.sleep(0.05)
    raise AssertionError("The mock server did not become ready before the deadline.")


def _stop_server(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
    except OSError:
        pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        process.wait(timeout=2)


def _set_payment_behavior(
    client: httpx.Client, behavior: str, *, delay_seconds: float | None = None
) -> None:
    body: dict[str, str | float] = {"behavior": behavior}
    if delay_seconds is not None:
        body["delay_seconds"] = delay_seconds
    response = client.put("/admin/payments/next-behavior", json=body)
    assert response.status_code == 200


def test_clients_work_with_mock_server_subprocess_and_fault_recovery(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "mock-server.log"
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "mock_services.app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        "0",
        "--log-level",
        "info",
    ]
    with log_path.open("wb") as output_file:
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            stdout=output_file,
            stderr=subprocess.STDOUT,
        )

    try:
        port = _wait_until_ready(process, log_path)
        root_url = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=root_url, timeout=1, trust_env=False) as admin:
            with PaymentClient(f"{root_url}/payments", 1, 0) as payment:
                assert payment.ping() is True

                accept_key = f"accept-{uuid4().hex}"
                _set_payment_behavior(admin, "accept_pending")
                accepted = payment.create_refund(accept_key, "ORD102", "RET102", 100, "INR")
                assert accepted.status.value == "accepted"
                assert payment.get_refund_by_key(accept_key).status.value == "confirmed"

                failed_key = f"failed-{uuid4().hex}"
                _set_payment_behavior(admin, "fail")
                rejected = payment.create_refund(failed_key, "ORD102", "RET102", 200, "INR")
                replay = payment.create_refund(failed_key, "ORD102", "RET102", 200, "INR")
                assert rejected.status.value == "rejected"
                assert replay.provider_reference == rejected.provider_reference
                assert replay.status.value == "rejected"

                uncertain_key = f"timeout-{uuid4().hex}"
                _set_payment_behavior(admin, "timeout_after_accept", delay_seconds=0.25)
                with PaymentClient(f"{root_url}/payments", 0.1, 0) as impatient_payment:
                    with pytest.raises(PaymentOutcomeUnknownError):
                        impatient_payment.create_refund(
                            uncertain_key, "ORD102", "RET102", 300, "INR"
                        )
                # The mock recorded the operation before waiting; a same-key replay is safe.
                replay_after_timeout = payment.create_refund(
                    uncertain_key, "ORD102", "RET102", 300, "INR"
                )
                lookup_after_timeout = payment.get_refund_by_key(uncertain_key)
                assert replay_after_timeout.status.value == "accepted"
                assert lookup_after_timeout.status.value == "confirmed"
                assert (
                    replay_after_timeout.provider_reference
                    == lookup_after_timeout.provider_reference
                )
                replay_after_lookup = payment.create_refund(
                    uncertain_key, "ORD102", "RET102", 300, "INR"
                )
                assert replay_after_lookup.status.value == "confirmed"
                assert (
                    replay_after_lookup.provider_reference
                    == lookup_after_timeout.provider_reference
                )

            with ShippingClient(f"{root_url}/shipping", 1, 0) as shipping:
                tracking = shipping.get_tracking("ORD102")
                assert tracking.status == "delivered"
                assert tracking.tracking_reference == "MOCK-ORD102"

            with TicketingClient(f"{root_url}/ticketing", 1, 0) as ticketing:
                updated = ticketing.update_ticket_status(
                    "TKT-102", TicketStatus.RESOLVED, "synthetic test"
                )
                fetched = ticketing.get_ticket("TKT-102")
                assert updated.status is TicketStatus.RESOLVED
                assert fetched.status is TicketStatus.RESOLVED
    finally:
        _stop_server(process)
