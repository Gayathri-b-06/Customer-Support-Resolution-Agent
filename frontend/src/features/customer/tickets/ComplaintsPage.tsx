import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { DataColumn } from "../../../components/DataTable";
import { Card } from "../../../components/Card";
import { DataTable } from "../../../components/DataTable";
import { DateText } from "../../../components/DateText";
import { EmptyState } from "../../../components/EmptyState";
import { Pagination } from "../../../components/Pagination";
import { StatusChip } from "../../../components/StatusChip";
import { Tabs } from "../../../components/Tabs";
import { useTickets } from "../../../api/hooks";
import { CustomerError, CustomerSkeleton, FocusableHeading } from "../customerScreenSupport";
import { useDelayedSkeleton } from "../customerScreenUtils";
import { TICKET_STATUS_GROUPS } from "./statusGroups";

const PAGE_SIZE = 20;
type ComplaintRow = NonNullable<ReturnType<typeof useTickets>["data"]>["items"][number];

export function ComplaintsPage() {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [selectedTab, setSelectedTab] = useState("all");
  const [page, setPage] = useState(1);
  const offset = (page - 1) * PAGE_SIZE;
  const all = useTickets({ limit: PAGE_SIZE, offset });
  const open = useTickets({ status: [...TICKET_STATUS_GROUPS.open], limit: PAGE_SIZE, offset });
  const awaiting = useTickets({ status: [...TICKET_STATUS_GROUPS.awaitingReview], limit: PAGE_SIZE, offset });
  const resolved = useTickets({ status: [...TICKET_STATUS_GROUPS.resolved], limit: PAGE_SIZE, offset });
  const queries = { all, open, awaiting, resolved };
  const activeQuery = queries[selectedTab as keyof typeof queries] ?? all;
  const showSkeleton = useDelayedSkeleton(Object.values(queries).some((query) => query.isPending));
  const failedQuery = Object.values(queries).find((query) => query.isError);
  useEffect(() => { headingRef.current?.focus(); }, []);

  if (showSkeleton) return <CustomerSkeleton label="Loading complaints" />;
  if (failedQuery) return <CustomerError retry={() => { for (const query of Object.values(queries)) void query.refetch(); }} />;
  if (!all.data || !open.data || !awaiting.data || !resolved.data) return null;
  if (!activeQuery.data) return null;

  const columns: readonly DataColumn<ComplaintRow>[] = [
    { key: "ticket", header: "Ticket ID", render: (ticket) => <Link className="customer-row-link" aria-label={`View saved conversation for ${ticket.display_id}`} to={`/complaints/${encodeURIComponent(ticket.display_id)}?view=history`}>{ticket.display_id}</Link> },
    { key: "category", header: "Category", render: (ticket) => CATEGORY_LABELS[ticket.category] },
    { key: "order", header: "Order ID", render: (ticket) => ticket.order_id },
    { key: "date", header: "Date", render: (ticket) => <DateText value={ticket.created_at} /> },
    { key: "summary", header: "Summary", render: (ticket) => ticket.summary ?? "" },
    { key: "status", header: "Status", render: (ticket) => <StatusChip status={ticket.status} /> },
  ];
  const panels = [
    { id: "all", label: "All", query: all },
    { id: "open", label: "Open", query: open },
    { id: "awaiting", label: "Awaiting review", query: awaiting },
    { id: "resolved", label: "Resolved", query: resolved },
  ];
  const totalPages = Math.max(1, Math.ceil((activeQuery.data?.total ?? 0) / PAGE_SIZE));
  const tabs = panels.map((panel) => ({
    id: panel.id,
    label: panel.label,
    count: panel.query.data?.total ?? 0,
    content: panel.query.data?.items.length ? (
      <>
        <DataTable columns={columns} rows={panel.query.data.items} rowKey={(ticket) => ticket.display_id} />
        <Pagination page={page} totalPages={Math.max(1, Math.ceil(panel.query.data.total / PAGE_SIZE))} onPageChange={setPage} />
      </>
    ) : <EmptyState title={`No ${panel.id === "all" ? "complaints" : panel.label.toLowerCase() + " complaints"} yet`} detail="Your support requests will appear here." />,
  }));

  return <div className="customer-page">
    <FocusableHeading headingRef={headingRef}>My complaints</FocusableHeading>
    <Card>
      <Tabs tabs={tabs} label="Complaint status" selectedId={selectedTab} onSelect={(id) => { setSelectedTab(id); setPage(1); }} />
      {totalPages > 1 && <p className="customer-page-subtitle">Showing page {page} of {totalPages}.</p>}
    </Card>
    <p className="visually-hidden" aria-live="polite">Complaint list updated.</p>
  </div>;
}

const CATEGORY_LABELS: Record<ComplaintRow["category"], string> = {
  order_status: "Order status",
  refund_request: "Refund request",
  damaged_item: "Damaged item",
};
