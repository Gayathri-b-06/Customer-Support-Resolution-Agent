import { MoneyText } from "./MoneyText";
import { ShipmentChip } from "./ShipmentChip";
import { StatusChip } from "./StatusChip";
import { TICKET_STATUSES } from "./ticketStatuses";

type CardPayload = Record<string, unknown>;
function text(payload: CardPayload, key: string): string | undefined {
  const value = payload[key];
  return typeof value === "string" ? value : undefined;
}
function money(payload: CardPayload, key: string): number | undefined {
  const value = payload[key];
  return typeof value === "number" ? value : undefined;
}

export function ChatCard({ cardType, payload, animate = false }: { cardType: string; payload: CardPayload; animate?: boolean }) {
  const title = text(payload, "title");
  const name = text(payload, "product_name");
  const orderId = text(payload, "order_id");
  const statusText = text(payload, "status_text");
  const shipment = text(payload, "shipment_status");
  const rawTicketStatus = text(payload, "ticket_status");
  const ticketStatus = TICKET_STATUSES.find((status) => status === rawTicketStatus);
  const amount = money(payload, "amount_minor");
  return <section className={`chat-card${animate ? " chat-card--arriving" : ""}`} aria-label={title ?? cardType}>
    {title && <h3>{title}</h3>}
    {name && <p>{name}</p>}
    {orderId && <p className="chat-card-id">{orderId}</p>}
    {amount !== undefined && <MoneyText paise={amount} />}
    {shipment && <ShipmentChip status={shipment} />}
    {ticketStatus && <StatusChip status={ticketStatus} />}
    {statusText && <p>{statusText}</p>}
  </section>;
}
