import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  ApprovalReviewResponse,
  EscalationReviewResponse,
  MessageListResponse,
  RunEventsResponse,
  TicketDetailResponse,
} from "../../api/generated";
import { ApiError } from "../../api/client";
import { AppRoutes } from "../../app/router";
import { HANDLED_NOTE_KIND } from "./ReviewerDetailPage";
import { reviewerActionError } from "./reviewerError";

type ReviewerOnlyFields = "notes" | "decided_by_name" | "decided_at";
type Assert<T extends true> = T;
type TicketTypeHasNoReviewerFields = Assert<Extract<keyof TicketDetailResponse, ReviewerOnlyFields> extends never ? true : false>;
type MessageTypeHasNoReviewerFields = Assert<Extract<keyof MessageListResponse["items"][number], ReviewerOnlyFields> extends never ? true : false>;
type EventTypeHasNoReviewerFields = Assert<Extract<keyof RunEventsResponse["items"][number], ReviewerOnlyFields> extends never ? true : false>;
type CustomerResponseTypesExcludeReviewerFields = [TicketTypeHasNoReviewerFields, MessageTypeHasNoReviewerFields, EventTypeHasNoReviewerFields];
const customerResponseTypesExcludeReviewerFields: CustomerResponseTypesExcludeReviewerFields = [true, true, true];
void customerResponseTypesExcludeReviewerFields;

const PHOTO = {
  id: "evidence-photo-1",
  kind: "photo" as const,
  original_name: "damage.png",
  content_type: "image/png",
  size_bytes: 5120,
  created_at: "2026-10-20T10:00:00Z",
};

function approvalFixture(): ApprovalReviewResponse {
  return {
    action_type: "request_refund_approval",
    amount_minor: 12500000,
    approval_id: "approval-1",
    approval_status: "pending",
    category: "damaged_item",
    currency: "INR",
    customer_name: "Ananya Rao",
    decided_by_name: null,
    decided_at: null,
    evidence: [PHOTO],
    evidence_refs: [PHOTO.id],
    expires_at: "2026-10-21T10:00:00Z",
    flags: [],
    messages: [],
    missing_information: [],
    notes: [{ id: "note-private", kind: "note", body: "Synthetic private note body", created_at: "2026-10-20T10:00:00Z" }],
    order_id: "ORD-102",
    order_status: "delivered",
    order_verified: true,
    policy_refs: ["damage-policy-section-4"],
    policy_version: "refund-eligibility-v2",
    reason: "Synthetic damaged item request",
    refund_status: null,
    returns: [{ inspection_status: "passed", status: "received" }],
    shipment_status: "delivered",
    ticket_id: "TKT-102",
    ticket_status: "awaiting_review",
  };
}

