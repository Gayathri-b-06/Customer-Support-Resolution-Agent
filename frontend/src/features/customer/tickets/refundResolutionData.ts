import type { MessageResponse, TicketDetailResponse } from "../../../api/generated";

export function latestNotEligibleStatusText(
  messages: readonly MessageResponse[],
): string | undefined {
  for (const message of [...messages].reverse()) {
    if (message.sender_role !== "agent" || message.card_type !== "status_card" || !isRecord(message.card_payload)) continue;
    if (message.card_payload.ticket_status !== "not_eligible") continue;
    const statusText = message.card_payload.status_text;
    if (typeof statusText === "string" && statusText.length > 0) return statusText;
  }
  return undefined;
}

export function getSavedRefundConfirmation(
  ticket: TicketDetailResponse,
  messages: readonly MessageResponse[],
): MessageResponse | undefined {
  if (ticket.status !== "resolved" || ticket.status_text === null) return undefined;
  return messages.find((message) =>
    message.sender_role === "system"
    && message.card_type === null
    && message.card_payload === null
    && message.body === ticket.status_text,
  );
}

export function savedProposalAmount(messages: readonly MessageResponse[]): number | undefined {
  for (const message of [...messages].reverse()) {
    if (message.sender_role !== "agent" || message.card_type !== "refund_proposal" || !isRecord(message.card_payload)) continue;
    const amountMinor = message.card_payload.amount_minor;
    if (typeof amountMinor === "number" && Number.isSafeInteger(amountMinor) && amountMinor >= 0) {
      return amountMinor;
    }
  }
  return undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
