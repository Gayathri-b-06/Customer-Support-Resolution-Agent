import { useCallback, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { reviewerActionError } from "./reviewerError";
import type {
  ApprovalReviewResponse,
  EscalationReviewResponse,
  ReviewerNoteResponse,
  ReviewerNoteKind,
} from "../../api/generated";
import { ApiError } from "../../api/client";
import {
  useApproval,
  useCreateReviewerNote,
  useDecideApproval,
  useDownloadEvidence,
  useEscalation,
} from "../../api/hooks";
import { Button } from "../../components/Button";
import { Card } from "../../components/Card";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { DateText } from "../../components/DateText";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { EvidenceGrid } from "../../components/EvidenceGrid";
import { MoneyText } from "../../components/MoneyText";
import { Skeleton } from "../../components/Skeleton";
import "./reviewerScreens.css";

const NOTE_LIMIT = 4000;
export const HANDLED_NOTE_KIND = "handled_manually" satisfies ReviewerNoteKind;

function isRecordNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

function isTicketDisplayId(value: string): boolean {
  return /^TKT-/i.test(value);
}

function NoteList({ notes }: { notes: ReviewerNoteResponse[] }) {
  const kindLabel: Record<ReviewerNoteResponse["kind"], string> = {
    note: "Reviewer note",
    [HANDLED_NOTE_KIND]: "Handled manually",
    system_refund_confirmed: "System refund confirmation",
  };
  return notes.length === 0
    ? <p className="reviewer-muted">No notes recorded.</p>
    : <ul className="reviewer-note-list">{notes.map((note) => (
      <li key={note.id}><span>{kindLabel[note.kind]}</span><DateText value={note.created_at} /></li>
    ))}</ul>;
}

function ApprovalChecklist({ detail }: { detail: ApprovalReviewResponse }) {
  const rows = [
    { label: "Order and customer verified", value: detail.order_verified ? "Verified" : "Not verified", complete: detail.order_verified },
    { label: "Evidence", value: `${detail.evidence.length} saved`, complete: detail.evidence.length > 0 },
    {
      label: "Policy citations",
      value: detail.policy_version && detail.policy_refs.length > 0
        ? `${detail.policy_version} · ${detail.policy_refs.length} references`
        : "not available",
      complete: Boolean(detail.policy_version && detail.policy_refs.length > 0),
    },
    { label: "Eligibility and refund balance", value: "not available", complete: false },
  ];
  return <ul className="reviewer-checklist">{rows.map((row) => (
    <li key={row.label} data-complete={row.complete}>
      <span aria-hidden="true">{row.complete ? "✓" : "—"}</span>
      <span>{row.label}</span><strong>{row.value}</strong>
    </li>
  ))}</ul>;
}

function DecisionBanner({ detail }: { detail: ApprovalReviewResponse }) {
  const label = detail.approval_status === "approved" ? "Approved" : "Rejected";
  return <section className="reviewer-decision-banner" aria-live="polite">
    <h2>{label}</h2>
    <p>{detail.decided_by_name ?? "Reviewer not available"}</p>
    <DateText value={detail.decided_at} />
  </section>;
}

function ReviewerNotFound() {
  return <EmptyState title="We couldn’t find that." detail="This review item may not exist or may not be available to your account." />;
}

export function ReviewerDetailPage() {
  const { approvalId = "" } = useParams();
  const escalationMode = isTicketDisplayId(approvalId);
  const approval = useApproval(escalationMode ? "" : approvalId);
  const escalation = useEscalation(escalationMode ? approvalId : "");
  const detail = escalationMode ? escalation.data : approval.data;
  const ticketId = detail?.ticket_id ?? (escalationMode ? approvalId : "");
  const evidenceDownload = useDownloadEvidence(ticketId);
  const decision = useDecideApproval(escalationMode ? "" : approvalId);
  const addNote = useCreateReviewerNote(ticketId);
  const [confirmAction, setConfirmAction] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [noteBody, setNoteBody] = useState("");
  const [formError, setFormError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notFound, setNotFound] = useState(false);
  const decisionLock = useRef(false);
  const noteLock = useRef(false);
  const query = escalationMode ? escalation : approval;
  const closeDialog = useCallback(() => setConfirmAction(null), []);

  if (notFound || isRecordNotFound(query.error)) return <ReviewerNotFound />;
  if (query.isPending) return <Skeleton lines={7} label="Loading reviewer detail" />;
  if (query.error || detail === undefined) return <ErrorPanel onRetry={() => { void query.refetch(); }} />;

  const approvalDetail = escalationMode ? undefined : detail as ApprovalReviewResponse;
  const escalationDetail = escalationMode ? detail as EscalationReviewResponse : undefined;
  const photos = detail.evidence.filter((item) => item.kind === "photo");
  const handled = escalationDetail?.notes.some((note) => note.kind === HANDLED_NOTE_KIND) ?? false;
  const expired = approvalDetail !== undefined && (
    approvalDetail.approval_status === "expired" || approvalDetail.flags.some((flag) => flag.code === "Expired")
  );
  const decided = approvalDetail !== undefined && (approvalDetail.approval_status === "approved" || approvalDetail.approval_status === "rejected");

  async function refetchAfterAction() {
    try {
      await query.refetch();
    } catch {
      // The query error state renders the safe retry panel.
    }
  }

  async function submitDecision() {
    if (decisionLock.current || decision.isPending || !confirmAction || escalationMode) return;
    decisionLock.current = true;
    setActionError("");
    try {
      await decision.mutateAsync({
        decision: confirmAction,
        ...(confirmAction === "reject" ? { reason: reason.trim() } : {}),
      });
      setConfirmAction(null);
      await refetchAfterAction();
    } catch (error) {
      setConfirmAction(null);
      setActionError(reviewerActionError(error));
      if (isRecordNotFound(error)) setNotFound(true);
      await refetchAfterAction();
    } finally {
      decisionLock.current = false;
    }
  }

  async function submitNote(kind: "note" | typeof HANDLED_NOTE_KIND) {
    if (noteLock.current || addNote.isPending || !escalationMode) return;
    const body = kind === HANDLED_NOTE_KIND ? "Marked handled manually." : noteBody.trim();
    if (!body.trim()) {
      setFormError("Add a note before saving.");
      return;
    }
    if (body.length > NOTE_LIMIT) {
      setFormError("The note must be no longer than 4,000 characters.");
      return;
    }
    noteLock.current = true;
    setFormError("");
    setActionError("");
    try {
      await addNote.mutateAsync({ kind, body });
      if (kind === "note") setNoteBody("");
      await refetchAfterAction();
    } catch (error) {
      setActionError(reviewerActionError(error));
      if (isRecordNotFound(error)) setNotFound(true);
      await refetchAfterAction();
    } finally {
      noteLock.current = false;
    }
  }

  const summary = escalationMode
    ? (detail as EscalationReviewResponse).summary ?? "not available"
    : (detail as ApprovalReviewResponse).reason;

  return <section className="reviewer-detail" aria-labelledby="reviewer-detail-title">
    <header className="reviewer-detail-header">
      <div><h1 id="reviewer-detail-title">Review {detail.ticket_id}</h1><p>{detail.customer_name} · {detail.order_id}</p></div>
      <Button variant="secondary" type="button" onClick={() => window.history.back()}>Back to queue</Button>
    </header>
    {actionError && <p className="reviewer-action-error" role="alert">{actionError}</p>}
    <div className="reviewer-detail-grid">
      <div className="reviewer-detail-main">
        <Card title="Request and order">
          <dl className="reviewer-detail-facts">
            <div><dt>Customer</dt><dd>{detail.customer_name}</dd></div>
            <div><dt>Order</dt><dd>{detail.order_id}</dd></div>
            <div><dt>Request</dt><dd>{summary || "not available"}</dd></div>
            {!escalationMode && <>
              <div><dt>Action</dt><dd>{(detail as ApprovalReviewResponse).action_type}</dd></div>
              <div><dt>Proposed amount</dt><dd>{(detail as ApprovalReviewResponse).currency} <MoneyText paise={(detail as ApprovalReviewResponse).amount_minor} /></dd></div>
              <div><dt>Order status</dt><dd>{(detail as ApprovalReviewResponse).order_status}</dd></div>
            </>}
          </dl>
        </Card>
        <Card title="Evidence">
          {photos.length === 0
            ? <p className="reviewer-muted">No photos are available.</p>
            : <EvidenceGrid
              items={photos}
              ticketId={detail.ticket_id}
              onDownload={(item) => evidenceDownload.mutateAsync(item.id)}
            />}
        </Card>
        <Card title="Policy citations">
          {escalationMode
            ? <p>not available</p>
            : <>
              <p>{(detail as ApprovalReviewResponse).policy_version || "not available"}</p>
              {(detail as ApprovalReviewResponse).policy_refs.length > 0
                ? <ul>{(detail as ApprovalReviewResponse).policy_refs.map((reference) => <li key={reference}>{reference}</li>)}</ul>
                : <p>not available</p>}
            </>}
        </Card>
        {!escalationMode && <Card title="Review checklist"><ApprovalChecklist detail={detail as ApprovalReviewResponse} /></Card>}
      </div>
      <aside className="reviewer-detail-side">
        {escalationMode ? (
          <Card title="Escalation" description="This ticket is read-only for approval decisions.">
            <p>Reason code: {(detail as EscalationReviewResponse).reason_code ?? "not available"}</p>
          </Card>
        ) : (
          <Card title="Decision">
            {decided
              ? <DecisionBanner detail={detail as ApprovalReviewResponse} />
              : expired
                ? <p className="reviewer-expired-banner" role="status">This approval has expired.</p>
                : <>
                  <p>Expires <DateText value={(detail as ApprovalReviewResponse).expires_at} /></p>
                  <label className="reviewer-field" htmlFor="review-reason">Reason</label>
                  <textarea
                    id="review-reason"
                    value={reason}
                    maxLength={NOTE_LIMIT}
                    onChange={(event) => { setReason(event.target.value); setFormError(""); }}
                    aria-invalid={Boolean(formError)}
                    aria-describedby={formError ? "reviewer-form-error" : undefined}
                  />
                  {formError && <p id="reviewer-form-error" className="reviewer-action-error" role="alert">{formError}</p>}
                  <p className="reviewer-character-count">{reason.length}/{NOTE_LIMIT}</p>
                  <div className="reviewer-detail-actions">
                    <Button type="button" disabled={decision.isPending} onClick={() => setConfirmAction("approve")}>Approve</Button>
                    <Button type="button" variant="secondary" disabled={decision.isPending} onClick={() => {
                      if (!reason.trim()) { setFormError("Add a reason before rejecting."); return; }
                      if (reason.length > NOTE_LIMIT) { setFormError("The reason must be no longer than 4,000 characters."); return; }
                      setConfirmAction("reject");
                    }}>Reject</Button>
                  </div>
                </>}
          </Card>
        )}
        {escalationMode && <Card title="Reviewer notes">
          <NoteList notes={detail.notes} />
          <form onSubmit={(event) => { event.preventDefault(); void submitNote("note"); }}>
            <label className="reviewer-field" htmlFor="reviewer-note">Add note</label>
            <textarea id="reviewer-note" value={noteBody} maxLength={NOTE_LIMIT} onChange={(event) => { setNoteBody(event.target.value); setFormError(""); }} aria-invalid={Boolean(formError)} aria-describedby={formError ? "reviewer-form-error" : undefined} />
            <div className="reviewer-detail-actions">
              <Button type="submit" disabled={addNote.isPending}>Add note</Button>
              <Button type="button" variant="secondary" disabled={addNote.isPending || handled} onClick={() => void submitNote(HANDLED_NOTE_KIND)}>Mark handled</Button>
            </div>
          </form>
          {handled && <p role="status">Handled manually</p>}
          {formError && <p id="reviewer-form-error" className="reviewer-action-error" role="alert">{formError}</p>}
        </Card>}
        {!escalationMode && <Card title="Notes"><NoteList notes={(detail as ApprovalReviewResponse).notes} /></Card>}
      </aside>
    </div>
    {!escalationMode && <ConfirmDialog
      open={confirmAction !== null}
      title={confirmAction === "reject" ? "Confirm rejection" : "Confirm approval"}
      description={<span>{confirmAction === "reject" ? "Reject" : "Approve"} order {detail.order_id} for <MoneyText paise={(detail as ApprovalReviewResponse).amount_minor} />?</span>}
      confirmLabel={confirmAction === "reject" ? "Confirm rejection" : "Confirm approval"}
      onCancel={closeDialog}
      onConfirm={() => void submitDecision()}
    />}
  </section>;
}
