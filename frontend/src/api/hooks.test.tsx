import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getRun, listApprovals, listRunEvents } from "./client";
import {
  POLL_INTERVAL_MS,
  queryKeys,
  runPollingInterval,
  ticketPollingInterval,
  useReviewerQueue,
  useReviewerTickets,
  usePolicies,
  usePolicyDetail,
  useRun,
  useRunEvents,
  useTicket,
  useTicketStatusTransition,
} from "./hooks";

const originalVisibilityDescriptor = Object.getOwnPropertyDescriptor(
  document,
  "visibilityState",
);

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  if (originalVisibilityDescriptor) {
    Object.defineProperty(document, "visibilityState", originalVisibilityDescriptor);
  }
});

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function makeWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children);
  };
}

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  });
}

function ticketResponse(status: "investigating" | "resolved") {
  return {
    category: "order_status",
    created_at: "2026-10-20T10:00:00Z",
    display_id: "TKT-102",
    evidence: [],
    order_id: "ORD102",
    status,
    status_text: status === "resolved" ? "Verified status delivered." : "We are checking.",
    summary: "Synthetic status test",
    updated_at: "2026-10-20T10:01:00Z",
  };
}

async function flushQueryUpdates() {
  await act(async () => {
    for (let index = 0; index < 10; index += 1) await Promise.resolve();
  });
}

async function advanceTime(milliseconds: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds);
  });
  await flushQueryUpdates();
}

