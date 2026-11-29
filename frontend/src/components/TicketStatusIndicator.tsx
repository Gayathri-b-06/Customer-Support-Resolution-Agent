import type { TicketStatus } from "../api/generated";
import { useTicketStatusTransition } from "../api/hooks";
import { StatusChip } from "./StatusChip";

export function TicketStatusIndicator({ ticketId, status, statusText }: {
  ticketId: string;
  status: TicketStatus;
  statusText: string | null;
}) {
  const transition = useTicketStatusTransition(ticketId, status, statusText);
  return <span className="ticket-status-indicator">
    <StatusChip status={status} animationTrigger={transition.animationTrigger} />
    <span className="visually-hidden" aria-live="polite" aria-atomic="true">{transition.announcement}</span>
  </span>;
}
