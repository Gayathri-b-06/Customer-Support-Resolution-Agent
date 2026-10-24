"""Insert the repeatable synthetic scenarios used by later tasks and screens."""

from __future__ import annotations

# ruff: noqa: E501
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, Engine, create_engine, text

from app.config import Settings
from app.services.auth_service import hash_password

KOLKATA = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True)
class SeedPerson:
    """Fake account details kept in one obvious place for the demo seed."""

    email: str
    password: str
    role: str
    display_name: str


@dataclass(frozen=True)
class SeedOrder:
    """One synthetic order, optional return, and optional ticket scenario."""

    display_id: str
    customer_email: str
    product_name: str
    paid_amount_minor: int
    status: str
    shipment_status: str
    delivered_at: datetime | None
    estimated_delivery: datetime | None
    return_status: str | None
    inspection_status: str | None
    requested_at: datetime | None
    received_at: datetime | None
    ticket_display_id: str | None
    ticket_category: str | None
    ticket_status: str | None
    ticket_created_at: datetime | None
    ticket_summary: str | None


# These are deliberately fake credentials for the local synthetic demo data only.
SEED_PEOPLE = (
    SeedPerson("ananya.customer@example.test", "FakeCustomerOne!2026", "customer", "Ananya Rao"),
    SeedPerson("bharat.customer@example.test", "FakeCustomerTwo!2026", "customer", "Bharat Shah"),
    SeedPerson("reena.reviewer@example.test", "FakeReviewer!2026", "reviewer", "Reena Iyer"),
)


def _at_kolkata_safe_time(day: date) -> datetime:
    """Use 11:00 IST so calendar-day scenarios never depend on a UTC day boundary."""
    return datetime.combine(day, time(hour=11), tzinfo=KOLKATA).astimezone(UTC)


