import { useState } from "react";
import { ConfirmDialog } from "./ConfirmDialog";
import { MoneyText } from "./MoneyText";

export type DecisionChecklistItem = { id: string; label: string; complete: boolean };
export type DecisionPanelState = "pending" | "expired" | "approved" | "rejected";
export function DecisionPanel({
  checklist, expiresLabel, state, amountMinor, orderId, decisionLabel, onApprove, onReject,
}: {
  checklist: DecisionChecklistItem[];
  expiresLabel: string;
  state: DecisionPanelState;
  amountMinor: number;
  orderId: string;
  decisionLabel?: string;
  onApprove: () => void;
  onReject: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  if (state !== "pending") return <section className="decision-result" aria-live="polite">
    <h2>{state === "expired" ? "Expired" : state === "approved" ? "Decision recorded" : "Decision recorded"}</h2>
    {decisionLabel && <p>{decisionLabel}</p>}
  </section>;

  function reject() {
    if (!reason.trim()) { setError("Add a reason before rejecting."); return; }
    setError(null);
    onReject(reason.trim());
  }

  return <section className="decision-panel" aria-label="Review decision">
    <h2>Review checklist</h2>
    <ul>{checklist.map((item) => <li key={item.id} data-complete={item.complete}>
      <span aria-hidden="true">{item.complete ? "✓" : "○"}</span> {item.label}
    </li>)}</ul>
    <p>{expiresLabel}</p>
    <label htmlFor="decision-reason">Add reason</label>
    <textarea id="decision-reason" value={reason} onChange={(event) => setReason(event.target.value)} aria-invalid={Boolean(error)} aria-describedby={error ? "decision-reason-error" : undefined} />
    {error && <p id="decision-reason-error" className="field-error" role="alert">{error}</p>}
    <div className="decision-actions">
      <button type="button" onClick={() => setConfirmOpen(true)}>Approve</button>
      <button type="button" onClick={reject}>Reject</button>
    </div>
    <ConfirmDialog open={confirmOpen} title="Confirm approval" description={<span>Approve the request for order {orderId} for <MoneyText paise={amountMinor} />?</span>} confirmLabel="Approve request" onCancel={() => setConfirmOpen(false)} onConfirm={() => { setConfirmOpen(false); onApprove(); }} />
    <MoneyText paise={amountMinor} />
  </section>;
}
