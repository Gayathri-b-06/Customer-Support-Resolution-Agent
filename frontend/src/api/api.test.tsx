import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  createReviewerNote,
  decideApproval,
  getApproval,
  getEscalation,
  getHealth,
  getOrder,
  getPolicy,
  login,
  listPolicies,
  listEvidence,
  listReviewerTickets,
  listTickets,
  uploadEvidence,
} from "./client";
import { queryKeys, useDownloadEvidence, useLogin, useLogout, useUploadEvidence } from "./hooks";

afterEach(() => {
  vi.unstubAllGlobals();
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function stubXhr(body: unknown, status = 201, progressLoaded?: number) {
  class MockXhr {
    static instance: MockXhr;
    upload: { onprogress: ((event: ProgressEvent) => void) | null } = { onprogress: null };
    withCredentials = false;
    status = status;
    responseText = JSON.stringify(body);
    onload: ((event: ProgressEvent) => void) | null = null;
    onerror: ((event: ProgressEvent) => void) | null = null;
    open = vi.fn();
    send = vi.fn(() => {
      if (progressLoaded !== undefined) this.upload.onprogress?.({ lengthComputable: true, loaded: progressLoaded, total: 100 } as ProgressEvent);
      this.onload?.(new ProgressEvent("load"));
    });
    getResponseHeader = vi.fn(() => "application/json");
    constructor() { MockXhr.instance = this; }
  }
  vi.stubGlobal("XMLHttpRequest", MockXhr as unknown as typeof XMLHttpRequest);
  return MockXhr;
}

describe("typed API client", () => {
  it("requests reviewer tickets with filters and omits All filters from the URL", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ items: [], total: 0, limit: 25, offset: 0 }))
      .mockResolvedValueOnce(jsonResponse({ items: [], total: 0, limit: 25, offset: 0 }));
    vi.stubGlobal("fetch", fetchMock);

    await listReviewerTickets({ status: "received", category: "order_status", limit: 25, offset: 0 });
    await listReviewerTickets({ limit: 25, offset: 0 });

    const filteredUrl = new URL(String(fetchMock.mock.calls[0]?.[0]), "http://127.0.0.1");
    expect(filteredUrl.pathname).toBe("/api/reviewer/tickets");
    expect(filteredUrl.searchParams.get("status")).toBe("received");
    expect(filteredUrl.searchParams.get("category")).toBe("order_status");
    expect(filteredUrl.searchParams.get("limit")).toBe("25");
    expect(filteredUrl.searchParams.get("offset")).toBe("0");

    const allUrl = new URL(String(fetchMock.mock.calls[1]?.[0]), "http://127.0.0.1");
    expect(allUrl.pathname).toBe("/api/reviewer/tickets");
    expect(allUrl.searchParams.has("status")).toBe(false);
    expect(allUrl.searchParams.has("category")).toBe(false);
  });

  it("requests policy list and detail with encoded path segments and same-origin credentials", async () => {
    const summary = {
      document_key: "refund policy",
      version: "v2",
      category: "refund_request",
      effective_from: "2025-01-01T00:00:00+00:00",
      effective_to: null,
      rule_params: { return_window_days: 7 },
    };
    const detail = { ...summary, sections: [{ section_ref: "1", content: "Synthetic policy text." }] };
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse([summary]))
      .mockResolvedValueOnce(jsonResponse(detail));
    vi.stubGlobal("fetch", fetchMock);

    await listPolicies();
    await getPolicy("refund policy", "v2");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/policies", expect.objectContaining({ credentials: "same-origin" }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/policies/refund%20policy/v2", expect.objectContaining({ credentials: "same-origin" }));
  });

  it("uses typed reviewer detail, decision and note endpoints with same-origin credentials", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(jsonResponse({ approval_id: "approval-1" }))
      .mockResolvedValueOnce(jsonResponse({ ticket_id: "TKT-100" }))
      .mockResolvedValueOnce(jsonResponse({ approval_id: "approval-1", decision: "approve", status: "approved", reason: null }))
      .mockResolvedValueOnce(jsonResponse({ ticket_id: "TKT-100", id: "note-1", kind: "note", body: "Synthetic note", created_at: "2026-10-20T10:00:00Z" }, 201));
    vi.stubGlobal("fetch", fetchMock);

    await getApproval("approval-1");
    await getEscalation("TKT-100");
    await decideApproval("approval-1", { decision: "approve" });
    await createReviewerNote("TKT-100", { kind: "note", body: "Synthetic note" });

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/approvals/approval-1",
      "/api/tickets/TKT-100/review",
      "/api/approvals/approval-1/decision",
      "/api/tickets/TKT-100/notes",
    ]);
    expect(fetchMock.mock.calls.every(([, init]) => init?.credentials === "same-origin")).toBe(true);
    expect(fetchMock.mock.calls[2]?.[1]).toEqual(expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ decision: "approve" }),
    }));
  });

  it("sends same-origin credentials and URL-encodes display identifiers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ display_id: "ORD 1" }));
    vi.stubGlobal("fetch", fetchMock);

    await getOrder("ORD 1");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/orders/ORD%201",
      expect.objectContaining({ credentials: "same-origin" }),
    );
  });

  it("sends repeated ticket status values as repeated query parameters", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ items: [], limit: 20, offset: 0, total: 0 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listTickets({ status: ["received", "investigating"], limit: 20 });

    const requestUrl = new URL(String(fetchMock.mock.calls[0]?.[0]), "http://127.0.0.1");
    expect(requestUrl.pathname).toBe("/api/tickets");
    expect(requestUrl.searchParams.getAll("status")).toEqual([
      "received",
      "investigating",
    ]);
    expect(requestUrl.searchParams.get("limit")).toBe("20");
  });

  it("lists evidence metadata with encoded ticket ids and paging", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ items: [], total: 0, limit: 50, offset: 0 }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listEvidence("TKT 102", { limit: 50, offset: 0 });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/tickets/TKT%20102/evidence?limit=50&offset=0",
      expect.objectContaining({ credentials: "same-origin" }),
    );
  });

  it("returns structured API errors without inventing field details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse({ error: { code: "invalid_request", message: "The request is invalid." } }, 422),
      ),
    );

    const result = login({ email: "fake@example.test", password: "synthetic" });

    await expect(result).rejects.toMatchObject({
      code: "invalid_request",
      status: 422,
      fieldErrors: undefined,
      message: "The request is invalid.",
    });
  });

  it("distinguishes a plain-text proxy failure from a network failure", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("<html>upstream unavailable</html>", {
          status: 502,
          headers: { "Content-Type": "text/html" },
        }),
      ),
    );
    await expect(getHealth()).rejects.toMatchObject({ code: "SERVICE_UNAVAILABLE", status: 502 });

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("socket error")));
    await expect(getHealth()).rejects.toMatchObject({ code: "NETWORK_ERROR", status: 0 });
  });

  it("does not expose an unstructured response body", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("backend private diagnostic", {
          status: 500,
          headers: { "Content-Type": "text/plain" },
        }),
      ),
    );

    const error = await getHealth().catch((value: unknown) => value);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ message: "The request could not be completed." });
    expect(String(error)).not.toContain("backend private diagnostic");
  });
});