function setDocumentVisibility(visibility: DocumentVisibilityState) {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    value: visibility,
  });
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("reviewer queue API and query hook", () => {
  it("loads reviewer ticket pages and preserves the server total", async () => {
    const response = { items: [], total: 73, limit: 25, offset: 50 };
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(response));
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = makeQueryClient();
    const query = { status: "received" as const, category: "order_status" as const, limit: 25, offset: 50 };

    const { result } = renderHook(() => useReviewerTickets(query), {
      wrapper: makeWrapper(queryClient),
    });

    await waitFor(() => expect(result.current.data).toEqual(response));
    expect(result.current.data?.total).toBe(73);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/reviewer/tickets?status=received&category=order_status&limit=25&offset=50",
      expect.objectContaining({ credentials: "same-origin" }),
    );
  });

  it("keys reviewer ticket pages by filters and offset", () => {
    const firstPage = queryKeys.reviewerTickets({
      status: "received",
      category: "order_status",
      limit: 25,
      offset: 0,
    });
    const nextPage = queryKeys.reviewerTickets({
      status: "received",
      category: "order_status",
      limit: 25,
      offset: 25,
    });
    const otherFilter = queryKeys.reviewerTickets({
      status: "resolved",
      category: "order_status",
      limit: 25,
      offset: 0,
    });

    expect(firstPage).not.toEqual(nextPage);
    expect(firstPage).not.toEqual(otherFilter);
  });

  it.each(["pending", "in_progress", "completed", "rejected"] as const)(
    "requests the %s tab with same-origin credentials",
    async (tab) => {
      const fetchMock = vi.fn().mockResolvedValue(
        jsonResponse({ items: [], limit: 20, offset: 0, tab, total: 7 }),
      );
      vi.stubGlobal("fetch", fetchMock);

      await listApprovals({ tab, limit: 20, offset: 0 });

      expect(fetchMock).toHaveBeenCalledWith(
        `/api/approvals?tab=${tab}&limit=20&offset=0`,
        expect.objectContaining({ credentials: "same-origin" }),
      );
    },
  );

  it("passes the selected tab and preserves the server total unchanged", async () => {
    const serverResponse = {
      items: [],
      limit: 20,
      offset: 0,
      tab: "pending",
      total: 7,
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(serverResponse)));
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const { result } = renderHook(() => useReviewerQueue("pending"), {
      wrapper: makeWrapper(queryClient),
    });

    await waitFor(() => expect(result.current.data).toEqual(serverResponse));
    expect(result.current.data?.total).toBe(7);
    expect(result.current.data?.items).toHaveLength(0);
  });

  it("uses the 4000 ms interval only for visible, non-terminal ticket statuses", () => {
    expect(POLL_INTERVAL_MS).toBe(4000);
    expect(ticketPollingInterval("investigating", true)).toBe(4000);
    expect(ticketPollingInterval("waiting", true)).toBe(4000);
    expect(ticketPollingInterval("resolved", true)).toBe(false);
    expect(ticketPollingInterval("not_approved", true)).toBe(false);
    expect(ticketPollingInterval("not_eligible", true)).toBe(false);
    expect(ticketPollingInterval("escalated", true)).toBe(false);
    expect(ticketPollingInterval("failed", true)).toBe(false);
    expect(ticketPollingInterval("investigating", false)).toBe(false);
  });

  it("pauses polling while hidden and resumes when the document becomes visible", async () => {
    vi.useFakeTimers();
    setDocumentVisibility("hidden");
    const fetchMock = vi.fn(() => Promise.resolve(jsonResponse(ticketResponse("investigating"))));
    vi.stubGlobal("fetch", fetchMock);
    renderHook(() => useTicket("TKT-102"), {
      wrapper: makeWrapper(makeQueryClient()),
    });
    await flushQueryUpdates();

    await advanceTime(POLL_INTERVAL_MS * 2);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    setDocumentVisibility("visible");
    await flushQueryUpdates();
    await advanceTime(POLL_INTERVAL_MS);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("stops reviewer queue polling when its only screen observer unmounts", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(() => Promise.resolve(
      jsonResponse({ items: [], limit: 20, offset: 0, tab: "pending", total: 0 }),
    ));
    vi.stubGlobal("fetch", fetchMock);
    const { unmount } = renderHook(() => useReviewerQueue("pending"), {
      wrapper: makeWrapper(makeQueryClient()),
    });
    await flushQueryUpdates();
    await advanceTime(POLL_INTERVAL_MS);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    unmount();
    await advanceTime(POLL_INTERVAL_MS * 2);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("emits one server-text announcement and animation trigger for one status change", async () => {
    const queryClient = makeQueryClient();
    const wrapper = makeWrapper(queryClient);
    const { result, rerender } = renderHook(
      ({ status, statusText }: { status: "investigating" | "resolved"; statusText: string }) =>
        useTicketStatusTransition("TKT-102", status, statusText),
      {
        initialProps: {
          status: "investigating" as "investigating" | "resolved",
          statusText: "We are checking.",
        },
        wrapper,
      },
    );
    expect(result.current).toEqual({ announcement: null, animationTrigger: 0 });

    rerender({ status: "resolved", statusText: "Verified status delivered." });
    await waitFor(() =>
      expect(result.current).toEqual({
        announcement: "Verified status delivered.",
        animationTrigger: 1,
      }),
    );
    rerender({ status: "resolved", statusText: "Verified status delivered." });
    expect(result.current.animationTrigger).toBe(1);
    expect(result.current.announcement).toBe("Verified status delivered.");
  });

  it("does not replay a status change after remount, but detects one that happened while unmounted", async () => {
    const queryClient = makeQueryClient();
    const wrapper = makeWrapper(queryClient);
    const first = renderHook(
      ({ status }: { status: "investigating" | "resolved" }) =>
        useTicketStatusTransition("TKT-102", status, "Status text from API."),
      { initialProps: { status: "investigating" as "investigating" | "resolved" }, wrapper },
    );
    first.unmount();

    const changedWhileUnmounted = renderHook(
      ({ status }: { status: "investigating" | "resolved" }) =>
        useTicketStatusTransition("TKT-102", status, "Status text from API."),
      { initialProps: { status: "resolved" as "investigating" | "resolved" }, wrapper },
    );
    await waitFor(() => expect(changedWhileUnmounted.result.current.animationTrigger).toBe(1));
    expect(changedWhileUnmounted.result.current.announcement).toBe("Status text from API.");
    changedWhileUnmounted.unmount();

    const sameStatusAfterRemount = renderHook(
      ({ status }: { status: "investigating" | "resolved" }) =>
        useTicketStatusTransition("TKT-102", status, "Status text from API."),
      { initialProps: { status: "resolved" as const }, wrapper },
    );
    expect(sameStatusAfterRemount.result.current).toEqual({
      announcement: null,
      animationTrigger: 0,
    });
  });
});

describe("reviewer policy catalog hooks", () => {
  it("loads the policy list and selected detail through typed client calls", async () => {
    const summary = {
      document_key: "refund-eligibility",
      version: "v2",
      category: "refund_request",
      effective_from: "2025-01-01T00:00:00+00:00",
      effective_to: null,
      rule_params: { return_window_days: 7 },
    };
    const detail = { ...summary, sections: [{ section_ref: "1", content: "Synthetic policy text." }] };
    const fetchMock = vi.fn((input: RequestInfo | URL) =>
      Promise.resolve(jsonResponse(String(input).endsWith("/v2") ? detail : [summary])),
    );
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = makeQueryClient();
    const wrapper = makeWrapper(queryClient);

    const list = renderHook(() => usePolicies(), { wrapper });
    await waitFor(() => expect(list.result.current.data).toEqual([summary]));
    const selected = renderHook(() => usePolicyDetail("refund-eligibility", "v2"), { wrapper });
    await waitFor(() => expect(selected.result.current.data).toEqual(detail));

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/policies",
      "/api/policies/refund-eligibility/v2",
    ]);
  });
});

