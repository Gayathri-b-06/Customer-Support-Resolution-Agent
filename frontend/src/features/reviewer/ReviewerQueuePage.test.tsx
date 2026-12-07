import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReviewerQueueItem, ReviewerQueueResponse } from "../../api/generated";
import { useReviewerQueue } from "../../api/hooks";
import { ReviewerQueuePage } from "./ReviewerQueuePage";

vi.mock("../../api/hooks", () => ({ useReviewerQueue: vi.fn() }));

afterEach(() => vi.useRealTimers());

const row = (overrides: Partial<ReviewerQueueItem> = {}): ReviewerQueueItem => ({
  amount_minor: 12500000,
  approval_status: "pending",
  category: "refund_request",
  created_at: "2026-10-20T10:24:00+05:30",
  currency: "INR",
  expires_at: null,
  flags: [{ code: "Expired", reason_code: null }],
  id: "approval-1",
  item_type: "approval",
  order_id: "ORD-100",
  refund_status: null,
  summary: "Synthetic refund request",
  ticket_id: "TKT-100",
  ticket_status: "awaiting_review",
  ...overrides,
});

const responses: Record<ReviewerQueueResponse["tab"], ReviewerQueueResponse> = {
  pending: { items: [row()], limit: 20, offset: 0, tab: "pending", total: 41 },
  in_progress: { items: [row({ id: "approval-2", ticket_id: "TKT-200", approval_status: "approved", ticket_status: "processing", flags: [] })], limit: 1, offset: 0, tab: "in_progress", total: 18 },
  completed: { items: [], limit: 1, offset: 0, tab: "completed", total: 3 },
  rejected: { items: [], limit: 1, offset: 0, tab: "rejected", total: 7 },
};

function setQueueResults() {
  vi.mocked(useReviewerQueue).mockImplementation((tab) => ({
    data: responses[tab],
    error: null,
    isPending: false,
    refetch: vi.fn(),
  } as unknown as ReturnType<typeof useReviewerQueue>));
}

function renderQueue(path = "/reviewer?tab=pending") {
  return render(<MemoryRouter initialEntries={[path]}><ReviewerQueuePage /></MemoryRouter>);
}

describe("reviewer queue screen", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setQueueResults();
  });

  it("uses a full page for the selected tab and limit=1 totals for the other tabs", () => {
    renderQueue();
    const calls = vi.mocked(useReviewerQueue).mock.calls;
    expect(calls).toHaveLength(4);
    expect(calls).toContainEqual(["pending", { limit: 20, offset: 0 }]);
    expect(calls).toContainEqual(["in_progress", { limit: 1, offset: 0 }]);
    expect(calls).toContainEqual(["completed", { limit: 1, offset: 0 }]);
    expect(calls).toContainEqual(["rejected", { limit: 1, offset: 0 }]);
  });

  it("keeps the reviewer queue to one skeleton loop while loading and none after load", () => {
    vi.useFakeTimers();
    vi.mocked(useReviewerQueue).mockImplementation(() => ({
      data: undefined,
      error: null,
      isPending: true,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof useReviewerQueue>));
    const loading = renderQueue();
    act(() => { vi.advanceTimersByTime(300); });
    expect(loading.container.querySelectorAll(".content-skeleton")).toHaveLength(1);
    expect(loading.container.querySelectorAll(".customer-skeleton")).toHaveLength(0);
    loading.unmount();

    vi.useRealTimers();
    setQueueResults();
    const loaded = renderQueue();
    expect(loaded.container.querySelectorAll(".content-skeleton, .customer-skeleton")).toHaveLength(0);
  });

  it("shows the server totals unchanged and renders the selected queue row", () => {
    renderQueue();
    expect(screen.getByRole("tab", { name: "Pending, 41" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "In progress, 18" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Completed, 3" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Rejected, 7" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "TKT-100" })).toHaveAttribute("href", "/reviewer/approval-1");
    expect(screen.getByText("INR")).toBeInTheDocument();
    expect(screen.getByText("₹1,25,000")).toBeInTheDocument();
    expect(screen.getByText("Expired")).toBeInTheDocument();
  });

  it("renders workflow failure reason codes as plain reviewer text", () => {
    const pending = {
      ...responses.pending,
      items: [row({ flags: [
        { code: "Escalated", reason_code: "CONFIG_MISSING" },
        { code: "Escalated", reason_code: "LLM_TIMEOUT" },
        { code: "Escalated", reason_code: "EMBEDDING_UNAVAILABLE" },
        { code: "Escalated", reason_code: "WORKFLOW_EXECUTION_FAILED" },
      ] })],
    };
    vi.mocked(useReviewerQueue).mockImplementation((tab) => ({
      data: tab === "pending" ? pending : responses[tab],
      error: null,
      isPending: false,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof useReviewerQueue>));

    renderQueue();

    expect(screen.getByText("Escalated · CONFIG_MISSING")).toBeInTheDocument();
    expect(screen.getByText("Escalated · LLM_TIMEOUT")).toBeInTheDocument();
    expect(screen.getByText("Escalated · EMBEDDING_UNAVAILABLE")).toBeInTheDocument();
    expect(screen.getByText("Escalated · WORKFLOW_EXECUTION_FAILED")).toBeInTheDocument();
  });

  it("announces one queue status change across repeated refetch renders", async () => {
    let pendingStatus: ReviewerQueueItem["ticket_status"] = "awaiting_review";
    vi.mocked(useReviewerQueue).mockImplementation((tab) => ({
      data: tab === "pending"
        ? { ...responses.pending, items: [row({ ticket_status: pendingStatus })] }
        : responses[tab],
      error: null,
      isPending: false,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof useReviewerQueue>));
    const view = renderQueue();
    const liveRegion = screen.getByRole("status", { name: "Queue status changes" });
    expect(liveRegion).toBeEmptyDOMElement();
    const announcements: string[] = [];
    const observer = new MutationObserver(() => {
      const text = liveRegion.textContent?.trim() ?? "";
      if (text && announcements.at(-1) !== text) announcements.push(text);
    });
    observer.observe(liveRegion, { characterData: true, childList: true, subtree: true });

    pendingStatus = "processing";
    view.rerender(<MemoryRouter initialEntries={["/reviewer?tab=pending"]}><ReviewerQueuePage /></MemoryRouter>);
    await waitFor(() => expect(liveRegion).toHaveTextContent("TKT-100 status changed to Processing."));
    for (let attempt = 0; attempt < 2; attempt += 1) {
      view.rerender(<MemoryRouter initialEntries={["/reviewer?tab=pending"]}><ReviewerQueuePage /></MemoryRouter>);
    }
    await act(async () => { await Promise.resolve(); });
    observer.disconnect();

    expect(liveRegion).toHaveTextContent("TKT-100 status changed to Processing.");
    expect(announcements).toEqual(["TKT-100 status changed to Processing."]);
    expect(screen.getByRole("status", { name: "Queue status changes" })).toBe(liveRegion);
  });

  it("switches tabs and promotes the selected tab to a paginated query", () => {
    renderQueue();
    fireEvent.click(screen.getByRole("tab", { name: "In progress, 18" }));
    expect(screen.getByRole("link", { name: "TKT-200" })).toHaveAttribute("href", "/reviewer/approval-2");
    expect(vi.mocked(useReviewerQueue).mock.calls).toContainEqual(["in_progress", { limit: 20, offset: 0 }]);
  });

  it("keeps the queue content usable at a 360px viewport", () => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 360 });
    renderQueue();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("tablist", { name: "Review queue tabs" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review" })).toBeInTheDocument();
  });
});
