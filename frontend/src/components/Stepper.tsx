import type { TicketStatus } from "../api/generated";

const STEPS = ["Received", "Investigating", "Review", "Processing", "Resolved"] as const;
const STEP_INDEX: Partial<Record<TicketStatus, number>> = {
  received: 0,
  investigating: 1,
  needs_information: 1,
  waiting: 1,
  awaiting_review: 2,
  being_checked: 3,
  processing: 3,
  resolved: 4,
};
const BRANCH_LABEL: Partial<Record<TicketStatus, string>> = {
  escalated: "Escalated",
  not_approved: "Not approved",
  not_eligible: "Not eligible",
  failed: "Needs follow-up",
};

export function Stepper({ status, statusText }: { status: TicketStatus; statusText: string | null }) {
  const branch = BRANCH_LABEL[status];
  if (branch) return <section className="ticket-branch" aria-label={branch}>
    <strong>{branch}</strong>{statusText && <p>{statusText}</p>}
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
