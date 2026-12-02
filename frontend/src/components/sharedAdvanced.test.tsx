import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EvidenceListItem, ReviewMessage, RunEventItem } from "../api/generated";
import { ChatBubble } from "./ChatBubble";
import { ChatCard } from "./ChatCard";
import { DecisionPanel } from "./DecisionPanel";
import { Dialog } from "./Dialog";
import { EvidenceGrid } from "./EvidenceGrid";
import { Skeleton } from "./Skeleton";
import { StatusChip } from "./StatusChip";
import { Stepper } from "./Stepper";
import { Timeline } from "./Timeline";
import { TicketStatusIndicator } from "./TicketStatusIndicator";
import { TICKET_STATUSES } from "./ticketStatuses";

afterEach(() => vi.useRealTimers());

describe("documented status chip mapping", () => {
  const expected = [
    ["received", "Received", "neutral", "lucide-inbox"],
    ["investigating", "Investigating", "info", "lucide-search"],
    ["needs_information", "Needs information", "warning", "lucide-message-circle"],
    ["awaiting_review", "Awaiting review", "warning", "lucide-clock-3"],
    ["processing", "Processing", "info", "lucide-loader-circle"],
    ["being_checked", "Being checked", "warning", "lucide-clock-3"],
    ["resolved", "Resolved", "success", "lucide-check"],
    ["not_approved", "Not approved", "danger", "lucide-x"],
    ["not_eligible", "Not eligible", "neutral", "lucide-info"],
    ["waiting", "Waiting on return", "neutral", "lucide-clock-3"],
    ["escalated", "Escalated", "plum", "lucide-users"],
    ["failed", "Needs follow-up", "danger", "lucide-triangle-alert"],
  ] as const;

  it.each(expected)("maps %s to the design label, tone and icon", (status, label, tone, icon) => {
    expect(TICKET_STATUSES).toContain(status);
    const { container } = render(<StatusChip status={status} />);
    expect(screen.getByText(label).parentElement).toHaveClass(`status-chip--${tone}`);
    expect(container.querySelector(`svg.${icon}`)).toBeInTheDocument();
  });
});

describe("transition hook status chip", () => {
  it("announces and pulses once for a status change, not on remount", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const renderIndicator = (status: "investigating" | "resolved") => render(
      <QueryClientProvider client={client}><TicketStatusIndicator ticketId="TKT-TEST" status={status} statusText="Exact server wording." /></QueryClientProvider>,
    );
    const first = renderIndicator("investigating");
    first.rerender(<QueryClientProvider client={client}><TicketStatusIndicator ticketId="TKT-TEST" status="resolved" statusText="Exact server wording." /></QueryClientProvider>);
    await waitFor(() => expect(screen.getByText("Exact server wording.")).toBeInTheDocument());
    expect(screen.getByText("Resolved").parentElement).toHaveClass("status-chip--pulse");
    first.unmount();
    renderIndicator("resolved");
    expect(screen.getByText("Resolved").parentElement).not.toHaveClass("status-chip--pulse");
  });
});

