import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  getHealth,
  getOrder,
  login,
  listTickets,
} from "./client";
import { useLogin, useLogout } from "./hooks";

afterEach(() => {
  vi.unstubAllGlobals();
});

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("typed API client", () => {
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
});
