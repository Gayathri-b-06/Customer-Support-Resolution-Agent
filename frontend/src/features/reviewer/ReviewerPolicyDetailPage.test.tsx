import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { PolicyDocumentDetail } from "../../api/generated";
import { usePolicyDetail } from "../../api/hooks";
import { ReviewerPolicyDetailPage } from "./ReviewerPolicyDetailPage";

vi.mock("../../api/hooks", () => ({ usePolicyDetail: vi.fn() }));

const policy: PolicyDocumentDetail = {
  document_key: "refund-eligibility",
  version: "v2",
  category: "refund_request",
  effective_from: "2025-01-01T00:00:00Z",
  effective_to: null,
  rule_params: { return_window_days: 7, currency: "INR", nested: { enabled: true } },
  sections: [
    {
      section_ref: "1",
      content: "Eligibility notes.\n\n| Name | Value |\n| --- | --- |\n| Note | <script>alert(1)</script> |",
    },
    {
      section_ref: "4",
      content: "| Name | Value |\n| --- | --- |\n| return_window_days | 7 |\n| currency | INR |\n| nested | {\"enabled\":true} |",
    },
  ],
};

function renderDetail() {
  return render(<MemoryRouter initialEntries={["/reviewer/policies/refund-eligibility/v2"]}>
    <Routes><Route path="/reviewer/policies/:documentKey/:version" element={<ReviewerPolicyDetailPage />} /></Routes>
  </MemoryRouter>);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(usePolicyDetail).mockReturnValue({ data: policy, error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicyDetail>);
});
afterEach(() => vi.useRealTimers());

describe("reviewer Policy detail page", () => {
  it("shows the heading, Back link and one compact rule-parameter table", () => {
    renderDetail();
    expect(screen.getByRole("heading", { level: 1, name: "refund-eligibility v2" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to policies" })).toHaveAttribute("href", "/reviewer/policies");
    const params = screen.getByRole("table", { name: "Rule parameters" });
    expect(within(params).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Name", "Value"]);
    expect(within(params).getByRole("rowheader", { name: "return_window_days" })).toBeInTheDocument();
    expect(within(params).getByText("nested").closest("tr")?.querySelector("pre")?.textContent).toBe('{\n  "enabled": true\n}');
    expect(screen.queryByRole("table", { name: "Section 4 table" })).not.toBeInTheDocument();
  });

  it("renders strict section tables in order and keeps script-looking cells as text", () => {
    const { container } = renderDetail();
    expect(screen.getByText("Eligibility notes.")).toBeInTheDocument();
    const sectionTable = screen.getByRole("table", { name: "Section 1 table" });
    expect(within(sectionTable).getByText("<script>alert(1)</script>")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect([...container.querySelectorAll(".reviewer-policy-sections h2")].map((heading) => heading.textContent)).toEqual([
      "Section 1", "Section 4",
    ]);
  });

  it.each([403, 404])("uses the neutral not-found view for policy detail HTTP %s", (status) => {
    vi.mocked(usePolicyDetail).mockReturnValue({
      data: undefined,
      error: new ApiError("NOT_AVAILABLE", "Private detail", status),
      isError: true,
      isPending: false,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof usePolicyDetail>);
    renderDetail();
    expect(screen.getByRole("heading", { name: "We couldn’t find that." })).toBeInTheDocument();
    expect(screen.queryByText("Private detail")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to policies" })).toBeInTheDocument();
  });

  it("shows a loading status while policy detail is pending", async () => {
    vi.useFakeTimers();
    vi.mocked(usePolicyDetail).mockReturnValue({ data: undefined, error: null, isError: false, isPending: true, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicyDetail>);
    renderDetail();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByRole("status", { name: "Loading policy details" })).toBeInTheDocument();
  });

  it("offers retry for other policy detail failures", () => {
    const refetch = vi.fn();
    vi.mocked(usePolicyDetail).mockReturnValue({ data: undefined, error: new ApiError("SERVICE_UNAVAILABLE", "Private detail", 503), isError: true, isPending: false, refetch } as unknown as ReturnType<typeof usePolicyDetail>);
    renderDetail();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
    expect(screen.queryByText("Private detail")).not.toBeInTheDocument();
  });
});
