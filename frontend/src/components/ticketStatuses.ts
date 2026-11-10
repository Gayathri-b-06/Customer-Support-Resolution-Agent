import type { TicketStatus } from "../api/generated";

export const TICKET_STATUSES = [
  "received", "investigating", "needs_information", "awaiting_review", "processing",
  "being_checked", "resolved", "not_approved", "not_eligible", "waiting", "escalated", "failed",
] as const satisfies readonly TicketStatus[];

type UnmappedSchemaStatus = Exclude<TicketStatus, (typeof TICKET_STATUSES)[number]>;
const allSchemaStatusesAreListed: UnmappedSchemaStatus extends never ? true : never = true;
void allSchemaStatusesAreListed;
