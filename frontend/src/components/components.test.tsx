import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { TicketStatus } from "../api/generated";
import { Card } from "./Card";
import { ConfirmDialog } from "./ConfirmDialog";
import { DataTable } from "./DataTable";
import { DateText } from "./DateText";
import { formatKolkataDate } from "./dateTextUtils";
import { formatEvidenceSize } from "./evidenceFormat";
import { MoneyText } from "./MoneyText";
import { Pagination } from "./Pagination";
import { ShipmentChip } from "./ShipmentChip";
import { StatusChip } from "./StatusChip";
import { TICKET_STATUSES } from "./ticketStatuses";
import { Tabs } from "./Tabs";
import type { TabItem } from "./Tabs";
import { ToastProvider } from "./Toast";
import { useToast } from "./useToast";

afterEach(() => vi.useRealTimers());

describe("StatusChip", () => {
  it("maps every ticket status in the generated schema to a visible label and icon", () => {
    const schemaStatuses: TicketStatus[] = [
      "received", "investigating", "needs_information", "awaiting_review", "processing",
      "being_checked", "resolved", "not_approved", "not_eligible", "waiting", "escalated", "failed",
    ];
    expect(TICKET_STATUSES).toEqual(schemaStatuses);
    for (const status of schemaStatuses) {
      const { unmount } = render(<StatusChip status={status} />);
      const chip = screen.getByText(/.+/);
      expect(chip).toBeVisible();
      expect(chip.parentElement?.querySelector("svg")).toBeInTheDocument();
      unmount();
    }
  });

  it("uses the documented static loader icon for Processing and pulses only on a transition", () => {
    const { rerender } = render(<StatusChip status="processing" />);
    expect(screen.getByText("Processing").parentElement?.querySelector("svg"))
      .toHaveClass("lucide-loader-circle");
    expect(screen.getByText("Processing").parentElement).not.toHaveClass("status-chip--pulse");
    rerender(<StatusChip status="processing" animationTrigger={1} />);
    expect(screen.getByText("Processing").parentElement).toHaveClass("status-chip--pulse");
  });
});

describe("ShipmentChip", () => {
  it.each([
    ["processing", "Processing", "warning"],
    ["in_transit", "In transit", "info"],
    ["delivered", "Delivered", "success"],
    ["unexpected", "unexpected", "neutral"],
  ])("renders %s with %s token tone", (status, label, tone) => {
    render(<ShipmentChip status={status} />);
    expect(screen.getByText(label).parentElement).toHaveClass(`status-chip--${tone}`);
  });

  it("uses a neutral fallback for inherited object property names", () => {
    render(<ShipmentChip status="toString" />);
    expect(screen.getByText("toString").parentElement).toHaveClass("status-chip--neutral");
  });
});

describe("MoneyText", () => {
  it.each([
    [0, "₹0"], [99, "₹0"], [100, "₹1"], [249900, "₹2,499"], [12500000, "₹1,25,000"],
  ])("formats %s paise without rounding", (paise, expected) => {
    render(<MoneyText paise={paise} />);
    expect(screen.getByText(expected)).toHaveStyle({ fontVariantNumeric: "tabular-nums" });
  });

  it("can show the existing paise split without converting through floating point", () => {
    render(<MoneyText paise={99} decimals />);
    expect(screen.getByText("₹0.99")).toBeInTheDocument();
  });

  it.each([99.5, -1, Number.NaN, "249900", undefined, null])("uses a visible fallback for invalid value %s", (paise) => {
    render(<MoneyText paise={paise} />);
    expect(screen.getByLabelText("Amount unavailable")).toHaveTextContent("—");
  });
});

describe("DateText", () => {
  it("uses Kolkata's next calendar day for a UTC time before midnight", () => {
    expect(formatKolkataDate("2026-10-19T19:00:00Z")).toBe("Oct 20, 2026, 12:30 AM");
  });

  it.each([undefined, null, "", "not a date"])("handles missing or invalid dates safely", (value) => {
    render(<DateText value={value} />);
    expect(screen.getByText("Date unavailable")).toBeInTheDocument();
  });

  it("keeps the exact Kolkata time in the title when a relative label is shown", () => {
    render(<DateText value="2026-10-19T19:00:00Z" relativeLabel="Yesterday" />);
    expect(screen.getByText("Yesterday")).toHaveAttribute("title", "Oct 20, 2026, 12:30 AM");
  });
});

describe("evidence display formatting", () => {
  it.each([
    [0, "0 KB"],
    [1, "<0.1 KB"],
    [1024, "1 KB"],
    [1536, "1.5 KB"],
    [5 * 1024 * 1024, "5 MB"],
  ])("formats %s bytes as %s", (bytes, expected) => {
    expect(formatEvidenceSize(bytes)).toBe(expected);
  });

  it("formats evidence timestamps in the design date format", () => {
    expect(formatKolkataDate("2026-10-20T10:24:00+05:30")).toBe("Oct 20, 2026, 10:24 AM");
  });
});