describe("shared ticket components", () => {
  it("cross-fades the active sidebar link using motion tokens without sliding it", () => {
    const css = readFileSync(resolve(process.cwd(), "src/app/app.css"), "utf8");
    expect(css).toContain(".side-navigation a { transition: background-color var(--motion-base) var(--ease-in-out), color var(--motion-base) var(--ease-in-out); }");
    expect(css).toContain(".side-navigation a[aria-current=\"page\"] { background: var(--color-nav-active);");
    expect(css).not.toContain(".side-navigation a[aria-current=\"page\"] { transform:");
  });

  it("keeps the evidence dialog and metadata usable at a 360px viewport", () => {
    const css = readFileSync(resolve(process.cwd(), "src/app/app.css"), "utf8");
    expect(css).toContain(".dialog-backdrop { position: fixed; z-index: 40; inset: 0; display: grid; place-items: center; padding: 1rem;");
    expect(css).toContain(".confirm-dialog { width: min(100%, 30rem); max-height: calc(100vh - 2rem); max-height: calc(100dvh - 2rem); overflow-y: auto;");
    expect(css).toContain(".dialog-close { position: sticky; bottom: 0; display: flex;");
    expect(css).toContain(".evidence-metadata { display: flex; min-width: 0; flex-wrap: wrap;");
    expect(css).toContain(".evidence-preview-content img { max-width: 100%; max-height: 60vh; object-fit: contain; }");
    expect(css).toContain(".field-input { width: 100%; min-height: 2.5rem;");
    expect(css).toContain(".photo-upload-button { justify-self: start; }");
    expect(css).toContain(".button { display: inline-flex; min-height: 2.5rem;");
  });

  it("renders oldest-first server labels and Kolkata dates without exposing payload fields", () => {
    const events: RunEventItem[] = [
      { id: "evt-2", label: "Second event from API", created_at: "2026-10-19T20:00:00Z", payload: { customer_text: "must not render" } },
      { id: "evt-1", label: "First event from API", created_at: "2026-10-19T19:00:00Z", payload: { prompt: "must not render" } },
      { id: "evt-offset", label: "Offset timestamp event", created_at: "2026-10-20T01:00:00+05:30", payload: {} },
      { id: "evt-3", label: "", created_at: "2026-10-19T21:00:00Z", payload: { tool_result: "must not render" } },
    ];
    render(<Timeline events={events} />);
    const labels = screen.getAllByText(/event from API|Offset timestamp event|Activity recorded/);
    expect(labels.map((label) => label.textContent)).toEqual([
      "First event from API",
      "Offset timestamp event",
      "Second event from API",
      "Activity recorded",
    ]);
    expect(screen.getByText("Oct 20, 2026, 12:30 AM")).toBeInTheDocument();
    expect(screen.getByText("Oct 20, 2026, 1:30 AM")).toBeInTheDocument();
    expect(screen.getByText("Oct 20, 2026, 2:30 AM")).toBeInTheDocument();
    expect(screen.queryByText(/must not render/)).not.toBeInTheDocument();
  });

  it("adds the active timeline ring only when the loaded ticket is active and visible", () => {
    const events: RunEventItem[] = [
      { id: "evt-1", label: "Current server event", created_at: "2026-10-19T19:00:00Z", payload: {} },
    ];
    const view = render(<Timeline events={events} activeRing />);
    expect(screen.getByText("Current server event").closest("li")?.querySelector(".timeline-dot")).toHaveClass("timeline-dot--active");
    view.rerender(<Timeline events={events} activeRing={false} />);
    expect(screen.getByText("Current server event").closest("li")?.querySelector(".timeline-dot")).not.toHaveClass("timeline-dot--active");
  });

  it.each([
    "received",
    "investigating",
    "awaiting_review",
    "processing",
    "resolved",
  ] as const)("shows the stepper for %s ticket status", (status) => {
    render(<Stepper status={status} statusText="Exact API status text." />);
    expect(screen.getByRole("list", { name: "Ticket progress" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Ticket status update" })).not.toBeInTheDocument();
  });

  it.each([
    ["needs_information", "Needs information"],
    ["waiting", "Waiting on return"],
    ["being_checked", "Being checked"],
    ["escalated", "Escalated"],
    ["not_approved", "Not approved"],
    ["not_eligible", "Not eligible"],
    ["failed", "Needs follow-up"],
  ] as const)("shows a status banner for %s ticket status", (status, label) => {
    render(<Stepper status={status} statusText="Exact API status text." />);
    expect(screen.getByRole("region", { name: "Ticket status update" })).toHaveTextContent(label);
    expect(screen.getByRole("region", { name: "Ticket status update" })).toHaveTextContent("Exact API status text.");
    expect(screen.queryByRole("list", { name: "Ticket progress" })).not.toBeInTheDocument();
  });

  it("escapes message and filename strings and passes API status text through", () => {
    const untrusted = '<img onerror="alert(1)">';
    const message: ReviewMessage = { body: untrusted, card_payload: null, card_type: null, created_at: "2026-10-19T19:00:00Z", sender_role: "customer" };
    render(<><ChatBubble message={message} /><ChatCard cardType="status_card" payload={{ title: "Status", status_text: "API supplied wording." }} /></>);
    expect(screen.getByText(untrusted)).toBeInTheDocument();
    expect(screen.getByText("API supplied wording.")).toBeInTheDocument();
    expect(document.querySelector("img")).not.toBeInTheDocument();
  });

  it("renders unknown saved card types as a safe fallback", () => {
    render(<ChatCard cardType="unrecognized_card" payload={{ status_text: "Do not trust this field." }} />);
    expect(screen.getByRole("region", { name: "Additional message details" })).toHaveTextContent("Additional details are unavailable.");
    expect(screen.queryByText("Do not trust this field.")).not.toBeInTheDocument();
  });

  it("renders a saved proposal amount through MoneyText without recalculating it", () => {
    render(<ChatCard cardType="refund_proposal" payload={{ amount_minor: 249900, currency: "INR", ticket_status: "investigating", status_text: "Checking your order and our return policy." }} />);
    expect(screen.getByText("₹2,499")).toBeInTheDocument();
    expect(screen.getByText("Checking your order and our return policy.")).toBeInTheDocument();
  });

  it("renders a customer filename as text and uses the safe preview URL helper", async () => {
    const item: EvidenceListItem = { id: "ev-1", kind: "photo", original_name: '<img onerror="x">.png', content_type: "image/png", size_bytes: 5, created_at: "2026-10-19T19:00:00Z" };
    const onDownload = vi.fn(async () => new Blob(["image"], { type: "image/png" }));
    const { unmount } = render(<EvidenceGrid items={[item]} ticketId="TKT-1" onDownload={onDownload} />);
    expect(screen.getByText(item.original_name)).toBeInTheDocument();
    expect(screen.getByText("image/png")).toBeInTheDocument();
    expect(screen.getByText("<0.1 KB")).toBeInTheDocument();
    expect(screen.getByText("Oct 20, 2026, 12:30 AM")).toBeInTheDocument();
    expect(document.querySelector("img")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Preview photo" }));
    expect(await screen.findByRole("dialog", { name: "Evidence preview" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download photo" })).toHaveClass("button--secondary");
    expect(onDownload).toHaveBeenCalledWith(item);
    unmount();
  });

  it("requires a reject reason, confirms approval, and replaces actions after expiry", () => {
    const onApprove = vi.fn();
    const onReject = vi.fn();
    const props = { checklist: [{ id: "order", label: "Order verified", complete: true }], expiresLabel: "Expires in 24 hours", state: "pending" as const, amountMinor: 249900, orderId: "ORD102", onApprove, onReject };
    const { rerender } = render(<DecisionPanel {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Add a reason before rejecting.");
    expect(onReject).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(screen.getByRole("alertdialog", { name: "Confirm approval" })).toHaveTextContent("ORD102");
    fireEvent.click(screen.getByRole("button", { name: "Approve request" }));
    expect(onApprove).toHaveBeenCalledOnce();
    rerender(<DecisionPanel {...props} state="expired" />);
    expect(screen.getByRole("heading", { name: "Expired" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("traps focus and closes the content dialog with Escape", async () => {
    function Harness() {
      const [open, setOpen] = useState(false);
      return <><button onClick={() => setOpen(true)}>Open photo</button><Dialog open={open} title="Photo" onClose={() => setOpen(false)}><a href="#photo">Download</a></Dialog></>;
    }
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "Open photo" });
    opener.focus();
    fireEvent.click(opener);
    expect(screen.getByRole("dialog", { name: "Photo" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(opener).toHaveFocus();
  });

  it("does not show a skeleton before 300ms and then exposes a busy status", () => {
    vi.useFakeTimers();
    render(<Skeleton label="Loading tickets" />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByRole("status", { name: "Loading tickets" })).toHaveAttribute("aria-busy", "true");
  });

  it("turns off catalog motion under reduced-motion media rules", () => {
    const css = readFileSync(resolve(process.cwd(), "src/app/app.css"), "utf8");
    const reducedMotion = css.split("@media (prefers-reduced-motion: reduce)").slice(1).join(" ");
    expect(reducedMotion).toContain(".status-chip--pulse");
    expect(reducedMotion).toContain(".toast");
    expect(reducedMotion).toContain(".timeline-item--arriving");
    expect(reducedMotion).toContain(".chat-bubble--arriving");
    expect(reducedMotion).toContain(".chat-card--arriving");
    expect(reducedMotion).toContain(".content-skeleton span");
  });
});