def build_seed_orders(reference_time: datetime) -> tuple[SeedOrder, ...]:
    """Build all scenario dates from one reference time, without reading a clock or database."""
    if reference_time.tzinfo is None:
        raise ValueError("reference_time must be timezone-aware")

    reference_utc = reference_time.astimezone(UTC)
    day_zero = reference_utc.astimezone(KOLKATA).date()
    delivered_day_zero = _at_kolkata_safe_time(day_zero)
    requested_day_seven = _at_kolkata_safe_time(day_zero + timedelta(days=7))
    requested_day_eight = _at_kolkata_safe_time(day_zero + timedelta(days=8))
    delivered_before_reference = _at_kolkata_safe_time(day_zero - timedelta(days=3))
    damaged_delivery = _at_kolkata_safe_time(day_zero - timedelta(days=4))

    return (
        SeedOrder("ORD102", "ananya.customer@example.test", "Orion wireless headphones", 249900, "delivered", "delivered", delivered_day_zero, None, "received", "passed", requested_day_seven, requested_day_seven + timedelta(hours=2), "TKT-102", "refund_request", "received", reference_utc - timedelta(hours=1), "Day 7 standard return"),
        SeedOrder("ORD103", "ananya.customer@example.test", "Nova mechanical keyboard", 799900, "delivered", "delivered", delivered_day_zero, None, "received", "passed", requested_day_eight, requested_day_eight + timedelta(hours=2), "TKT-103", "refund_request", "received", reference_utc - timedelta(hours=2), "Day 8 standard return"),
        SeedOrder("ORD104", "ananya.customer@example.test", "Pixel ergonomic mouse", 349900, "delivered", "delivered", delivered_before_reference, None, "received", "not_inspected", delivered_before_reference + timedelta(days=2), delivered_before_reference + timedelta(days=3), "TKT-104", "refund_request", "received", reference_utc - timedelta(days=1), "Inspection pending"),
        SeedOrder("ORD105", "ananya.customer@example.test", "Aster monitor stand", 189900, "delivered", "delivered", delivered_before_reference, None, "received", "failed", delivered_before_reference + timedelta(days=2), delivered_before_reference + timedelta(days=3), "TKT-105", "refund_request", "received", reference_utc - timedelta(days=1), "Inspection failed"),
        SeedOrder("ORD106", "ananya.customer@example.test", "Lumen USB-C hub", 299900, "delivered", "delivered", delivered_before_reference, None, "received", "unknown", delivered_before_reference + timedelta(days=2), delivered_before_reference + timedelta(days=3), "TKT-106", "refund_request", "received", reference_utc - timedelta(days=1), "Inspection unknown"),
        SeedOrder("ORD107", "ananya.customer@example.test", "Echo portable speaker", 459900, "delivered", "delivered", delivered_before_reference, None, "in_transit", "not_inspected", delivered_before_reference + timedelta(days=1), None, "TKT-107", "refund_request", "received", reference_utc - timedelta(days=1), "Return in transit"),
        SeedOrder("ORD108", "ananya.customer@example.test", "Vertex webcam", 389900, "delivered", "delivered", delivered_before_reference, None, "unknown", "unknown", delivered_before_reference + timedelta(days=1), None, "TKT-108", "refund_request", "received", reference_utc - timedelta(days=1), "Return status unknown"),
        SeedOrder("ORD109", "ananya.customer@example.test", "Atlas desk lamp", 159900, "delivered", "delivered", None, None, "received", "passed", reference_utc - timedelta(days=1), reference_utc - timedelta(hours=12), "TKT-109", "refund_request", "received", reference_utc - timedelta(hours=6), "Delivery date missing"),
        SeedOrder("ORD110", "ananya.customer@example.test", "Cirrus tablet case", 129900, "delivered", "delivered", damaged_delivery, None, "received", "passed", damaged_delivery + timedelta(hours=12), damaged_delivery + timedelta(days=1), "TKT-110", "damaged_item", "received", damaged_delivery + timedelta(hours=47), "Damage reported at 47 hours"),
        SeedOrder("ORD111", "ananya.customer@example.test", "Sierra laptop sleeve", 219900, "delivered", "delivered", damaged_delivery, None, "received", "passed", damaged_delivery + timedelta(hours=12), damaged_delivery + timedelta(days=1), "TKT-111", "damaged_item", "received", damaged_delivery + timedelta(hours=48), "Damage reported at 48 hours"),
        SeedOrder("ORD112", "ananya.customer@example.test", "Harbor phone charger", 99900, "delivered", "delivered", damaged_delivery, None, "received", "passed", damaged_delivery + timedelta(hours=12), damaged_delivery + timedelta(days=1), "TKT-112", "damaged_item", "received", damaged_delivery + timedelta(hours=48, minutes=1), "Damage reported at 48 hours and one minute"),
        SeedOrder("ORD113", "ananya.customer@example.test", "Quill e-reader", 1099900, "processing", "processing", None, reference_utc + timedelta(days=3), None, None, None, None, "TKT-113", "order_status", "resolved", reference_utc - timedelta(days=2), "Order is processing"),
        SeedOrder("ORD114", "ananya.customer@example.test", "Fjord smart watch", 649900, "shipped", "in_transit", None, reference_utc + timedelta(days=1), None, None, None, None, "TKT-114", "order_status", "resolved", reference_utc - timedelta(days=2), "Order has shipped"),
        SeedOrder("ORD115", "ananya.customer@example.test", "Cobalt wireless charger", 279900, "delivered", "delivered", delivered_before_reference, None, None, None, None, None, "TKT-115", "order_status", "resolved", reference_utc - timedelta(days=2), "Order delivered"),
        SeedOrder("ORD116", "ananya.customer@example.test", "Maple Bluetooth tracker", 149900, "delivered", "delivered", delivered_before_reference, None, "not_requested", "not_inspected", None, None, "TKT-116", "refund_request", "received", reference_utc - timedelta(days=1), "No return requested"),
        SeedOrder("ORD117", "bharat.customer@example.test", "Solstice noise cancelling earbuds", 559900, "delivered", "delivered", delivered_before_reference, None, "received", "passed", delivered_before_reference + timedelta(days=1), delivered_before_reference + timedelta(days=2), "TKT-117", "refund_request", "received", reference_utc - timedelta(days=1), "Second customer return"),
    )


def _scalar_id(connection: Connection, statement: str, **parameters: object) -> object:
    result = connection.execute(text(statement), parameters)
    return result.scalar_one()


def _user_id(connection: Connection, person: SeedPerson) -> object:
    connection.execute(
        text(
            """
            INSERT INTO app.users (email, password_hash, role, display_name)
            VALUES (:email, :password_hash, :role, :display_name)
            ON CONFLICT (email) DO NOTHING
            """
        ),
        {"email": person.email, "password_hash": hash_password(person.password), "role": person.role, "display_name": person.display_name},
    )
    return _scalar_id(connection, "SELECT id FROM app.users WHERE email = :email", email=person.email)


