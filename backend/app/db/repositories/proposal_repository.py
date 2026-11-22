"""Query proposal and approval rows used by the proposal service."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.models import ActionProposal, Approval, WorkflowRun


def lock_workflow_run(session: Session, run_id: UUID) -> WorkflowRun | None:
    return session.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id).with_for_update())


def workflow_run(session: Session, run_id: UUID) -> WorkflowRun | None:
    return session.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id))


def proposals_for_run(session: Session, run_id: UUID) -> tuple[ActionProposal, ...]:
    statement = (
        select(ActionProposal)
        .where(ActionProposal.run_id == run_id)
        .order_by(ActionProposal.created_at, ActionProposal.id)
    )
    return tuple(session.scalars(statement))


def latest_approval_for_proposal(session: Session, proposal_id: UUID) -> Approval | None:
    statement = (
        select(Approval)
        .where(Approval.proposal_id == proposal_id)
        .order_by(Approval.created_at.desc(), Approval.id)
        .limit(1)
    )
    return session.scalar(statement)
