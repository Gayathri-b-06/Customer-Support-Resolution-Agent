import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReviewerTicketItem, ReviewerTicketListResponse, TicketStatus } from "../../api/generated";
import { ApiError } from "../../api/client";
import { useReviewerTickets } from "../../api/hooks";
import { TICKET_STATUS_LABELS } from "../../components/ticketStatusLabels";
import { TICKET_STATUSES } from "../../components/ticketStatuses";
import { ReviewerTicketsPage } from "./ReviewerTicketsPage";

vi.mock("../../api/hooks", () => ({ useReviewerTickets: vi.fn() }));

const statuses: TicketStatus[] = [
  "received", "investigating", "needs_information", "awaiting_review", "processing",
  "being_checked", "resolved", "not_approved", "not_eligible", "waiting", "escalated", "failed",
];

function item(index: number, status: TicketStatus = "received"): ReviewerTicketItem {
  return {
    category: "order_status",
    customer_name: `<b>Customer ${index}</b>`,
    display_id: `TKT-${index}`,
    order_display_id: `ORD-${index}`,
    status,
    updated_at: "2026-12-01T00:00:00Z",
  };
}

function result(overrides: Record<string, unknown> = {}) {
  return {
    data: { items: [], limit: 25, offset: 0, total: 0 } as ReviewerTicketListResponse,
    error: null,
    isError: false,
    isPending: false,
    refetch: vi.fn(),
    ...overrides,
  } as unknown as ReturnType<typeof useReviewerTickets>;
}

function renderPage() {
  return render(<MemoryRouter><ReviewerTicketsPage /></MemoryRouter>);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useReviewerTickets).mockReturnValue(result());
});
afterEach(() => vi.useRealTimers());

