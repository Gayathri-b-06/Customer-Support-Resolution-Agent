import type { ReviewMessage } from "../api/generated";
import { DateText } from "./DateText";

const SENDER_LABEL: Record<ReviewMessage["sender_role"], string> = {
  customer: "Customer",
  agent: "Support agent",
  system: "System",
};

export function ChatBubble({ message, arrivedAfterLoad = false }: { message: ReviewMessage; arrivedAfterLoad?: boolean }) {
  return <article className={`chat-bubble chat-bubble--${message.sender_role}${arrivedAfterLoad ? " chat-bubble--arriving" : ""}`} aria-label={`${SENDER_LABEL[message.sender_role]} message`}>
    <p>{message.body}</p>
    <DateText value={message.created_at} />
  </article>;
}
