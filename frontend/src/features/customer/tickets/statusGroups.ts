import type { TicketStatus } from "../../../api/generated";

export const TICKET_STATUS_GROUPS = {
  open: [
    "received",
    "investigating",
    "needs_information",
    "awaiting_review",
    "processing",
    "being_checked",
    "waiting",
  ],
  awaitingReview: ["awaiting_review"],
  resolved: ["resolved"],
} as const satisfies Record<string, readonly TicketStatus[]>;
