import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { ReviewerQueueItem, ReviewerQueueResponse } from "../../api/generated";
import { useReviewerQueue } from "../../api/hooks";
import { DateText } from "../../components/DateText";
import { DataTable, type DataColumn } from "../../components/DataTable";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { MoneyText } from "../../components/MoneyText";
import { Pagination } from "../../components/Pagination";
import { Skeleton } from "../../components/Skeleton";
import { StatusChip } from "../../components/StatusChip";
import { TICKET_STATUS_LABELS } from "../../components/ticketStatusLabels";
import { Tabs, type TabItem } from "../../components/Tabs";
import "./reviewerScreens.css";

const PAGE_SIZE = 20;
const TAB_IDS = ["pending", "in_progress", "completed", "rejected"] as const;
type QueueTab = (typeof TAB_IDS)[number];

const TAB_LABELS: Record<QueueTab, string> = {
  pending: "Pending",
  in_progress: "In progress",
  completed: "Completed",
  rejected: "Rejected",
};

const CATEGORY_LABELS: Record<ReviewerQueueItem["category"], string> = {
  order_status: "Order status",
  refund_request: "Refund request",
  damaged_item: "Damaged item",
};

function isQueueTab(value: string | null): value is QueueTab {
  return value !== null && TAB_IDS.some((tab) => tab === value);
}

function useQueueTabData(tab: QueueTab, active: boolean, page: number) {
  const query = active
    ? { limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }
    : { limit: 1, offset: 0 };
  return useReviewerQueue(tab, query);
}

function QueueRows({ response }: { response: ReviewerQueueResponse }) {
  const columns = useMemo<readonly DataColumn<ReviewerQueueItem>[]>(() => [
    {
      key: "ticket",
      header: "Ticket",
      render: (item) => <Link className="reviewer-queue-link" to={`/reviewer/${item.item_type === "approval" ? item.id : item.ticket_id}`}>{item.ticket_id}</Link>,
    },
    {
      key: "category",
      header: "Category and order",
      render: (item) => <span>{CATEGORY_LABELS[item.category]} · {item.order_id}</span>,
    },
    {
      key: "amount",
      header: "Amount",
      render: (item) => item.amount_minor === null
        ? <span>—</span>
        : <span>{item.currency ?? "INR"} <MoneyText paise={item.amount_minor} /></span>,
    },
    {
      key: "submitted",
      header: "Submitted",
      render: (item) => <DateText value={item.created_at} />,
    },
    {
      key: "status",
      header: "Status and flags",
      render: (item) => <span className="reviewer-queue-badges">
        <StatusChip status={item.ticket_status} />
        {item.flags.map((flag) => <span className="reviewer-queue-flag" key={`${flag.code}-${flag.reason_code ?? ""}`}>
          {flag.code}{flag.reason_code ? ` · ${flag.reason_code}` : ""}
        </span>)}
      </span>,
    },
    {
      key: "action",
      header: "Action",
      render: (item) => <Link className="reviewer-queue-action" to={`/reviewer/${item.item_type === "approval" ? item.id : item.ticket_id}`}>Review</Link>,
    },
  ], []);

  if (response.items.length === 0) {
    return <EmptyState title="No items in this tab" detail="There are no review items to show right now." />;
  }
  return <DataTable columns={columns} rows={response.items} rowKey={(item) => `${item.item_type}-${item.id}`} />;
}

export function ReviewerQueuePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedTab = searchParams.get("tab");
  const selectedTab: QueueTab = isQueueTab(requestedTab) ? requestedTab : "pending";
  const [page, setPage] = useState(1);
  const pending = useQueueTabData("pending", selectedTab === "pending", page);
  const inProgress = useQueueTabData("in_progress", selectedTab === "in_progress", page);
  const completed = useQueueTabData("completed", selectedTab === "completed", page);
  const rejected = useQueueTabData("rejected", selectedTab === "rejected", page);
  const queryByTab = { pending, in_progress: inProgress, completed, rejected } satisfies Record<QueueTab, ReturnType<typeof useReviewerQueue>>;
  const selectedQuery = queryByTab[selectedTab];
  const queries = Object.values(queryByTab);
  const previousStatuses = useRef(new Map<string, ReviewerQueueItem["ticket_status"]>());
  const [statusAnnouncement, setStatusAnnouncement] = useState("");

  const selectTab = (value: string) => {
    if (!isQueueTab(value)) return;
    setPage(1);
    setSearchParams((current) => {
      current.set("tab", value);
      return current;
    }, { replace: true });
  };
  const retry = () => { for (const query of queries) void query.refetch(); };
  const responses = queries.map((query) => query.data).filter((data): data is ReviewerQueueResponse => data !== undefined);

  useEffect(() => {
    const currentStatuses = new Map(previousStatuses.current);
    const changes: string[] = [];
    for (const response of [pending.data, inProgress.data, completed.data, rejected.data]) {
      if (response === undefined) continue;
      for (const item of response.items) {
        const previousStatus = previousStatuses.current.get(item.ticket_id);
        if (previousStatus !== undefined && previousStatus !== item.ticket_status) {
          changes.push(`${item.ticket_id} status changed to ${TICKET_STATUS_LABELS[item.ticket_status]}.`);
        }
        currentStatuses.set(item.ticket_id, item.ticket_status);
      }
    }
    previousStatuses.current = currentStatuses;
    if (changes.length > 0) setStatusAnnouncement(changes.join(" "));
  }, [pending.data, inProgress.data, completed.data, rejected.data]);

  if (queries.some((query) => query.isPending)) {
    return <section className="reviewer-queue" aria-labelledby="reviewer-queue-title">
      <h1 id="reviewer-queue-title">Review queue</h1>
      <Skeleton lines={5} label="Loading review queue" />
    </section>;
  }
  if (queries.some((query) => query.error)) return <ErrorPanel onRetry={retry} />;
  if (responses.length !== TAB_IDS.length || selectedQuery.data === undefined) return <ErrorPanel onRetry={retry} />;

  const countByTab = {
    pending: pending.data?.total ?? 0,
    in_progress: inProgress.data?.total ?? 0,
    completed: completed.data?.total ?? 0,
    rejected: rejected.data?.total ?? 0,
  } satisfies Record<QueueTab, number>;
  const totalPages = Math.max(1, Math.ceil(selectedQuery.data.total / PAGE_SIZE));
  const tabs: TabItem[] = TAB_IDS.map((id) => ({
    id,
    label: TAB_LABELS[id],
    count: countByTab[id],
    content: <QueueRows response={selectedQuery.data!} />,
  }));

  return <section className="reviewer-queue" aria-labelledby="reviewer-queue-title">
    <p className="visually-hidden" role="status" aria-live="polite" aria-atomic="true" aria-label="Queue status changes">{statusAnnouncement}</p>
    <header className="reviewer-queue-header">
      <div>
        <h1 id="reviewer-queue-title">Review queue</h1>
        <p>Review pending approvals and escalated tickets.</p>
      </div>
    </header>
    <Tabs tabs={tabs} label="Review queue tabs" selectedId={selectedTab} onSelect={selectTab} />
    {selectedQuery.data.total > PAGE_SIZE && <Pagination page={page} totalPages={totalPages} onPageChange={setPage} />}
  </section>;
}
