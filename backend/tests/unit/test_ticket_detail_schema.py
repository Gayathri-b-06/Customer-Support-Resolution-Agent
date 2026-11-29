"""Contract tests for the customer ticket detail response."""

from uuid import UUID

from app.schemas.tickets import TicketDetailResponse


def test_ticket_detail_run_id_is_optional_and_nullable() -> None:
    field = TicketDetailResponse.model_fields["run_id"]

    assert field.annotation == UUID | None
    assert field.is_required() is False
    assert field.default is None