function escalationFixture(): EscalationReviewResponse {
  return {
    category: "damaged_item",
    customer_name: "Ananya Rao",
    evidence: [PHOTO],
    messages: [],
    notes: [{ id: "note-existing", kind: "note", body: "Synthetic private note body", created_at: "2026-10-20T10:00:00Z" }],
    order_id: "ORD-102",
    reason_code: "EVIDENCE_MISSING",
    summary: "Synthetic escalation summary",
    ticket_id: "TKT-102",
    ticket_status: "escalated",
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

type HarnessOptions = {
  path?: string;
  decisionError?: { status: number; code: string };
  noteError?: { status: number; code: string };
  approvalNotFound?: boolean;
  deferDecision?: boolean;
};

function renderReviewerApp(options: HarnessOptions = {}) {
  let approval = approvalFixture();
  let escalation = escalationFixture();
  let resolveDecision: (() => void) | undefined;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const method = init?.method ?? "GET";
    if (path === "/api/auth/me") return jsonResponse({ id: "reviewer-1", display_name: "Reena Iyer", role: "reviewer" });
    if (path === "/api/approvals/approval-1" && method === "GET") {
      return options.approvalNotFound
        ? jsonResponse({ error: { code: "NOT_FOUND", message: "Private detail" } }, 404)
        : jsonResponse(approval);
    }
    if (path === "/api/tickets/TKT-102/review" && method === "GET") return jsonResponse(escalation);
    if (path === "/api/approvals/approval-1/decision" && method === "POST") {
      if (options.decisionError) {
        return jsonResponse({ error: { code: options.decisionError.code, message: "Private API detail" } }, options.decisionError.status);
      }
      const body = JSON.parse(String(init?.body)) as { decision: "approve" | "reject"; reason?: string };
      const saveDecision = () => {
        approval = {
          ...approval,
          approval_status: body.decision === "approve" ? "approved" : "rejected",
          decided_by_name: "Reena Iyer",
          decided_at: "2026-10-20T11:00:00Z",
        };
        return jsonResponse({ approval_id: approval.approval_id, decision: body.decision, status: body.decision === "approve" ? "approved" : "rejected", reason: body.reason ?? null });
      };
      if (options.deferDecision) {
        return new Promise<Response>((resolve) => { resolveDecision = () => resolve(saveDecision()); });
      }
      return saveDecision();
    }
    if (path === "/api/tickets/TKT-102/notes" && method === "POST") {
      if (options.noteError) {
        return jsonResponse({ error: { code: options.noteError.code, message: "Private API detail" } }, options.noteError.status);
      }
      const body = JSON.parse(String(init?.body)) as { kind?: "note" | typeof HANDLED_NOTE_KIND; body: string };
      const note = {
        id: `note-${escalation.notes.length + 1}`,
        kind: body.kind ?? "note",
        body: body.body,
        created_at: "2026-10-20T11:00:00Z",
      } as const;
      escalation = { ...escalation, notes: [...escalation.notes, note] };
      return jsonResponse({ ...note, ticket_id: escalation.ticket_id }, 201);
    }
    if (path === "/api/tickets/TKT-102/evidence/evidence-photo-1") {
      return new Response("synthetic image data", { status: 200, headers: { "Content-Type": "image/png" } });
    }
    throw new Error(`Unexpected test request: ${method} ${path}`);
  });
  vi.stubGlobal("fetch", fetchMock);

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
  const path = options.path ?? "/reviewer/approval-1";
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}><AppRoutes /></MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...view, fetchMock, queryClient, getApproval: () => approval, getEscalation: () => escalation, completeDecision: () => resolveDecision?.() };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("reviewer detail screen", () => {
  it("renders server checklist facts, policy citations, saved amount and notes without note text", async () => {
    renderReviewerApp();
    expect(await screen.findByRole("heading", { name: "Review TKT-102" })).toBeInTheDocument();
    expect(screen.getByText("ORD-102")).toBeInTheDocument();
    expect(screen.getByText("₹1,25,000")).toBeInTheDocument();
    expect(screen.getByText("refund-eligibility-v2 · 1 references")).toBeInTheDocument();
    expect(screen.getByText("Eligibility and refund balance").parentElement).toHaveTextContent("not available");
    expect(screen.getByText("Reviewer note")).toBeInTheDocument();
    expect(screen.queryByText("Synthetic private note body")).not.toBeInTheDocument();
  });

  it("confirms reject by keyboard, requires a reason, traps and restores focus, then shows refetched decision metadata", async () => {
    renderReviewerApp();
    await screen.findByRole("heading", { name: "Review TKT-102" });
    const reject = screen.getByRole("button", { name: "Reject" });
    expect(screen.getByLabelText("Reason")).toHaveAttribute("maxLength", "4000");
    reject.focus();
    fireEvent.click(reject);
    expect(screen.getByRole("alert")).toHaveTextContent("Add a reason before rejecting.");
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Synthetic evidence does not support the request." } });
    fireEvent.click(reject);

    const dialog = await screen.findByRole("alertdialog", { name: "Confirm rejection" });
    expect(within(dialog).getByText(/order ORD-102 for/)).toBeInTheDocument();
    const cancel = within(dialog).getByRole("button", { name: "Cancel" });
    const confirm = within(dialog).getByRole("button", { name: "Confirm rejection" });
    await waitFor(() => expect(document.activeElement).toBe(cancel));
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(confirm);
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(document.activeElement).toBe(reject));

    fireEvent.click(reject);
    fireEvent.click(await screen.findByRole("button", { name: "Confirm rejection" }));
    expect(await screen.findByRole("heading", { name: "Rejected" })).toBeInTheDocument();
    expect(screen.getByText("Reena Iyer")).toBeInTheDocument();
    expect(screen.getByText("Oct 20, 2026, 4:30 PM")).toBeInTheDocument();
  });

  it("fades the refetched decision banner in once while its text is immediately present", async () => {
    const app = renderReviewerApp();
    await screen.findByRole("heading", { name: "Review TKT-102" });
    const announcements: string[] = [];
    const observer = new MutationObserver(() => {
      const banner = document.querySelector<HTMLElement>(".reviewer-decision-banner[aria-live='polite']");
      const text = banner?.textContent?.replace(/\s+/gu, " ").trim();
      if (text && announcements.at(-1) !== text) announcements.push(text);
    });
    observer.observe(document.body, { characterData: true, childList: true, subtree: true });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm approval" }));
    const heading = await screen.findByRole("heading", { name: "Approved" });
    const banner = heading.closest(".reviewer-decision-banner");
    expect(banner).toHaveTextContent("Reena Iyer");
    expect(banner).toHaveTextContent("Oct 20, 2026, 4:30 PM");
    expect(banner).toHaveClass("reviewer-decision-banner");
    expect(banner).toHaveAttribute("aria-live", "polite");
    await act(async () => { await Promise.resolve(); });
    for (let attempt = 0; attempt < 3; attempt += 1) {
      await app.queryClient.refetchQueries({ queryKey: ["approval-detail", "approval-1"] });
    }
    await act(async () => { await Promise.resolve(); });
    observer.disconnect();
    expect(screen.getByRole("heading", { name: "Approved" }).closest(".reviewer-decision-banner")).toBe(banner);
    expect(announcements).toHaveLength(1);
    expect(announcements[0]).toContain("ApprovedReena Iyer");

    const css = readFileSync(resolve(process.cwd(), "src/features/reviewer/reviewerScreens.css"), "utf8");
    expect(css).toContain(".reviewer-decision-banner { animation: reviewer-decision-enter var(--motion-slow) var(--ease-in-out) both; }");
    expect(css).toContain(".reviewer-decision-banner { animation: none; }");
    expect(css).toContain("from { opacity: .75; transform: translateY(4px); }");
  });

  it("ignores a second confirmation while the first decision request is pending", async () => {
    const app = renderReviewerApp({ deferDecision: true });
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    const confirm = await screen.findByRole("button", { name: "Confirm approval" });
    fireEvent.click(confirm);
    await waitFor(() => expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(1));
    fireEvent.click(confirm);
    expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(1);
    await act(async () => { app.completeDecision(); });
    expect(await screen.findByRole("heading", { name: "Approved" })).toBeInTheDocument();
  });

  it("sends a reject request with a reason of exactly 4,000 characters", async () => {
    const app = renderReviewerApp();
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "x".repeat(4000) } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm rejection" }));

    await waitFor(() => expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(1));
    const request = app.fetchMock.mock.calls.find(([url]) => String(url).endsWith("/decision"));
    expect(JSON.parse(String(request?.[1]?.body))).toEqual({ decision: "reject", reason: "x".repeat(4000) });
  });

  it("refuses a 4,001-character rejection reason without sending a request", async () => {
    const app = renderReviewerApp();
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "x".repeat(4001) } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("4,000 characters");
    expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(0);
  });

  it("refuses a whitespace-only rejection reason without sending a request", async () => {
    const app = renderReviewerApp();
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "  \n\t  " } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Add a reason before rejecting.");
    expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(0);
  });

  it("sends only one request when rejection confirmation is clicked twice while pending", async () => {
    const app = renderReviewerApp({ deferDecision: true });
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Synthetic rejection reason" } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    const confirm = await screen.findByRole("button", { name: "Confirm rejection" });
    fireEvent.click(confirm);
    await waitFor(() => expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(1));
    fireEvent.click(confirm);
    expect(app.fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/decision"))).toHaveLength(1);
    await act(async () => { app.completeDecision(); });
    expect(await screen.findByRole("heading", { name: "Rejected" })).toBeInTheDocument();
  });

  it("uses fixed error-code text and refetches after an expired decision response", async () => {
    const app = renderReviewerApp({ decisionError: { status: 409, code: "APPROVAL_EXPIRED" } });
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm approval" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This approval has expired.");
    expect(app.fetchMock.mock.calls.filter(([url, init]) => String(url) === "/api/approvals/approval-1" && (init?.method ?? "GET") === "GET").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("Private API detail")).not.toBeInTheDocument();
  });

  it.each([
    ["APPROVAL_ALREADY_DECIDED", 409, "A decision is already saved."],
    ["APPROVAL_FORBIDDEN", 403, "You cannot decide an approval connected to your account."],
  ])("shows fixed %s decision text and refreshes detail", async (code, status, expected) => {
    const app = renderReviewerApp({ decisionError: { status, code } });
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Confirm approval" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(expected);
    expect(app.fetchMock.mock.calls.filter(([url]) => String(url) === "/api/approvals/approval-1").length).toBeGreaterThanOrEqual(2);
  });

  it.each([
    ["FORBIDDEN", 403, "You cannot perform this reviewer action."],
    ["TICKET_NOT_ESCALATED", 409, "This ticket is no longer escalated."],
    ["INVALID_NOTE", 422, "The note must contain text"],
  ])("shows fixed %s note text and refreshes escalation detail", async (code, status, expected) => {
    const app = renderReviewerApp({ path: "/reviewer/TKT-102", noteError: { status, code } });
    await screen.findByRole("heading", { name: "Review TKT-102" });
    fireEvent.change(screen.getByLabelText("Add note"), { target: { value: "Synthetic note" } });
    fireEvent.click(screen.getByRole("button", { name: "Add note" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(expected);
    expect(app.fetchMock.mock.calls.filter(([url]) => String(url) === "/api/tickets/TKT-102/review").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByText("Private API detail")).not.toBeInTheDocument();
  });

  it("shows a neutral not-found screen for a missing approval", async () => {
    renderReviewerApp({ approvalNotFound: true });
    expect(await screen.findByRole("heading", { name: "We couldn’t find that." })).toBeInTheDocument();
    expect(screen.queryByText("Private detail")).not.toBeInTheDocument();
  });

  it("renders escalation notes as kind and time only; note and handled actions update only after refetch", async () => {
    const app = renderReviewerApp({ path: "/reviewer/TKT-102" });
    expect(await screen.findByRole("heading", { name: "Review TKT-102" })).toBeInTheDocument();
    expect(screen.getByText("Reason code: EVIDENCE_MISSING")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
    expect(screen.queryByText("Synthetic private note body")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Add note"), { target: { value: "Synthetic private follow-up" } });
    fireEvent.click(screen.getByRole("button", { name: "Add note" }));
    await waitFor(() => expect(app.getEscalation().notes).toHaveLength(2));
    expect(screen.getAllByText("Reviewer note")).toHaveLength(2);
    expect(screen.queryByText("Synthetic private follow-up")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Mark handled" }));
    await waitFor(() => expect(app.getEscalation().notes.some((note) => note.kind === HANDLED_NOTE_KIND)).toBe(true));
    expect(await screen.findByRole("status")).toHaveTextContent("Handled manually");
    expect(screen.getByRole("button", { name: "Mark handled" })).toBeDisabled();
    expect(app.getEscalation().ticket_status).toBe("escalated");
  });

  it("downloads evidence from a reviewer session through useDownloadEvidence", async () => {
    const app = renderReviewerApp();
    await screen.findByRole("heading", { name: "Review TKT-102" });
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:reviewer-photo");
    fireEvent.click(screen.getByRole("button", { name: "Preview photo" }));
    expect(await screen.findByRole("img", { name: "damage.png for ticket TKT-102" })).toBeInTheDocument();
    expect(app.fetchMock).toHaveBeenCalledWith(
      "/api/tickets/TKT-102/evidence/evidence-photo-1",
      expect.objectContaining({ credentials: "same-origin" }),
    );
    expect(createUrl).toHaveBeenCalled();
  });

  it("keeps the detail cards and decision actions responsive at 360px", async () => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 360 });
    renderReviewerApp();
    expect(await screen.findByRole("heading", { name: "Review TKT-102" })).toBeInTheDocument();
    const css = readFileSync(resolve(process.cwd(), "src/features/reviewer/reviewerScreens.css"), "utf8");
    expect(css).toContain(".reviewer-detail-grid { grid-template-columns: minmax(0, 1fr); }");
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  });
});

describe("reviewer error code mapping", () => {
  it.each([
    ["APPROVAL_EXPIRED", 409, "This approval has expired."],
    ["APPROVAL_ALREADY_DECIDED", 409, "A decision is already saved."],
    ["APPROVAL_FORBIDDEN", 403, "You cannot decide an approval connected to your account."],
    ["FORBIDDEN", 403, "You cannot perform this reviewer action."],
    ["TICKET_NOT_ESCALATED", 409, "This ticket is no longer escalated."],
    ["INVALID_NOTE", 422, "The note must contain text"],
  ])("maps %s to fixed friendly text", (code, status, expected) => {
    const error = new ApiError(code, "Do not show raw server text", status);
    expect(reviewerActionError(error)).toContain(expected);
    expect(reviewerActionError(error)).not.toContain("Do not show raw server text");
  });

  it("uses a generic fixed fallback for unrecognized codes and bare 422 errors", () => {
    expect(reviewerActionError(new ApiError("SOMETHING_NEW", "Private", 500))).toBe(
      "The action could not be completed. The latest details have been refreshed.",
    );
    expect(reviewerActionError(new ApiError("VALIDATION_FAILED", "Private", 422))).toBe(
      "Check the reason or note and try again.",
    );
  });
});
