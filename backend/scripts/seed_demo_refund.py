"""Add one synthetic, eligible refund order to the local development database."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db.models.models import Customer, Order, OrderItem, Return, User
from app.domain.money import require_positive_amount
from scripts.seed_data import SEED_PEOPLE

KOLKATA = ZoneInfo("Asia/Kolkata")
LOCAL_DATABASE_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class DemoRefundSeedError(ValueError):
    """A safe-to-display validation error for the explicit demo seeder."""


@dataclass(frozen=True)
class DemoRefundRows:
    order: Order
    item: OrderItem
    return_row: Return


def validate_dev_database_url(database_url: str) -> None:
    """Allow only the local support_agent database; never echo the URL in errors."""
    try:
        parsed = make_url(database_url)
    except Exception:
        raise DemoRefundSeedError("DATABASE_URL is invalid.") from None

    if (
        parsed.database != "support_agent"
        or (parsed.host or "").casefold() not in LOCAL_DATABASE_HOSTS
    ):
        raise DemoRefundSeedError(
            "Refusing to run: DATABASE_URL must target local database support_agent."
        )


def seed_demo_refund_rows(
    session: Session,
    order_display_id: str,
    now: datetime,
    *,
    dry_run: bool = False,
) -> DemoRefundRows:
    """Create one order, item, and received/passed return from the ORD102 profile."""
    if not order_display_id or len(order_display_id) > 64:
        raise DemoRefundSeedError("Order ID must be between 1 and 64 characters.")
    if now.tzinfo is None or now.utcoffset() is None:
        raise DemoRefundSeedError("The reference time must include a timezone.")
    if session.scalar(select(Order.id).where(Order.display_id == order_display_id)) is not None:
        raise DemoRefundSeedError("That order ID already exists.")

    first_customer = SEED_PEOPLE[0]
    user = session.scalar(select(User).where(User.email == first_customer.email))
    if user is None:
        raise DemoRefundSeedError("The seeded Ananya customer profile is missing.")
    customer = session.scalar(select(Customer).where(Customer.user_id == user.id))
    if customer is None:
        raise DemoRefundSeedError("The seeded Ananya customer profile is missing.")

    profile_order = session.scalar(select(Order).where(Order.display_id == "ORD102"))
    if profile_order is None or profile_order.customer_id != customer.id:
        raise DemoRefundSeedError("The seeded ORD102 refund profile is missing.")
    profile_item = session.scalar(
        select(OrderItem).where(OrderItem.order_id == profile_order.id).order_by(OrderItem.id)
    )
    if profile_item is None:
        raise DemoRefundSeedError("The seeded ORD102 item profile is missing.")
    profile_return = session.scalar(select(Return).where(Return.order_id == profile_order.id))
    if (
        profile_return is None
        or profile_return.status != "received"
        or profile_return.inspection_status != "passed"
    ):
        raise DemoRefundSeedError("The seeded ORD102 return profile is not refund-eligible.")

    amount = require_positive_amount(profile_order.paid_amount_minor)
    if profile_item.paid_amount_minor != amount:
        raise DemoRefundSeedError("The seeded ORD102 amount profile is inconsistent.")

    local_now = now.astimezone(KOLKATA)
    delivered_at = local_now - timedelta(days=3)
    requested_at = local_now - timedelta(hours=2)
    received_at = local_now
    order = Order(
        id=uuid4(),
        display_id=order_display_id,
        customer_id=customer.id,
        status="delivered",
        shipment_status="delivered",
        currency=profile_order.currency,
        paid_amount_minor=amount,
        purchased_at=now.astimezone(UTC) - timedelta(days=30),
        delivered_at=delivered_at,
        estimated_delivery=None,
    )
    item = OrderItem(
        id=uuid4(),
        order_id=order.id,
        product_name=profile_item.product_name,
        quantity=1,
        paid_amount_minor=amount,
    )
    return_row = Return(
        id=uuid4(),
        order_id=order.id,
        status=profile_return.status,
        requested_at=requested_at,
        received_at=received_at,
        inspection_status=profile_return.inspection_status,
    )
    rows = DemoRefundRows(order=order, item=item, return_row=return_row)
    if not dry_run:
        session.add_all((order, item, return_row))
        session.flush()
    return rows


def _preview(rows: DemoRefundRows) -> str:
    delivered_at = rows.order.delivered_at
    requested_at = rows.return_row.requested_at
    received_at = rows.return_row.received_at
    assert delivered_at is not None and requested_at is not None and received_at is not None
    return "\n".join(
        (
            "Would insert order:",
            f"  display_id={rows.order.display_id}, customer=Ananya Rao, "
            f"status={rows.order.status}, "
            f"shipment_status={rows.order.shipment_status}, currency={rows.order.currency}, "
            f"paid_amount_minor={rows.order.paid_amount_minor}, "
            f"purchased_at={rows.order.purchased_at.isoformat()}, "
            f"delivered_at={delivered_at.isoformat()}, estimated_delivery=None",
            "Would insert order item:",
            f"  product_name={rows.item.product_name}, quantity={rows.item.quantity}, "
            f"paid_amount_minor={rows.item.paid_amount_minor}",
            "Would insert return:",
            f"  status={rows.return_row.status}, "
            f"requested_at={requested_at.isoformat()}, "
            f"received_at={received_at.isoformat()}, "
            f"inspection_status={rows.return_row.inspection_status}",
        )
    )


def _arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order-id", required=True, help="New synthetic order display ID")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing rows")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _arguments(argv)
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print(
            "Refusing to run: DATABASE_URL is not set in the process environment.",
            file=sys.stderr,
        )
        return 2
    try:
        validate_dev_database_url(database_url)
    except DemoRefundSeedError as error:
        print(str(error), file=sys.stderr)
        return 2

    engine: Engine | None = None
    try:
        engine = create_engine(database_url, pool_pre_ping=True)
        with Session(engine) as session, session.begin():
            rows = seed_demo_refund_rows(
                session,
                args.order_id,
                datetime.now(UTC),
                dry_run=args.dry_run,
            )
            if args.dry_run:
                print(_preview(rows))
            else:
                print(f"Inserted one order, one order item, and one return for {args.order_id}.")
    except DemoRefundSeedError as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception:
        # Database and driver exceptions can contain credential-bearing connection URLs.
        print("Demo refund seed failed; database details were suppressed.", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