describe("ReviewerTicketsPage", () => {
  it("renders all twelve generated ticket statuses through the shared StatusChip", () => {
    const items = statuses.map((status, index) => item(index, status));
    vi.mocked(useReviewerTickets).mockReturnValue(result({ data: { items, limit: 25, offset: 0, total: items.length } }));

    renderPage();

    const table = screen.getByRole("table", { name: "All tickets" });
    expect(within(table).getAllByRole("row")).toHaveLength(13);
    for (const status of statuses) {
      expect(within(table).getByText(TICKET_STATUS_LABELS[status])).toBeVisible();
    }
    for (const chip of table.querySelectorAll(".status-chip")) {
      expect(chip.querySelector("svg")).toBeInTheDocument();
      expect(chip.textContent).not.toBe("");
    }
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByText("You are on the first page.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    expect(screen.getByText("You are on the last page.")).toBeVisible();
    expect(within(table).getByText("<b>Customer 0</b>")).toBeVisible();
  });

  it("uses generated enum options with All omitted from the API query", () => {
    renderPage();
    const query = vi.mocked(useReviewerTickets).mock.calls.at(-1)?.[0];
    expect(query?.status).toBeUndefined();
    expect(query?.category).toBeUndefined();
    expect(screen.getByRole("option", { name: "All statuses" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "All categories" })).toBeInTheDocument();
    expect(screen.getAllByRole("option")).toHaveLength(17);
    expect(within(screen.getByRole("combobox", { name: "Filter by status" })).getAllByRole("option").map((option) => (option as HTMLOptionElement).value)).toEqual(["", ...TICKET_STATUSES]);
    expect(within(screen.getByRole("combobox", { name: "Filter by category" })).getAllByRole("option").map((option) => (option as HTMLOptionElement).value)).toEqual(["", "order_status", "refund_request", "damaged_item"]);
  });

  it("renders a semantic read-only table and one live count region", () => {
    const rows = [item(1)];
    vi.mocked(useReviewerTickets).mockReturnValue(result({ data: { items: rows, limit: 25, offset: 0, total: 1 } }));
    const { container } = renderPage();
    const table = screen.getByRole("table", { name: "All tickets" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "Ticket", "Category", "Order", "Customer", "Status", "Updated",
    ]);
    expect(within(table).getByText("<b>Customer 1</b>")).toBeVisible();
    expect(within(table).getByText("Dec 1, 2026, 5:30 AM")).toBeVisible();
    expect(table.querySelectorAll("a,button")).toHaveLength(0);
    expect(container.querySelectorAll('[aria-live="polite"]')).toHaveLength(1);
    expect(container.querySelector('[aria-live="polite"]')).toHaveTextContent("Showing 1 to 1 of 1 tickets.");
  });

  it("shows the delayed skeleton while the query is pending", () => {
    vi.useFakeTimers();
    vi.mocked(useReviewerTickets).mockReturnValue(result({ data: undefined, isPending: true }));
    renderPage();
    expect(screen.queryByRole("status", { name: "Loading all tickets" })).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByRole("status", { name: "Loading all tickets" })).toBeVisible();
  });

  it("resets offset when a filter changes, but keeps it when unchanged", () => {
    vi.mocked(useReviewerTickets).mockImplementation((query) => result({
      data: { items: [item(query.offset ?? 0)], limit: 25, offset: query.offset ?? 0, total: 80 },
    }));
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(vi.mocked(useReviewerTickets).mock.calls.at(-1)?.[0].offset).toBe(25);
    fireEvent.change(screen.getByRole("combobox", { name: "Filter by status" }), { target: { value: "received" } });
    expect(vi.mocked(useReviewerTickets).mock.calls.at(-1)?.[0].offset).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Filter by status" }), { target: { value: "received" } });
    expect(vi.mocked(useReviewerTickets).mock.calls.at(-1)?.[0].offset).toBe(25);
  });

  it("uses API total for page bounds and renders zero total as an empty state", () => {
    vi.mocked(useReviewerTickets).mockReturnValue(result({ data: { items: [item(1)], limit: 25, offset: 25, total: 31 } }));
    const view = renderPage();
    expect(screen.getAllByText("Showing 26 to 31 of 31 tickets.")).toHaveLength(2);
    expect(screen.getByText("You are on the last page.")).toBeVisible();
    view.rerender(<MemoryRouter><ReviewerTicketsPage /></MemoryRouter>);
    vi.mocked(useReviewerTickets).mockReturnValue(result({ data: { items: [], limit: 25, offset: 0, total: 0 } }));
    view.rerender(<MemoryRouter><ReviewerTicketsPage /></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "No tickets found" })).toBeVisible();
    expect(screen.queryByText(/Showing 1 to 0 of 0/)).not.toBeInTheDocument();
  });

  it("steps back to the last valid offset when a refetch reduces total", async () => {
    let total = 80;
    vi.mocked(useReviewerTickets).mockImplementation((query) => result({
      data: { items: [item(1)], limit: 25, offset: query.offset ?? 0, total },
    }));
    const view = renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(vi.mocked(useReviewerTickets).mock.calls.at(-1)?.[0].offset).toBe(50);
    total = 30;
    view.rerender(<MemoryRouter><ReviewerTicketsPage /></MemoryRouter>);
    await waitFor(() => expect(vi.mocked(useReviewerTickets).mock.calls.at(-1)?.[0].offset).toBe(25));
  });

  it.each([403, 404])( "uses the neutral screen for %s", (status) => {
    vi.mocked(useReviewerTickets).mockReturnValue(result({ error: new ApiError("NOT_FOUND", "Not available", status), isError: true }));
    renderPage();
    expect(screen.getByRole("heading", { name: "We couldn’t find that" })).toBeVisible();
  });

  it("offers retry for other failures", () => {
    const refetch = vi.fn();
    vi.mocked(useReviewerTickets).mockReturnValue(result({ error: new ApiError("SERVICE_UNAVAILABLE", "Unavailable", 503), isError: true, refetch }));
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });
});