def _customer_id(connection: Connection, user_id: object, name: str) -> object:
    connection.execute(
        text(
            """
            INSERT INTO app.customers (user_id, name)
            VALUES (:user_id, :name)
            ON CONFLICT (user_id) DO NOTHING
            """
        ),
        {"user_id": user_id, "name": name},
    )
    return _scalar_id(connection, "SELECT id FROM app.customers WHERE user_id = :user_id", user_id=user_id)


def _insert_order(connection: Connection, order: SeedOrder, customer_id: object, reference_time: datetime) -> object:
    connection.execute(
        text(
            """
            INSERT INTO app.orders (
                display_id, customer_id, status, shipment_status, currency, paid_amount_minor,
                purchased_at, delivered_at, estimated_delivery
            ) VALUES (
                :display_id, :customer_id, :status, :shipment_status, 'INR', :paid_amount_minor,
                :purchased_at, :delivered_at, :estimated_delivery
            ) ON CONFLICT (display_id) DO NOTHING
            """
        ),
        {"display_id": order.display_id, "customer_id": customer_id, "status": order.status, "shipment_status": order.shipment_status, "paid_amount_minor": order.paid_amount_minor, "purchased_at": reference_time - timedelta(days=30), "delivered_at": order.delivered_at, "estimated_delivery": order.estimated_delivery},
    )
    order_id = _scalar_id(connection, "SELECT id FROM app.orders WHERE display_id = :display_id", display_id=order.display_id)
    item_exists = connection.execute(text("SELECT 1 FROM app.order_items WHERE order_id = :order_id LIMIT 1"), {"order_id": order_id}).scalar_one_or_none()
    if item_exists is None:
        connection.execute(text("INSERT INTO app.order_items (order_id, product_name, quantity, paid_amount_minor) VALUES (:order_id, :product_name, 1, :paid_amount_minor)"), {"order_id": order_id, "product_name": order.product_name, "paid_amount_minor": order.paid_amount_minor})
    return order_id


def _insert_return(connection: Connection, order_id: object, order: SeedOrder) -> None:
    if order.return_status is None or order.inspection_status is None:
        return
    connection.execute(
        text(
            """
            INSERT INTO app.returns (order_id, status, inspection_status, requested_at, received_at)
            SELECT :order_id, :status, :inspection_status, :requested_at, :received_at
            WHERE NOT EXISTS (SELECT 1 FROM app.returns WHERE order_id = :order_id)
            """
        ),
        {"order_id": order_id, "status": order.return_status, "inspection_status": order.inspection_status, "requested_at": order.requested_at, "received_at": order.received_at},
    )


def _insert_ticket(connection: Connection, order_id: object, customer_id: object, order: SeedOrder) -> None:
    if order.ticket_display_id is None:
        return
    # I set the starting status directly only for this seed, because ticket services arrive later.
    connection.execute(
        text(
            """
            INSERT INTO app.tickets (
                display_id, customer_id, order_id, category, status, summary, created_at, updated_at
            ) VALUES (
                :display_id, :customer_id, :order_id, :category, :status, :summary, :created_at,
                :created_at
            ) ON CONFLICT (display_id) DO NOTHING
            """
        ),
        {"display_id": order.ticket_display_id, "customer_id": customer_id, "order_id": order_id, "category": order.ticket_category, "status": order.ticket_status, "summary": order.ticket_summary, "created_at": order.ticket_created_at},
    )


def seed_data(connection: Connection, reference_time: datetime | None = None) -> None:
    """Create missing fake seed rows only; existing rows and dates are deliberately preserved."""
    effective_reference = (reference_time or datetime.now(UTC)).astimezone(UTC)
    user_ids = {person.email: _user_id(connection, person) for person in SEED_PEOPLE}
    customer_ids = {
        person.email: _customer_id(connection, user_ids[person.email], person.display_name)
        for person in SEED_PEOPLE
        if person.role == "customer"
    }
    for order in build_seed_orders(effective_reference):
        customer_id = customer_ids[order.customer_email]
        order_id = _insert_order(connection, order, customer_id, effective_reference)
        _insert_return(connection, order_id, order)
        _insert_ticket(connection, order_id, customer_id, order)


def main() -> None:
    """Seed the configured development database only when the owner runs this module explicitly."""
    settings = Settings()  # type: ignore[call-arg]
    database_url = settings.database_url.get_secret_value()
    engine: Engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            seed_data(connection)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
