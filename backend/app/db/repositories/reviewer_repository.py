"""Query-only persistence access for reviewer queue and detail views."""

from datetime import datetime
from typing import cast as typing_cast
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    String,
    and_,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy import cast as sql_cast
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.db.models.models import (
    ActionProposal,
    Approval,
    Customer,
    Order,
    RefundOperation,
    Return,
    Ticket,
    TicketEvidence,
    TicketNote,
    User,
    WorkflowRun,
)
from app.domain.enums import ReviewerNoteKind


def queue_page(session: Session, tab: str, limit: int, offset: int) -> tuple[list[RowMapping], int]:
    """Use the same tab-filtered projection for the count and visible rows."""
    latest_refund_status = (
        select(RefundOperation.status)
        .where(RefundOperation.proposal_id == ActionProposal.id)
        .order_by(RefundOperation.created_at.desc(), RefundOperation.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    expired_by_ticket = (
        select(
            WorkflowRun.ticket_id.label("ticket_id"),
            literal(True).label("expired_before"),
        )
        .select_from(Approval)
        .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
        .join(WorkflowRun, ActionProposal.run_id == WorkflowRun.id)
        .where(Approval.status == "expired")
        .group_by(WorkflowRun.ticket_id)
        .subquery("expired_approvals_by_ticket")
    )
    handled = (
        select(TicketNote.id)
        .where(
            TicketNote.ticket_id == Ticket.id,
            TicketNote.kind == ReviewerNoteKind.HANDLED_MANUALLY.value,
        )
        .correlate(Ticket)
        .exists()
    )
    eligible_ticket = (
        Ticket.category != "order_status",
        Ticket.status.notin_(("not_eligible", "waiting")),
    )
    approval_rows = (
        select(
            literal("approval").label("item_type"),
            sql_cast(Approval.id, String).label("id"),
            Ticket.display_id.label("ticket_id"),
            Ticket.category.label("category"),
            Ticket.status.label("ticket_status"),
            Ticket.summary.label("summary"),
            Order.display_id.label("order_id"),
            Approval.created_at.label("created_at"),
            ActionProposal.amount_minor.label("amount_minor"),
            ActionProposal.currency.label("currency"),
            Approval.status.label("approval_status"),
            latest_refund_status.label("refund_status"),
            Approval.expires_at.label("expires_at"),
            func.coalesce(expired_by_ticket.c.expired_before, False).label("expired_before"),
            WorkflowRun.metrics["reason_code"].as_string().label("reason_code"),
        )
        .select_from(Approval)
        .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
        .join(WorkflowRun, ActionProposal.run_id == WorkflowRun.id)
        .join(Ticket, WorkflowRun.ticket_id == Ticket.id)
        .join(Order, Ticket.order_id == Order.id)
        .outerjoin(expired_by_ticket, expired_by_ticket.c.ticket_id == Ticket.id)
        .where(*eligible_ticket)
    )
    latest_run_id = (
        select(WorkflowRun.id)
        .where(WorkflowRun.ticket_id == Ticket.id)
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        .limit(1)
        .correlate(Ticket)
        .scalar_subquery()
    )
    escalation_rows = (
        select(
            literal("escalation").label("item_type"),
            Ticket.display_id.label("id"),
            Ticket.display_id.label("ticket_id"),
            Ticket.category.label("category"),
            Ticket.status.label("ticket_status"),
            Ticket.summary.label("summary"),
            Order.display_id.label("order_id"),
            WorkflowRun.created_at.label("created_at"),
            sql_cast(literal(None), BigInteger).label("amount_minor"),
            sql_cast(literal(None), String).label("currency"),
            sql_cast(literal(None), String).label("approval_status"),
            sql_cast(literal(None), String).label("refund_status"),
            sql_cast(literal(None), DateTime(timezone=True)).label("expires_at"),
            literal(False).label("expired_before"),
            WorkflowRun.metrics["reason_code"].as_string().label("reason_code"),
        )
        .select_from(Ticket)
        .join(Order, Ticket.order_id == Order.id)
        .join(WorkflowRun, WorkflowRun.id == latest_run_id)
        .where(*eligible_ticket, Ticket.status == "escalated")
    )

    if tab == "pending":
        approval_rows = approval_rows.where(Approval.status == "pending")
        escalation_rows = escalation_rows.where(~handled)
    elif tab == "in_progress":
        approval_rows = approval_rows.where(
            Approval.status == "approved",
            or_(latest_refund_status.is_(None), latest_refund_status != "succeeded"),
        )
        escalation_rows = escalation_rows.where(literal(False))
    elif tab == "completed":
        approval_rows = approval_rows.where(
            Approval.status == "approved", latest_refund_status == "succeeded"
        )
        escalation_rows = escalation_rows.where(handled)
    elif tab == "rejected":
        approval_rows = approval_rows.where(Approval.status == "rejected")
        escalation_rows = escalation_rows.where(literal(False))
    else:
        raise ValueError("unknown reviewer queue tab")

    filtered = union_all(approval_rows, escalation_rows).subquery("review_queue")
    total = session.scalar(select(func.count()).select_from(filtered)) or 0
    rows = list(
        session.execute(
            select(filtered)
            .order_by(filtered.c.created_at.desc(), filtered.c.id.desc())
            .limit(limit)
            .offset(offset)
        ).mappings()
    )
    return rows, total


def evidence_for_queue_ticket(
    session: Session, ticket_display_id: str, evidence_id: UUID
) -> TicketEvidence | None:
    """Find evidence only when its ticket currently appears in a reviewer queue tab."""
    visible_approval = (
        select(Approval.id)
        .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
        .join(WorkflowRun, ActionProposal.run_id == WorkflowRun.id)
        .where(
            WorkflowRun.ticket_id == Ticket.id,
            Approval.status.in_(("pending", "approved", "rejected")),
        )
        .exists()
    )
    visible_escalation = and_(
        Ticket.status == "escalated",
        select(WorkflowRun.id).where(WorkflowRun.ticket_id == Ticket.id).exists(),
    )
    statement = (
        select(TicketEvidence)
        .join(Ticket, TicketEvidence.ticket_id == Ticket.id)
        .where(
            TicketEvidence.id == evidence_id,
            Ticket.display_id.collate("C") == ticket_display_id,
            Ticket.category != "order_status",
            Ticket.status.notin_(("not_eligible", "waiting")),
            or_(visible_approval, visible_escalation),
        )
    )
    return session.scalar(statement)


def ticket_visible_in_queue(session: Session, ticket_id: UUID) -> bool:
    """Check the union of current queue tabs without paging or loading customer data."""
    has_queue_approval = (
        select(Approval.id)
        .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
        .join(WorkflowRun, ActionProposal.run_id == WorkflowRun.id)
        .where(
            WorkflowRun.ticket_id == Ticket.id,
            Approval.status.in_(("pending", "approved", "rejected")),
        )
        .exists()
    )
    has_escalation = and_(
        Ticket.status == "escalated",
        select(WorkflowRun.id).where(WorkflowRun.ticket_id == Ticket.id).exists(),
    )
    statement = select(Ticket.id).where(
        Ticket.id == ticket_id,
        Ticket.category != "order_status",
        Ticket.status.notin_(("not_eligible", "waiting")),
        or_(has_queue_approval, has_escalation),
    )
    return session.scalar(statement) is not None


def approval_detail(
    session: Session, approval_id: UUID
) -> tuple[Approval, ActionProposal, WorkflowRun, Ticket, Order, Customer, User | None] | None:
    statement = (
        select(Approval, ActionProposal, WorkflowRun, Ticket, Order, Customer, User)
        .join(ActionProposal, Approval.proposal_id == ActionProposal.id)
        .join(WorkflowRun, ActionProposal.run_id == WorkflowRun.id)
        .join(Ticket, WorkflowRun.ticket_id == Ticket.id)
        .join(Order, Ticket.order_id == Order.id)
        .join(Customer, Ticket.customer_id == Customer.id)
        .outerjoin(User, Approval.reviewer_id == User.id)
        .where(Approval.id == approval_id, Ticket.category != "order_status")
    )
    row = session.execute(statement).one_or_none()
    return (
        None
        if row is None
        else typing_cast(
            tuple[Approval, ActionProposal, WorkflowRun, Ticket, Order, Customer, User | None],
            tuple(row),
        )
    )


def escalation_detail(
    session: Session, ticket_display_id: str
) -> tuple[Ticket, Order, WorkflowRun, Customer] | None:
    latest_run_id = (
        select(WorkflowRun.id)
        .where(WorkflowRun.ticket_id == Ticket.id)
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        .limit(1)
        .correlate(Ticket)
        .scalar_subquery()
    )
    statement = (
        select(Ticket, Order, WorkflowRun, Customer)
        .join(Order, Ticket.order_id == Order.id)
        .join(WorkflowRun, WorkflowRun.id == latest_run_id)
        .join(Customer, Ticket.customer_id == Customer.id)
        .where(
            Ticket.display_id.collate("C") == ticket_display_id,
            Ticket.status == "escalated",
            Ticket.category != "order_status",
        )
    )
    row = session.execute(statement).one_or_none()
    return (
        None
        if row is None
        else typing_cast(tuple[Ticket, Order, WorkflowRun, Customer], tuple(row))
    )


def returns_for_order(session: Session, order_id: UUID) -> tuple[Return, ...]:
    return tuple(session.scalars(select(Return).where(Return.order_id == order_id)))


def refund_for_proposal(session: Session, proposal_id: UUID) -> RefundOperation | None:
    return session.scalar(
        select(RefundOperation)
        .where(RefundOperation.proposal_id == proposal_id)
        .order_by(RefundOperation.created_at.desc(), RefundOperation.id.desc())
        .limit(1)
    )


def evidence_for_ticket(session: Session, ticket_id: UUID) -> tuple[TicketEvidence, ...]:
    return tuple(
        session.scalars(
            select(TicketEvidence)
            .where(TicketEvidence.ticket_id == ticket_id)
            .order_by(TicketEvidence.created_at, TicketEvidence.id)
        )
    )


def notes_for_ticket(session: Session, ticket_id: UUID) -> tuple[TicketNote, ...]:
    return tuple(
        session.scalars(
            select(TicketNote)
            .where(TicketNote.ticket_id == ticket_id)
            .order_by(TicketNote.created_at, TicketNote.id)
        )
    )


def lock_ticket_by_display_id(session: Session, ticket_display_id: str) -> Ticket | None:
    return session.scalar(
        select(Ticket).where(Ticket.display_id.collate("C") == ticket_display_id).with_for_update()
    )


def handled_note_for_ticket(session: Session, ticket_id: UUID) -> TicketNote | None:
    return session.scalar(
        select(TicketNote)
        .where(
            TicketNote.ticket_id == ticket_id,
            TicketNote.kind == ReviewerNoteKind.HANDLED_MANUALLY.value,
        )
        .order_by(TicketNote.created_at, TicketNote.id)
        .limit(1)
    )


def approving_reviewer_for_operation(session: Session, operation_id: UUID) -> UUID | None:
    statement = (
        select(Approval.reviewer_id)
        .join(ActionProposal, ActionProposal.id == Approval.proposal_id)
        .join(RefundOperation, RefundOperation.proposal_id == ActionProposal.id)
        .where(RefundOperation.id == operation_id, Approval.decision == "approve")
        .limit(1)
    )
    return session.scalar(statement)


def insert_operation_note(
    session: Session,
    *,
    note_id: UUID,
    ticket_id: UUID,
    author_id: UUID,
    kind: str,
    body: str,
    created_at: datetime,
) -> TicketNote:
    statement = (
        insert(TicketNote)
        .values(
            id=note_id,
            ticket_id=ticket_id,
            author_id=author_id,
            kind=kind,
            body=body,
            created_at=created_at,
        )
        .on_conflict_do_nothing(index_elements=[TicketNote.id])
        .returning(TicketNote.id)
    )
    inserted_id = session.scalar(statement)
    if inserted_id is None:
        existing = session.get(TicketNote, note_id)
        if existing is None:
            raise RuntimeError("refund confirmation note conflict row is unavailable")
        return existing
    inserted = session.get(TicketNote, inserted_id)
    if inserted is None:
        raise RuntimeError("inserted refund confirmation note is unavailable")
    return inserted
