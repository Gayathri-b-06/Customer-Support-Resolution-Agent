import {
  AlertTriangle,
  Check,
  Clock3,
  Info,
  Inbox,
  LoaderCircle,
  MessageCircle,
  Search,
  Users,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { TicketStatus } from "../api/generated";
import { TICKET_STATUSES } from "./ticketStatuses";

type StatusStyle = { label: string; tone: string; icon: LucideIcon };

type UnmappedSchemaStatus = Exclude<TicketStatus, (typeof TICKET_STATUSES)[number]>;
const allSchemaStatusesAreListed: UnmappedSchemaStatus extends never ? true : never = true;
void allSchemaStatusesAreListed;

const STATUS_STYLE = {
  received: { label: "Received", tone: "neutral", icon: Inbox },
  investigating: { label: "Investigating", tone: "info", icon: Search },
  needs_information: { label: "Needs information", tone: "warning", icon: MessageCircle },
  awaiting_review: { label: "Awaiting review", tone: "warning", icon: Clock3 },
  processing: { label: "Processing", tone: "info", icon: LoaderCircle },
  being_checked: { label: "Being checked", tone: "warning", icon: Clock3 },
  resolved: { label: "Resolved", tone: "success", icon: Check },
  not_approved: { label: "Not approved", tone: "danger", icon: X },
  not_eligible: { label: "Not eligible", tone: "neutral", icon: Info },
  waiting: { label: "Waiting on return", tone: "neutral", icon: Clock3 },
  escalated: { label: "Escalated", tone: "plum", icon: Users },
  failed: { label: "Needs follow-up", tone: "danger", icon: AlertTriangle },
} satisfies Record<TicketStatus, StatusStyle>;

export function StatusChip({ status, animationTrigger = 0 }: { status: TicketStatus; animationTrigger?: number }) {
  const { label, tone, icon: Icon } = STATUS_STYLE[status];
  return <span className={`status-chip status-chip--${tone}${animationTrigger > 0 ? " status-chip--pulse" : ""}`}>
    <Icon size={14} aria-hidden="true" />
    <span key={animationTrigger}>{label}</span>
  </span>;
}
