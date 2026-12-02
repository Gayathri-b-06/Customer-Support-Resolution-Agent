import type { TicketStatus } from "../api/generated";
import { StatusChip } from "./StatusChip";

const STEPS = ["Received", "Investigating", "Review", "Processing", "Resolved"] as const;
const STEP_INDEX: Partial<Record<TicketStatus, number>> = {
  received: 0,
  investigating: 1,
  awaiting_review: 2,
  processing: 3,
  resolved: 4,
};
const BRANCH_STATUSES: ReadonlySet<TicketStatus> = new Set([
  "needs_information",
  "waiting",
  "being_checked",
  "escalated",
  "not_approved",
  "not_eligible",
  "failed",
]);

export function Stepper({ status, statusText }: { status: TicketStatus; statusText: string | null }) {
  if (BRANCH_STATUSES.has(status)) return <section className="ticket-branch" aria-label="Ticket status update">
    <StatusChip status={status} />
    {statusText !== null && <p>{statusText}</p>}
  </section>;

  const currentIndex = STEP_INDEX[status] ?? 0;
  return <ol className="ticket-stepper" aria-label="Ticket progress">
    {STEPS.map((step, index) => <li key={step} aria-current={index === currentIndex ? "step" : undefined}
      className={index < currentIndex ? "ticket-step ticket-step--complete" : index === currentIndex ? "ticket-step ticket-step--active" : "ticket-step"}>
      <span className="ticket-step-marker" aria-hidden="true">{index < currentIndex ? "✓" : index + 1}</span>
      <span>{step}</span>
    </li>)}
  </ol>;
}