describe("run API and query hooks", () => {
  const runId = "5bc2a7fc-8409-4fc0-9acd-76d57bde992a";

  it("requests a run and its paged events with same-origin credentials", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({
        run_id: runId,
        status: "running",
        ticket_display_id: "TKT-102",
        ticket_status: "investigating",
      }))
      .mockResolvedValueOnce(jsonResponse({ items: [], total: 0, limit: 25, offset: 5 }));
    vi.stubGlobal("fetch", fetchMock);

    await getRun(runId);
    await listRunEvents(runId, { limit: 25, offset: 5 });

    expect(fetchMock).toHaveBeenNthCalledWith(1, `/api/runs/${runId}`, expect.objectContaining({ credentials: "same-origin" }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, `/api/runs/${runId}/events?limit=25&offset=5`, expect.objectContaining({ credentials: "same-origin" }));
  });

  it("maps a run endpoint 404 to the structured API error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      error: { code: "NOT_FOUND", message: "Not found" },
    }), { status: 404, headers: { "Content-Type": "application/json" } })));

    await expect(getRun(runId)).rejects.toMatchObject({ status: 404, code: "NOT_FOUND" });
  });

  it("uses one visible 4-second interval and stops only for terminal run states", () => {
    expect(POLL_INTERVAL_MS).toBe(4000);
    expect(runPollingInterval("running", true)).toBe(4000);
    expect(runPollingInterval("awaiting_reconciliation", true)).toBe(4000);
    expect(runPollingInterval("waiting_for_approval", true)).toBe(4000);
    expect(runPollingInterval("waiting_for_customer_info", true)).toBe(4000);
    expect(runPollingInterval("completed", true)).toBe(false);
    expect(runPollingInterval("failed", true)).toBe(false);
    expect(runPollingInterval("escalated", true)).toBe(false);
    expect(runPollingInterval("running", false)).toBe(false);
  });

  it("loads run status and events through their typed query hooks", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      if (String(input).includes("/events")) {
        return Promise.resolve(jsonResponse({ items: [], total: 0, limit: 100, offset: 0 }));
      }
      return Promise.resolve(jsonResponse({
        run_id: runId,
        status: "running",
        ticket_display_id: "TKT-102",
        ticket_status: "investigating",
      }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const queryClient = makeQueryClient();
    const wrapper = makeWrapper(queryClient);
    const result = renderHook(() => {
      const run = useRun(runId);
      const events = useRunEvents(runId, run.data?.status);
      return { run, events };
    }, { wrapper });
    await waitFor(() => {
      expect(result.result.current.run.data?.status).toBe("running");
      expect(result.result.current.events.data?.total).toBe(0);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    result.unmount();
  });

  it("does not issue run requests when disabled for a missing run id", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useRun("", false), {
      wrapper: makeWrapper(makeQueryClient()),
    });
    await flushQueryUpdates();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.fetchStatus).toBe("idle");
  });
});