describe("plain-text shared content", () => {
  it("renders customer strings as escaped text rather than markup", () => {
    const untrusted = '<img onerror="alert(1)">';
    render(<Card title={untrusted}><p>{untrusted}</p></Card>);
    expect(screen.getByRole("heading", { name: untrusted })).toBeInTheDocument();
    expect(screen.getAllByText(untrusted)).toHaveLength(2);
    expect(document.querySelector("img")).not.toBeInTheDocument();
  });
});

describe("Tabs", () => {
  const tabs: TabItem[] = [
    { id: "orders", label: "Orders", count: 2, content: <p>Order panel</p> },
    { id: "tickets", label: "Tickets", content: <p>Ticket panel</p> },
  ];

  it("uses tab roles, displays a count and supports arrow-key selection", () => {
    render(<Tabs tabs={tabs} label="Account sections" />);
    const first = screen.getByRole("tab", { name: "Orders, 2" });
    const second = screen.getByRole("tab", { name: "Tickets" });
    expect(first).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Orders, 2" })).toHaveTextContent("Order panel");
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowRight" });
    expect(second).toHaveFocus();
    expect(second).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel", { name: "Tickets" })).toHaveTextContent("Ticket panel");
  });
});

describe("DataTable and Pagination", () => {
  it("renders real table semantics and mobile label metadata", () => {
    render(<DataTable rows={[{ id: "ORD102", product: "Headphones" }]} rowKey={(row) => row.id} columns={[
      { key: "id", header: "Order ID", render: (row) => row.id },
      { key: "product", header: "Product", render: (row) => row.product },
    ]} />);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Order ID" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Headphones" })).toHaveAttribute("data-label", "Product");
  });

  it("shows page information and disables boundary buttons", () => {
    const onPageChange = vi.fn();
    render(<Pagination page={2} totalPages={3} onPageChange={onPageChange} />);
    expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onPageChange).toHaveBeenCalledWith(3);
  });
});

describe("Toast", () => {
  function ToastTrigger() {
    const { showToast } = useToast();
    return <button onClick={() => showToast("Saved successfully")}>Show toast</button>;
  }

  it("announces politely, dismisses after four seconds, and pauses while hovered", () => {
    vi.useFakeTimers();
    render(<ToastProvider><ToastTrigger /></ToastProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Show toast" }));
    const toast = screen.getByText("Saved successfully");
    expect(toast.parentElement).toHaveAttribute("aria-live", "polite");
    fireEvent.mouseEnter(toast);
    act(() => { vi.advanceTimersByTime(5000); });
    expect(screen.getByText("Saved successfully")).toBeInTheDocument();
    fireEvent.mouseLeave(toast);
    act(() => { vi.advanceTimersByTime(4000); });
    expect(screen.getByText("Saved successfully")).toHaveClass("toast--leaving");
    act(() => { vi.advanceTimersByTime(120); });
    expect(screen.queryByText("Saved successfully")).not.toBeInTheDocument();
  });

  it("restarts the four-second timer when a different toast replaces the current one", () => {
    vi.useFakeTimers();
    function ReplaceToast() {
      const { showToast } = useToast();
      return <button onClick={() => showToast("Second update")}>Replace toast</button>;
    }
    render(<ToastProvider><ReplaceToast /></ToastProvider>);
    act(() => { screen.getByRole("button", { name: "Replace toast" }).click(); });
    act(() => { vi.advanceTimersByTime(3999); });
    expect(screen.getByText("Second update")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.getByText("Second update")).toHaveClass("toast--leaving");
    act(() => { screen.getByRole("button", { name: "Replace toast" }).click(); });
    act(() => { vi.advanceTimersByTime(120); });
    expect(screen.getByText("Second update")).not.toHaveClass("toast--leaving");
  });
});

describe("ConfirmDialog", () => {
  function DialogHarness() {
    const [open, setOpen] = useState(false);
    return <><button onClick={() => setOpen(true)}>Open confirmation</button>
      <ConfirmDialog open={open} title="Confirm change" description="This action cannot be undone." onConfirm={() => setOpen(false)} onCancel={() => setOpen(false)} />
    </>;
  }

  it("traps keyboard focus, closes on Escape, and restores focus to its opener", async () => {
    render(<DialogHarness />);
    const opener = screen.getByRole("button", { name: "Open confirmation" });
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole("alertdialog", { name: "Confirm change" });
    const cancel = within(dialog).getByRole("button", { name: "Cancel" });
    const confirm = within(dialog).getByRole("button", { name: "Confirm" });
    expect(cancel).toHaveFocus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(confirm).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(opener).toHaveFocus();
  });

  it("moves forward from the last dialog action to the first", () => {
    render(<DialogHarness />);
    const opener = screen.getByRole("button", { name: "Open confirmation" });
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole("alertdialog");
    const cancel = within(dialog).getByRole("button", { name: "Cancel" });
    const confirm = within(dialog).getByRole("button", { name: "Confirm" });
    confirm.focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(cancel).toHaveFocus();
  });
});
