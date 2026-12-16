import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { PolicyDocumentDetail, PolicyDocumentSummary } from "../../api/generated";
import { usePolicies, usePolicyDetail } from "../../api/hooks";
import { ReviewerPoliciesPage } from "./ReviewerPoliciesPage";

vi.mock("../../api/hooks", () => ({
  usePolicies: vi.fn(),
  usePolicyDetail: vi.fn(),
}));

const summary: PolicyDocumentSummary = {
  document_key: "refund-eligibility",
  version: "v2",
  category: "refund_request",
  effective_from: "2025-01-01T00:00:00Z",
  effective_to: null,
  rule_params: { return_window_days: 7, nested: { enabled: true, limits: [1, 2] } },
};

const detail: PolicyDocumentDetail = {
  ...summary,
  sections: [{ section_ref: "2", content: "<img src=x onerror=alert(1)>" }],
};

function renderPolicies() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={queryClient}><ReviewerPoliciesPage /></QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(usePolicies).mockReturnValue({ data: [summary], error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicies>);
  vi.mocked(usePolicyDetail).mockReturnValue({ data: detail, error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicyDetail>);
});

afterEach(() => vi.useRealTimers());

describe("reviewer Policies screen", () => {
  it("renders a semantic list table and formats effective dates in Asia/Kolkata", () => {
    renderPolicies();

    expect(screen.getByRole("heading", { level: 1, name: "Policies" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Policy documents" })).toBeInTheDocument();
    for (const label of ["Document", "Version", "Category", "Effective from", "Effective to", "Details"]) {
      expect(screen.getByRole("columnheader", { name: label })).toBeInTheDocument();
    }
    expect(screen.getByText("Jan 1, 2025, 5:30 AM")).toBeInTheDocument();
    expect(screen.getByText("No end date")).toBeInTheDocument();
  });

  it("renders nested rule parameters and policy sections as escaped text", () => {
    const { container } = renderPolicies();
    const detailsButton = screen.getByRole("button", { name: "View details for refund-eligibility v2" });
    detailsButton.focus();
    expect(document.activeElement).toBe(detailsButton);
    fireEvent.click(detailsButton);

    expect(screen.getByText("return_window_days")).toBeInTheDocument();
    expect([...container.querySelectorAll("pre")].map((element) => element.textContent)).toContain('{\n  "enabled": true,\n  "limits": [\n    1,\n    2\n  ]\n}');
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(container.querySelector("img, script")).toBeNull();
  });

  it.each([403, 404])("shows a neutral detail denial for HTTP %s and keeps the list visible", (status) => {
    vi.mocked(usePolicyDetail).mockReturnValue({
      data: undefined,
      error: new ApiError("NOT_AVAILABLE", "Private server detail", status),
      isError: true,
      isPending: false,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof usePolicyDetail>);
    renderPolicies();
    fireEvent.click(screen.getByRole("button", { name: "View details for refund-eligibility v2" }));

    expect(screen.getByRole("heading", { name: "We couldn’t find that." })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Policy documents" })).toBeInTheDocument();
    expect(screen.getByText("refund-eligibility")).toBeInTheDocument();
    expect(screen.queryByText("Private server detail")).not.toBeInTheDocument();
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
