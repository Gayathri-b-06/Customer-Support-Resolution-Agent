import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { PolicyDocumentSummary } from "../../api/generated";
import { usePolicies } from "../../api/hooks";
import { ReviewerPoliciesPage } from "./ReviewerPoliciesPage";

vi.mock("../../api/hooks", () => ({ usePolicies: vi.fn() }));

const summary: PolicyDocumentSummary = {
  document_key: "refund-eligibility",
  version: "v2",
  category: "refund_request",
  effective_from: "2025-01-01T00:00:00Z",
  effective_to: null,
  rule_params: { return_window_days: 7, nested: { enabled: true, limits: [1, 2] } },
};

function renderPolicies() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={queryClient}><MemoryRouter><ReviewerPoliciesPage /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(usePolicies).mockReturnValue({ data: [summary], error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicies>);
});
afterEach(() => vi.useRealTimers());

describe("reviewer Policies list", () => {
  it("renders semantic headers, date-only Kolkata dates and detail links", () => {
    renderPolicies();
    expect(screen.getByRole("heading", { level: 1, name: "Policies" })).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Policy documents" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "Document", "Version", "Category", "Effective from", "Effective to",
    ]);
    expect(screen.getByText("Jan 1, 2025")).toBeInTheDocument();
    expect(screen.getByText("No end date")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "refund-eligibility" })).toHaveAttribute(
      "href", "/reviewer/policies/refund-eligibility/v2",
    );
  });

  it.each([403, 404])("uses the neutral screen for a policy-list HTTP %s", (status) => {
    vi.mocked(usePolicies).mockReturnValue({
      data: undefined,
      error: new ApiError("NOT_AVAILABLE", "Private server detail", status),
      isError: true,
      isPending: false,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof usePolicies>);
    renderPolicies();
    expect(screen.getByRole("heading", { name: "We couldn’t find that." })).toBeInTheDocument();
    expect(screen.queryByText("Private server detail")).not.toBeInTheDocument();
  });

  it("shows retry for other list errors", () => {
    const refetch = vi.fn();
    vi.mocked(usePolicies).mockReturnValue({ data: undefined, error: new ApiError("SERVICE_UNAVAILABLE", "Private server detail", 503), isError: true, isPending: false, refetch } as unknown as ReturnType<typeof usePolicies>);
    renderPolicies();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
    expect(screen.queryByText("Private server detail")).not.toBeInTheDocument();
  });

  it("shows an empty state when the server returns no policies", () => {
    vi.mocked(usePolicies).mockReturnValue({ data: [], error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicies>);
    renderPolicies();
    expect(screen.getByText("No policy documents are available.")).toBeInTheDocument();
  });

  it("shows a loading status while the list is pending", async () => {
    vi.useFakeTimers();
    vi.mocked(usePolicies).mockReturnValue({ data: undefined, error: null, isError: false, isPending: true, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicies>);
    renderPolicies();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole("status", { name: "Loading policies" })).toBeInTheDocument();
  });
});
