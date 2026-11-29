import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { listApprovals } from "./client";
import {
  POLL_INTERVAL_MS,
  ticketPollingInterval,
  useReviewerQueue,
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