describe("reviewer evidence download hook", () => {
  it("downloads evidence through the authenticated same-origin path used by reviewer detail", async () => {
    const queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => createElement(QueryClientProvider, { client: queryClient }, children);
    const fetchMock = vi.fn().mockResolvedValue(new Response("synthetic photo", {
      status: 200,
      headers: { "Content-Type": "image/jpeg" },
    }));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useDownloadEvidence("TKT-100"), { wrapper });

    let downloaded: Blob | undefined;
    await act(async () => { downloaded = await result.current.mutateAsync("evidence-photo-1"); });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/tickets/TKT-100/evidence/evidence-photo-1",
      expect.objectContaining({ credentials: "same-origin" }),
    );
    expect(downloaded?.type).toBe("image/jpeg");
  });
});

describe("authentication query cache", () => {
  function makeWrapper(queryClient: QueryClient) {
    return function Wrapper({ children }: { children: ReactNode }) {
      return createElement(QueryClientProvider, { client: queryClient }, children);
    };
  }

  it("clears cached customer data after a successful login", async () => {
    const queryClient = new QueryClient();
    queryClient.setQueryData(["private"], "old account data");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ id: "user-1", display_name: "Demo", role: "customer" })));
    const { result } = renderHook(() => useLogin(), { wrapper: makeWrapper(queryClient) });

    await act(async () => {
      await result.current.mutateAsync({ email: "demo@example.test", password: "synthetic" });
    });

    expect(queryClient.getQueryData(["private"])).toBeUndefined();
    expect(queryClient.getQueryData(["auth", "me"])).toEqual({ id: "user-1", display_name: "Demo", role: "customer" });
  });

  it("cancels a request started before logout and prevents its late result from returning to cache", async () => {
    const queryClient = new QueryClient();
    let resolveSlowResponse: ((response: Response) => void) | undefined;
    let requestSignal: AbortSignal | undefined;
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/auth/logout")) {
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return new Promise<Response>((resolve, reject) => {
        requestSignal = init?.signal ?? undefined;
        resolveSlowResponse = resolve;
        requestSignal?.addEventListener(
          "abort",
          () => reject(new DOMException("Request cancelled", "AbortError")),
          { once: true },
        );
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(
      () => {
        const logoutMutation = useLogout();
        const slowQuery = useQuery({
          queryKey: ["private", "slow"],
          queryFn: ({ signal }) => getHealth({ signal }),
        });
        return { logoutMutation, slowQuery };
      },
      { wrapper: makeWrapper(queryClient) },
    );

    await waitFor(() => expect(result.current.slowQuery.isFetching).toBe(true));
    await act(async () => {
      await result.current.logoutMutation.mutateAsync();
    });
    expect(requestSignal?.aborted).toBe(true);
    resolveSlowResponse?.(jsonResponse({ status: "healthy", database: "ok", mock_service: "ok" }));
    await act(async () => {
      await Promise.resolve();
    });

    expect(queryClient.getQueryData(["private", "slow"])).toBeUndefined();
  });

  it("invalidates the evidence metadata query after a successful upload", async () => {
    const queryClient = new QueryClient();
    const queryKey = [...queryKeys.evidence("TKT-102"), { limit: 100, offset: 0 }];
    queryClient.setQueryData(queryKey, { items: [], total: 0, limit: 100, offset: 0 });
    stubXhr({
      id: "evidence-1",
      kind: "photo",
      original_name: "photo.png",
      content_type: "image/png",
      size_bytes: 10,
      created_at: "2026-10-20T10:24:00+05:30",
    });
    const { result } = renderHook(() => useUploadEvidence("TKT-102"), { wrapper: makeWrapper(queryClient) });

    await act(async () => {
      await result.current.mutateAsync({ file: new File(["photo"], "photo.png", { type: "image/png" }), kind: "photo" });
    });

    expect(queryClient.getQueryState(queryKey)?.isInvalidated).toBe(true);
  });

  it("uploads through the typed client and reports real determinate byte progress", async () => {
    const xhr = stubXhr({ id: "evidence-1", kind: "photo", original_name: "photo.png", content_type: "image/png", size_bytes: 10, created_at: "2026-10-20T10:24:00+05:30" }, 201, 37);
    const progress = vi.fn();
    await uploadEvidence("TKT 102", { file: new File(["photo"], "photo.png", { type: "image/png" }), kind: "photo" }, { onProgress: progress });
    expect(xhr.instance.open).toHaveBeenCalledWith("POST", "/api/tickets/TKT%20102/evidence");
    expect(xhr.instance.withCredentials).toBe(true);
    expect(progress).toHaveBeenCalledWith(37);
  });

  it("preserves structured upload error codes for friendly UI mapping", async () => {
    stubXhr({ error: { code: "INVALID_EVIDENCE", message: "server detail" } }, 400);
    await expect(uploadEvidence("TKT-102", { file: new File(["photo"], "bad.jpg", { type: "image/png" }) })).rejects.toMatchObject({
      code: "INVALID_EVIDENCE",
      status: 400,
    });
  });
});
