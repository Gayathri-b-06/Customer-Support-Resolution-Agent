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
import { TICKET_STATUS_LABELS } from "./ticketStatusLabels";

type StatusStyle = { label: string; tone: string; icon: LucideIcon };

type UnmappedSchemaStatus = Exclude<TicketStatus, (typeof TICKET_STATUSES)[number]>;
const allSchemaStatusesAreListed: UnmappedSchemaStatus extends never ? true : never = true;
void allSchemaStatusesAreListed;

const STATUS_STYLE = {
  received: { label: TICKET_STATUS_LABELS.received, tone: "neutral", icon: Inbox },
  investigating: { label: TICKET_STATUS_LABELS.investigating, tone: "info", icon: Search },
  needs_information: { label: TICKET_STATUS_LABELS.needs_information, tone: "warning", icon: MessageCircle },
  awaiting_review: { label: TICKET_STATUS_LABELS.awaiting_review, tone: "warning", icon: Clock3 },
  processing: { label: TICKET_STATUS_LABELS.processing, tone: "info", icon: LoaderCircle },
  being_checked: { label: TICKET_STATUS_LABELS.being_checked, tone: "warning", icon: Clock3 },
  resolved: { label: TICKET_STATUS_LABELS.resolved, tone: "success", icon: Check },
  not_approved: { label: TICKET_STATUS_LABELS.not_approved, tone: "danger", icon: X },
  not_eligible: { label: TICKET_STATUS_LABELS.not_eligible, tone: "neutral", icon: Info },
  waiting: { label: TICKET_STATUS_LABELS.waiting, tone: "neutral", icon: Clock3 },
  escalated: { label: TICKET_STATUS_LABELS.escalated, tone: "plum", icon: Users },
  failed: { label: TICKET_STATUS_LABELS.failed, tone: "danger", icon: AlertTriangle },
} satisfies Record<TicketStatus, StatusStyle>;

export function StatusChip({ status, animationTrigger = 0 }: { status: TicketStatus; animationTrigger?: number }) {
  const { label, tone, icon: Icon } = STATUS_STYLE[status];
  return <span className={`status-chip status-chip--${tone}${animationTrigger > 0 ? " status-chip--pulse" : ""}`}>
    <Icon size={14} aria-hidden="true" />
    <span key={animationTrigger}>{label}</span>
  </span>;
}
