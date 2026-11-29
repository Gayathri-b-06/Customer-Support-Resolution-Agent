import { MoneyText } from "./MoneyText";
import { ShipmentChip } from "./ShipmentChip";
import { StatusChip } from "./StatusChip";
import { DateText } from "./DateText";
import { TICKET_STATUSES } from "./ticketStatuses";

type CardPayload = Record<string, unknown>;
const CARD_TYPES = new Set(["order_card", "order_picker", "refund_proposal", "upload_request", "status_card"]);
function text(payload: CardPayload, key: string): string | undefined {
  const value = payload[key];
  return typeof value === "string" ? value : undefined;
}
function money(payload: CardPayload, key: string): number | undefined {
  const value = payload[key];
  return typeof value === "number" ? value : undefined;
}

export function ChatCard({ cardType, payload, animate = false }: { cardType: string; payload: CardPayload; animate?: boolean }) {
  if (!CARD_TYPES.has(cardType)) {
    return <section className="chat-card" aria-label="Additional message details"><p>Additional details are unavailable.</p></section>;
  }
  const title = text(payload, "title");
  const name = text(payload, "product_name");
  const orderId = text(payload, "order_id");
  const statusText = text(payload, "status_text");
  const shipment = text(payload, "shipment_status");
  const carrier = text(payload, "carrier");
  const trackingReference = text(payload, "tracking_reference");
  const estimatedDelivery = text(payload, "estimated_delivery");
  const shippingLimitation = text(payload, "shipping_limitation");
  const rawTicketStatus = text(payload, "ticket_status");
  const ticketStatus = TICKET_STATUSES.find((status) => status === rawTicketStatus);
  const amount = money(payload, "amount_minor");
  const orders = Array.isArray(payload.orders) ? payload.orders.filter((item): item is Record<string, unknown> => typeof item === "object" && item !== null) : [];
  const requiredKind = text(payload, "required_kind");
  const maxSize = money(payload, "max_size_bytes");
  const allowedTypes = Array.isArray(payload.allowed_types) ? payload.allowed_types.filter((item): item is string => typeof item === "string") : [];
  return <section className={`chat-card${animate ? " chat-card--arriving" : ""}`} aria-label={title ?? cardType}>
    {title && <h3>{title}</h3>}
    {name && <p>{name}</p>}
    {orderId && <p className="chat-card-id">{orderId}</p>}
    {amount !== undefined && <MoneyText paise={amount} />}
    {orders.length > 0 && <ul>{orders.map((item, index) => <li key={`${text(item, "order_id") ?? "order"}-${index}`}>
      {text(item, "product_name") && <span>{text(item, "product_name")} · </span>}
      {text(item, "order_id") && <span>{text(item, "order_id")}</span>}
      {money(item, "amount_minor") !== undefined && <MoneyText paise={money(item, "amount_minor")} />}
    </li>)}</ul>}
    {shipment && <ShipmentChip status={shipment} />}
    {carrier && <p>{carrier}</p>}
    {trackingReference && <p>{trackingReference}</p>}
    {estimatedDelivery && <DateText value={estimatedDelivery} />}
    {shippingLimitation && <p>{shippingLimitation}</p>}
    {ticketStatus && <StatusChip status={ticketStatus} />}
    {statusText && <p>{statusText}</p>}
    {requiredKind && <p>{requiredKind}</p>}
    {maxSize !== undefined && <p>{allowedTypes.join(", ")} · {maxSize} bytes</p>}
  </section>;
}
