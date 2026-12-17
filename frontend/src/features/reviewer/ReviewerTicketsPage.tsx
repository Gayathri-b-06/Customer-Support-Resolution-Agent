import { useEffect, useMemo, useState } from "react";
import { ApiError } from "../../api/client";
import type { ComplaintCategory, ListReviewerTicketsData, ReviewerTicketItem, TicketStatus } from "../../api/generated";
import { useReviewerTickets } from "../../api/hooks";
import { DateText } from "../../components/DateText";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { Skeleton } from "../../components/Skeleton";
import { StatusChip } from "../../components/StatusChip";
import { TICKET_STATUSES } from "../../components/ticketStatuses";
import { TICKET_STATUS_LABELS } from "../../components/ticketStatusLabels";
import "./reviewerScreens.css";

const PAGE_SIZE = 25;
const CATEGORIES = ["order_status", "refund_request", "damaged_item"] as const satisfies readonly ComplaintCategory[];
type UnmappedCategory = Exclude<ComplaintCategory, (typeof CATEGORIES)[number]>;
const allSchemaCategoriesAreListed: UnmappedCategory extends never ? true : never = true;
void allSchemaCategoriesAreListed;
const CATEGORY_LABELS: Record<ComplaintCategory, string> = {
  order_status: "Order status",
  refund_request: "Refund request",
  damaged_item: "Damaged item",
};

type Filters = Pick<NonNullable<ListReviewerTicketsData["query"]>, "status" | "category">;

function isNeutralDenial(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}

function ResultTable({ items }: { items: ReviewerTicketItem[] }) {
  return <div className="reviewer-tickets-table-wrap">
    <table className="data-table reviewer-tickets-table" aria-label="All tickets">
      <thead><tr>
        <th scope="col">Ticket</th><th scope="col">Category</th><th scope="col">Order</th>
        <th scope="col">Customer</th><th scope="col">Status</th><th scope="col">Updated</th>
      </tr></thead>
      <tbody>{items.map((ticket) => <tr key={ticket.display_id}>
        <td data-label="Ticket">{ticket.display_id}</td>
        <td data-label="Category">{CATEGORY_LABELS[ticket.category]}</td>
        <td data-label="Order">{ticket.order_display_id}</td>
        <td data-label="Customer">{ticket.customer_name}</td>
        <td data-label="Status"><StatusChip status={ticket.status} /></td>
        <td data-label="Updated"><DateText value={ticket.updated_at} /></td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function ReviewerTicketsPage() {
  const [filters, setFilters] = useState<Filters>({});
  const [offset, setOffset] = useState(0);
  const query = useMemo(() => ({ ...filters, limit: PAGE_SIZE, offset }), [filters, offset]);
  const result = useReviewerTickets(query);
  const total = result.data?.total ?? 0;
  const pageOffset = result.data?.offset ?? offset;
  const pageSize = result.data?.limit ?? PAGE_SIZE;
  const start = total === 0 ? 0 : Math.min(pageOffset, total) + 1;
  const end = total === 0 ? 0 : Math.min(pageOffset + pageSize, total);
  const countAnnouncement = total === 0
    ? "No tickets found."
    : `Showing ${start} to ${end} of ${total} tickets.`;
  const neutralDenial = isNeutralDenial(result.error);

  useEffect(() => {
    if (result.data === undefined || result.data.total === 0 || offset < result.data.total) return;
    const lastOffset = Math.floor((result.data.total - 1) / PAGE_SIZE) * PAGE_SIZE;
    if (lastOffset !== offset) setOffset(lastOffset);
  }, [offset, result.data]);

  function changeFilter<K extends keyof Filters>(key: K, value: Filters[K]) {
    if (filters[key] === value) return;
    setFilters((current) => ({ ...current, [key]: value }));
    setOffset(0);
  }

  if (result.isPending) return <section className="reviewer-tickets" aria-labelledby="reviewer-tickets-title"><h1 id="reviewer-tickets-title">All Tickets</h1><Skeleton lines={6} label="Loading all tickets" /></section>;
  if (neutralDenial) return <section className="reviewer-tickets"><EmptyState title="We couldn’t find that" detail="This page is unavailable." /></section>;
  if (result.isError) return <section className="reviewer-tickets"><ErrorPanel onRetry={() => void result.refetch()} /></section>;
  if (result.data === undefined || result.data.total === 0) {
    return <section className="reviewer-tickets">
      <header><h1>All Tickets</h1><p>Browse customer tickets.</p></header>
      <FilterControls filters={filters} onChange={changeFilter} />
      <p className="visually-hidden" aria-live="polite" aria-atomic="true">No tickets found.</p>
      <EmptyState title="No tickets found" detail="There are no tickets matching these filters." />
    </section>;
  }

  if (offset >= result.data.total) {
    return <section className="reviewer-tickets" aria-labelledby="reviewer-tickets-correcting-title">
      <h1 id="reviewer-tickets-correcting-title">All Tickets</h1>
      <Skeleton lines={4} label="Loading the last available ticket page" />
    </section>;
  }

  const previousDisabled = pageOffset <= 0;
  const nextDisabled = pageOffset + pageSize >= total;
  return <section className="reviewer-tickets">
    <header><h1>All Tickets</h1><p>Browse customer tickets, including order-status tickets.</p></header>
    <FilterControls filters={filters} onChange={changeFilter} />
    <p className="visually-hidden" aria-live="polite" aria-atomic="true">{countAnnouncement}</p>
    <p className="reviewer-tickets-range">{countAnnouncement}</p>
    <ResultTable items={result.data.items} />
    <nav className="reviewer-tickets-pagination" aria-label="Ticket pages">
      <div>
        <button type="button" className="button button--secondary" disabled={previousDisabled} onClick={() => setOffset(Math.max(0, pageOffset - pageSize))}>Previous</button>
        {previousDisabled && <span className="reviewer-muted">You are on the first page.</span>}
      </div>
      <div>
        <button type="button" className="button button--secondary" disabled={nextDisabled} onClick={() => setOffset(pageOffset + pageSize)}>Next</button>
        {nextDisabled && <span className="reviewer-muted">You are on the last page.</span>}
      </div>
    </nav>
  </section>;
}

function FilterControls({ filters, onChange }: { filters: Filters; onChange: <K extends keyof Filters>(key: K, value: Filters[K]) => void }) {
  return <div className="reviewer-tickets-filters">
    <label>Status
      <select aria-label="Filter by status" value={filters.status ?? ""} onChange={(event) => onChange("status", (event.target.value || undefined) as TicketStatus | undefined)}>
        <option value="">All statuses</option>
        {TICKET_STATUSES.map((status) => <option key={status} value={status}>{TICKET_STATUS_LABELS[status]}</option>)}
      </select>
    </label>
    <label>Category
      <select aria-label="Filter by category" value={filters.category ?? ""} onChange={(event) => onChange("category", (event.target.value || undefined) as ComplaintCategory | undefined)}>
        <option value="">All categories</option>
        {CATEGORIES.map((category) => <option key={category} value={category}>{CATEGORY_LABELS[category]}</option>)}
      </select>
    </label>
  </div>;
}
