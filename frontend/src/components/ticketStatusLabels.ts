import type { TicketStatus } from "../api/generated";

export const TICKET_STATUS_LABELS = {
  received: "Received",
  investigating: "Investigating",
  needs_information: "Needs information",
  awaiting_review: "Awaiting review",
  processing: "Processing",
  being_checked: "Being checked",
  resolved: "Resolved",
  not_approved: "Not approved",
  not_eligible: "Not eligible",
  waiting: "Waiting on return",
  escalated: "Escalated",
  failed: "Needs follow-up",
} satisfies Record<TicketStatus, string>;
