import type { ComplaintCategory, MessageResponse, TicketDetailResponse } from "../../../api/generated";
import { Card } from "../../../components/Card";
import { MoneyText } from "../../../components/MoneyText";
import { StatusChip } from "../../../components/StatusChip";
import { getSavedRefundConfirmation, savedProposalAmount } from "./refundResolutionData";

export function RefundResolution({
  ticket,
  messages,
}: {
  ticket: TicketDetailResponse;
  messages: readonly MessageResponse[];
}) {
  const confirmation = getSavedRefundConfirmation(ticket, messages);
  if (!confirmation) return null;

  const amountMinor = savedProposalAmount(messages);
  const shouldDrawCheckmark = ticket.status === "resolved"
    && (ticket.category === "refund_request" || ticket.category === "damaged_item");
  return <section className="refund-resolution" aria-labelledby="refund-resolution-title">
    {shouldDrawCheckmark && <svg className="refund-resolution-check refund-resolution-check--draw" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="m5 12.5 4.5 4.5L19 7" pathLength="100" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>}
    <h2 id="refund-resolution-title">Refund completed</h2>
    <p className="refund-resolution-message">{confirmation.body}</p>
    <Card title="Ticket summary">
      <dl className="customer-detail-list">
        <div><dt>Ticket</dt><dd>{ticket.display_id}</dd></div>
        <div><dt>Category</dt><dd>{CATEGORY_LABELS[ticket.category]}</dd></div>
        {amountMinor !== undefined && <div><dt>Refund amount</dt><dd><MoneyText paise={amountMinor} /></dd></div>}
        <div><dt>Status</dt><dd><StatusChip status={ticket.status} /></dd></div>
      </dl>
    </Card>
  </section>;
}

const CATEGORY_LABELS: Record<ComplaintCategory, string> = {
  order_status: "Order status",
  refund_request: "Refund request",
  damaged_item: "Damaged item",
};
