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
  it("renders timeline labels from API events and date values", () => {
    const events: RunEventItem[] = [{ id: "evt-1", label: "API supplied label", created_at: "2026-10-19T19:00:00Z", payload: {} }];
    render(<Timeline events={events} />);
    expect(screen.getByText("API supplied label")).toBeInTheDocument();
    expect(screen.getByText("Oct 20, 2026, 12:30 AM")).toBeInTheDocument();
  });

  it("shows branch status text exactly as supplied by the API", () => {
    render(<Stepper status="escalated" statusText="API status sentence." />);
    expect(screen.getByRole("region", { name: "Escalated" })).toHaveTextContent("API status sentence.");
  });

  it("escapes message and filename strings and passes API status text through", () => {
    const untrusted = '<img onerror="alert(1)">';
    const message: ReviewMessage = { body: untrusted, card_payload: null, card_type: null, created_at: "2026-10-19T19:00:00Z", sender_role: "customer" };
    render(<><ChatBubble message={message} /><ChatCard cardType="status" payload={{ title: "Status", status_text: "API supplied wording." }} /></>);
    expect(screen.getByText(untrusted)).toBeInTheDocument();
    expect(screen.getByText("API supplied wording.")).toBeInTheDocument();
    expect(document.querySelector("img")).not.toBeInTheDocument();
  });

  it("renders a customer filename as text and uses the safe preview URL helper", async () => {
    const item: EvidenceListItem = { id: "ev-1", kind: "photo", original_name: '<img onerror="x">.png', content_type: "image/png", size_bytes: 5, created_at: "2026-10-19T19:00:00Z" };
    const onDownload = vi.fn(async () => new Blob(["image"], { type: "image/png" }));
    const { unmount } = render(<EvidenceGrid items={[item]} ticketId="TKT-1" onDownload={onDownload} />);
    expect(screen.getByText(item.original_name)).toBeInTheDocument();
    expect(document.querySelector("img")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Preview photo" }));
    expect(await screen.findByRole("dialog", { name: "Evidence preview" })).toBeInTheDocument();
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
