import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useParams } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  AuthUserResponse,
  EvidenceListResponse,
  EvidenceResponse,
  MessageListResponse,
  OrderListResponse,
  OrderResponse,
  TicketDetailResponse,
  TicketListResponse,
} from "../../api/generated";
import { ApiError } from "../../api/client";
import {
  useCreateMessage,
  useCreateTicket,
  useDownloadEvidence,
  useEvidence,
  useMessages,
  useMe,
  useOrder,
  useOrders,
  useTicket,
  useTickets,
  useUploadEvidence,
} from "../../api/hooks";
import { ToastProvider } from "../../components/Toast";
import { ComplaintsPage } from "./tickets/ComplaintsPage";
import { CreateComplaintPage } from "./tickets/CreateComplaintPage";
import { TicketDetailPage } from "./tickets/TicketDetailPage";
import { DashboardPage } from "./dashboard/DashboardPage";
import { OrderDetailPage } from "./dashboard/OrderDetailPage";
import { OrdersPage } from "./dashboard/OrdersPage";
import { TICKET_STATUS_GROUPS } from "./tickets/statusGroups";

vi.mock("../../api/hooks", () => ({
  useCreateMessage: vi.fn(),
  useCreateTicket: vi.fn(),
  useDownloadEvidence: vi.fn(),
  useEvidence: vi.fn(),
  useMessages: vi.fn(),
  useMe: vi.fn(),
  useOrder: vi.fn(),
  useOrders: vi.fn(),
  useTicket: vi.fn(),
  useTickets: vi.fn(),
  useUploadEvidence: vi.fn(),
}));

const customer: AuthUserResponse = { id: "user-1", display_name: "Ananya Rao", role: "customer" };
const order: OrderResponse = {
  currency: "INR",
  delivered_at: "2026-10-20T10:24:00+05:30",
  display_id: "ORD102",
  estimated_delivery: null,
  items: [{ paid_amount_minor: 199900, product_name: "Wireless headphones", quantity: 1 }],
  paid_amount_minor: 249900,
  shipment_status: "delivered",
  status: "delivered",
};
const orderList: OrderListResponse = { items: [order], limit: 100, offset: 0, total: 42 };
const emptyOrders: OrderListResponse = { items: [], limit: 100, offset: 0, total: 0 };
const ticket: TicketDetailResponse = {
  category: "refund_request",
  created_at: "2026-10-20T10:24:00+05:30",
  display_id: "TKT-102",
  evidence: [{ kind: "photo", count: 1 }, { kind: "description", count: 1 }],
  order_id: "ORD102",
  status: "received",
  status_text: "We are reviewing your request.",
  summary: "Refund request for headphones",
  updated_at: "2026-10-20T10:24:00+05:30",
};
const emptyTickets: TicketListResponse = { items: [], limit: 20, offset: 0, total: 0 };
const populatedTickets: TicketListResponse = {
  items: [{
    category: "refund_request",
    created_at: "2026-10-20T10:24:00+05:30",
    display_id: "TKT-102",
    order_id: "ORD102",
    status: "received",
    status_text: "Received",
    summary: "Refund request for headphones",
    updated_at: "2026-10-20T10:24:00+05:30",
  }],
  limit: 20,
  offset: 0,
  total: 8,
};
const evidence: EvidenceResponse = {
  content_type: "image/png",
  created_at: "2026-10-20T10:24:00+05:30",
  id: "evidence-1",
  kind: "photo",
  original_name: "damage.png",
  size_bytes: 200,
};
const evidenceList: EvidenceListResponse = {
  items: [evidence],
  limit: 100,
  offset: 0,
  total: 1,
};
const messageList: MessageListResponse = {
  items: [
    { attachment_id: null, body: "Older message", card_payload: null, card_type: null, created_at: "2026-10-20T10:00:00Z", id: "message-1", sender_role: "customer" },
    { attachment_id: null, body: "Newer message", card_payload: null, card_type: null, created_at: "2026-10-20T11:00:00Z", id: "message-2", sender_role: "system" },
  ],
  limit: 500,
  offset: 0,
  total: 2,
};

function queryState<T>(data: T, overrides: Record<string, unknown> = {}) {
  return {
    data,
    error: null,
    isError: false,
    isPending: false,
    isSuccess: true,
    refetch: vi.fn(),
    ...overrides,
  };
}

function setSuccessDefaults() {
  vi.mocked(useMe).mockReturnValue(queryState(customer) as unknown as ReturnType<typeof useMe>);
  vi.mocked(useOrders).mockReturnValue(queryState(orderList) as unknown as ReturnType<typeof useOrders>);
  vi.mocked(useTickets).mockImplementation(() => queryState(populatedTickets) as unknown as ReturnType<typeof useTickets>);
  vi.mocked(useOrder).mockReturnValue(queryState(order) as unknown as ReturnType<typeof useOrder>);
  vi.mocked(useTicket).mockReturnValue(queryState(ticket) as unknown as ReturnType<typeof useTicket>);
  vi.mocked(useMessages).mockReturnValue(queryState(messageList) as unknown as ReturnType<typeof useMessages>);
  vi.mocked(useEvidence).mockReturnValue(queryState(evidenceList) as unknown as ReturnType<typeof useEvidence>);
  vi.mocked(useCreateTicket).mockReturnValue({ isPending: false, isSuccess: false, error: null, mutateAsync: vi.fn().mockResolvedValue({ ...ticket, display_id: "TKT-200" }) } as unknown as ReturnType<typeof useCreateTicket>);
  vi.mocked(useCreateMessage).mockReturnValue({ isPending: false, error: null, mutateAsync: vi.fn().mockResolvedValue(messageList.items[0]) } as unknown as ReturnType<typeof useCreateMessage>);
  vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync: vi.fn().mockResolvedValue(evidence) } as unknown as ReturnType<typeof useUploadEvidence>);
  vi.mocked(useDownloadEvidence).mockReturnValue({ mutateAsync: vi.fn().mockResolvedValue(new Blob(["photo"], { type: "image/png" })) } as unknown as ReturnType<typeof useDownloadEvidence>);
}

function renderPage(path: string, element: React.ReactNode) {
  return render(<ToastProvider><MemoryRouter initialEntries={[path]}><Routes>
    <Route path="/" element={element} />
    <Route path="/orders" element={element} />
    <Route path="/orders/:orderId" element={element} />
    <Route path="/complaints/new" element={element} />
    <Route path="/complaints" element={element} />
    <Route path="/complaints/:id" element={element} />
  </Routes></MemoryRouter></ToastProvider>);
}

function TicketDestination() {
  const { id } = useParams();
  return <h1>Ticket {id}</h1>;
}

beforeEach(() => {
  vi.clearAllMocks();
  setSuccessDefaults();
});

describe("customer screens", () => {
  it("shows dashboard counts from server totals, not the visible item count", () => {
    vi.mocked(useOrders).mockReturnValue(queryState({ ...orderList, total: 42 }) as unknown as ReturnType<typeof useOrders>);
    vi.mocked(useTickets).mockImplementation((query = {}) => {
      const total = query.status?.includes("resolved") ? 6 : query.status ? 23 : 1;
      return queryState({ ...populatedTickets, total }) as unknown as ReturnType<typeof useTickets>;
    });
    renderPage("/", <DashboardPage />);
    expect(screen.getByRole("heading", { name: "Hello, Ananya!" })).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByText("23")).toBeInTheDocument();
    expect(screen.getByText("6")).toBeInTheDocument();
    const openLabel = screen.getByText("Open complaints");
    const openIcon = openLabel.querySelector("svg");
    expect(openIcon).toHaveAttribute("aria-hidden", "true");
    expect(openIcon).toHaveClass("customer-stat-icon-neutral");
    expect(openIcon).not.toHaveClass(/danger|error|warning/u);
  });

  it("requests each complaint tab with its approved server-side filter", () => {
    renderPage("/complaints", <ComplaintsPage />);
    const filters = vi.mocked(useTickets).mock.calls.map(([query]) => query?.status ?? null);
    expect(filters).toContain(null);
    expect(filters).toContainEqual([...TICKET_STATUS_GROUPS.open]);
    expect(filters).toContainEqual(["awaiting_review"]);
    expect(filters).toContainEqual(["resolved"]);
    expect(screen.getByRole("tab", { name: "Open, 8" })).toBeInTheDocument();
  });

  it("opens saved conversation history as a read-only thread from the complaints list", () => {
    renderPage("/complaints", <ComplaintsPage />);
    expect(screen.getByRole("link", { name: "View saved conversation for TKT-102" })).toHaveAttribute(
      "href",
      "/complaints/TKT-102?view=history",
    );
  });

  it("loads saved history from the messages API without an input bar", () => {
    renderPage("/complaints/TKT-102?view=history", <TicketDetailPage />);
    expect(screen.getByRole("tab", { name: "Chat, 2" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Older message")).toBeInTheDocument();
    expect(useMessages).toHaveBeenCalledWith("TKT-102", { limit: 500, offset: 0 });
    expect(screen.queryByLabelText("Your message")).not.toBeInTheDocument();
    expect(screen.queryByText("There is no agent reply in this phase.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send message" })).not.toBeInTheDocument();
  });

  it.each([
    ["dashboard", "/", <DashboardPage key="dashboard" />],
    ["orders", "/orders", <OrdersPage key="orders" />],
    ["complaints", "/complaints", <ComplaintsPage key="complaints" />],
  ])("shows an empty state on the %s screen", (_name, path, element) => {
    vi.mocked(useOrders).mockReturnValue(queryState(emptyOrders) as unknown as ReturnType<typeof useOrders>);
    vi.mocked(useTickets).mockReturnValue(queryState(emptyTickets) as unknown as ReturnType<typeof useTickets>);
    renderPage(path, element);
    expect(screen.getAllByRole("heading", { name: /no orders|no complaints/i }).length).toBeGreaterThan(0);
  });

  it("shows an empty order picker and empty ticket conversation from server responses", () => {
    vi.mocked(useOrders).mockReturnValue(queryState(emptyOrders) as unknown as ReturnType<typeof useOrders>);
    const createView = renderPage("/complaints/new", <CreateComplaintPage />);
    expect(screen.getByRole("heading", { name: "No orders available" })).toBeInTheDocument();
    createView.unmount();

    vi.mocked(useMessages).mockReturnValue(queryState({ ...messageList, items: [], total: 0 }) as unknown as ReturnType<typeof useMessages>);
    vi.mocked(useEvidence).mockReturnValue(queryState({ ...evidenceList, items: [], total: 0 }) as unknown as ReturnType<typeof useEvidence>);
    vi.mocked(useTicket).mockReturnValue(queryState({ ...ticket, evidence: [] }) as unknown as ReturnType<typeof useTicket>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Chat, 0" }));
    expect(screen.getByRole("heading", { name: "No messages yet" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 0" }));
    expect(screen.getByText("0 photos saved on this ticket.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "No photos yet" })).toBeInTheDocument();
  });

  it("populates the complaint order picker only from the signed-in customer's orders query", () => {
    renderPage("/complaints/new", <CreateComplaintPage />);
    const orderPicker = screen.getByLabelText("Order") as HTMLSelectElement;
    expect([...orderPicker.options].map((option) => option.value)).toEqual(["", "ORD102"]);
    expect(useOrders).toHaveBeenCalledWith({ limit: 100, offset: 0 });
  });

  it("shows order details with amounts and shipment fields straight from the API", () => {
    renderPage("/orders/ORD102", <OrderDetailPage />);
    expect(screen.getByRole("heading", { name: "Order ORD102" })).toBeInTheDocument();
    expect(screen.getByText("₹2,499")).toBeInTheDocument();
    expect(screen.getByText("₹1,999")).toBeInTheDocument();
    expect(screen.getAllByText("Delivered")).toHaveLength(2);
  });

  it.each([403, 404])("uses the neutral record page for HTTP %i without leaking error detail", (status) => {
    const errorCode = status === 403 ? "FORBIDDEN" : "not_found";
    vi.mocked(useOrder).mockReturnValue(queryState(undefined, { data: undefined, error: new ApiError(errorCode, "private server detail", status), isError: true }) as unknown as ReturnType<typeof useOrder>);
    renderPage("/orders/ORD999", <OrderDetailPage />);
    expect(screen.getByRole("heading", { name: "We couldn’t find that." })).toBeInTheDocument();
    expect(screen.getByText("This page may not exist or may not be available to your account.")).toBeInTheDocument();
    expect(screen.queryByText("private server detail")).not.toBeInTheDocument();
  });

  it("uses the same neutral page for a missing or foreign ticket", () => {
    vi.mocked(useTicket).mockReturnValue(queryState(undefined, { data: undefined, error: new ApiError("not_found", "private server detail", 404), isError: true }) as unknown as ReturnType<typeof useTicket>);
    renderPage("/complaints/TKT-999", <TicketDetailPage />);
    expect(screen.getByRole("heading", { name: "We couldn’t find that." })).toBeInTheDocument();
    expect(screen.queryByText("private server detail")).not.toBeInTheDocument();
  });

  it("shows a retry panel when an order list request fails", () => {
    vi.mocked(useOrders).mockReturnValue(queryState(undefined, { data: undefined, isError: true }) as unknown as ReturnType<typeof useOrders>);
    renderPage("/orders", <OrdersPage />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows a delayed loading skeleton after 300 ms", async () => {
    vi.mocked(useOrder).mockReturnValue(queryState(undefined, { data: undefined, isPending: true }) as unknown as ReturnType<typeof useOrder>);
    renderPage("/orders/ORD102", <OrderDetailPage />);
    expect(screen.queryByRole("status", { name: "Loading order details" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("status", { name: "Loading order details" })).toBeInTheDocument(), { timeout: 500 });
  });

  it.each([
    ["dashboard", "/", <DashboardPage key="dashboard" />, "Loading dashboard"],
    ["orders", "/orders", <OrdersPage key="orders" />, "Loading orders"],
    ["order details", "/orders/ORD102", <OrderDetailPage key="order" />, "Loading order details"],
    ["complaints", "/complaints", <ComplaintsPage key="complaints" />, "Loading complaints"],
    ["new complaint", "/complaints/new", <CreateComplaintPage key="create" />, "Loading your orders"],
    ["ticket details", "/complaints/TKT-102", <TicketDetailPage key="ticket" />, "Loading complaint details"],
  ])("delays the %s loading skeleton by 300 ms", (_name, path, element, label) => {
    vi.useFakeTimers();
    const pending = queryState(undefined, { data: undefined, isPending: true });
    vi.mocked(useMe).mockReturnValue(pending as unknown as ReturnType<typeof useMe>);
    vi.mocked(useOrders).mockReturnValue(pending as unknown as ReturnType<typeof useOrders>);
    vi.mocked(useTickets).mockReturnValue(pending as unknown as ReturnType<typeof useTickets>);
    vi.mocked(useOrder).mockReturnValue(pending as unknown as ReturnType<typeof useOrder>);
    vi.mocked(useTicket).mockReturnValue(pending as unknown as ReturnType<typeof useTicket>);
    vi.mocked(useMessages).mockReturnValue(pending as unknown as ReturnType<typeof useMessages>);
    const view = renderPage(path, element);
    expect(screen.queryByRole("status", { name: label })).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByRole("status", { name: label })).toBeInTheDocument();
    view.unmount();
    vi.useRealTimers();
  });

  it.each([
    ["dashboard", "/", <DashboardPage key="dashboard" />, "orders"],
    ["orders", "/orders", <OrdersPage key="orders" />, "orders"],
    ["order details", "/orders/ORD102", <OrderDetailPage key="order" />, "order"],
    ["complaints", "/complaints", <ComplaintsPage key="complaints" />, "tickets"],
    ["new complaint", "/complaints/new", <CreateComplaintPage key="create" />, "orders"],
    ["ticket details", "/complaints/TKT-102", <TicketDetailPage key="ticket" />, "ticket"],
  ])("shows a retry panel when the %s data request fails", (_name, path, element, source) => {
    const failed = queryState(undefined, { data: undefined, error: new Error("offline"), isError: true });
    if (source === "orders") vi.mocked(useOrders).mockReturnValue(failed as unknown as ReturnType<typeof useOrders>);
    if (source === "order") vi.mocked(useOrder).mockReturnValue(failed as unknown as ReturnType<typeof useOrder>);
    if (source === "tickets") vi.mocked(useTickets).mockReturnValue(failed as unknown as ReturnType<typeof useTickets>);
    if (source === "ticket") vi.mocked(useTicket).mockReturnValue(failed as unknown as ReturnType<typeof useTicket>);
    renderPage(path, element);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("validates a complaint form and redirects after a successful create", async () => {
    const mutateAsync = vi.fn().mockResolvedValue({ ...ticket, display_id: "TKT-200" });
    vi.mocked(useCreateTicket).mockReturnValue({ isPending: false, isSuccess: false, error: null, mutateAsync } as unknown as ReturnType<typeof useCreateTicket>);
    render(<ToastProvider><MemoryRouter initialEntries={["/complaints/new"]}><Routes>
      <Route path="/complaints/new" element={<CreateComplaintPage />} />
      <Route path="/complaints/:id" element={<TicketDestination />} />
    </Routes></MemoryRouter></ToastProvider>);
    fireEvent.change(screen.getByLabelText("Order"), { target: { value: "ORD102" } });
    fireEvent.submit(screen.getByRole("button", { name: "Send complaint" }).closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a message");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Please check my order." } });
    fireEvent.submit(screen.getByRole("button", { name: "Send complaint" }).closest("form")!);
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ category: "order_status", order_id: "ORD102", message: "Please check my order." }));
    expect(await screen.findByRole("heading", { name: "Ticket TKT-200" })).toBeInTheDocument();
  });

  it("prevents a second complaint submit while the first is pending", async () => {
    let finish: ((value: typeof ticket) => void) | undefined;
    const mutateAsync = vi.fn(() => new Promise<typeof ticket>((resolve) => { finish = resolve; }));
    vi.mocked(useCreateTicket).mockReturnValue({ isPending: false, isSuccess: false, error: null, mutateAsync } as unknown as ReturnType<typeof useCreateTicket>);
    renderPage("/complaints/new", <CreateComplaintPage />);
    fireEvent.change(screen.getByLabelText("Order"), { target: { value: "ORD102" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Please help." } });
    const form = screen.getByRole("button", { name: "Send complaint" }).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
    finish?.(ticket);
  });

  it("shows messages in API order and posts through the message hook", async () => {
    const mutateAsync = vi.fn().mockResolvedValue(messageList.items[0]);
    vi.mocked(useCreateMessage).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useCreateMessage>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Chat, 2" }));
    const displayed = screen.getAllByRole("listitem").map((item) => item.textContent);
    expect(displayed[0]).toContain("Older message");
    expect(displayed[1]).toContain("Newer message");
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "A follow-up question" } });
    fireEvent.submit(screen.getByRole("button", { name: "Send message" }).closest("form")!);
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledWith({ body: "A follow-up question" }));
  });

  it("escapes a malicious message string and treats it as plain text", () => {
    const malicious = '<img onerror="alert(1)">';
    vi.mocked(useMessages).mockReturnValue(queryState({ ...messageList, items: [{ ...messageList.items[0]!, body: malicious }] }) as unknown as ReturnType<typeof useMessages>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Chat, 2" }));
    expect(screen.getByText(malicious)).toBeInTheDocument();
    expect(document.querySelector("img[onerror]")).not.toBeInTheDocument();
  });

  it("rejects an unsupported evidence file type before calling the upload hook", async () => {
    const mutateAsync = vi.fn();
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    const file = new File(["text"], "notes.txt", { type: "text/plain" });
    fireEvent.change(screen.getByLabelText("Photo", { exact: true }), { target: { files: [file] } });
    fireEvent.submit(screen.getByRole("button", { name: "Upload photo" }).closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose a JPEG or PNG photo.");
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("keeps upload disabled until a supported file is selected", () => {
    const mutateAsync = vi.fn();
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    const button = screen.getByRole("button", { name: "Upload photo" });
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it("clears the selection after success so another click cannot upload it again", async () => {
    const mutateAsync = vi.fn().mockResolvedValue(evidence);
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    const input = screen.getByLabelText("Photo", { exact: true }) as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["photo"], "photo.png", { type: "image/png" })] } });
    const button = screen.getByRole("button", { name: "Upload photo" });
    fireEvent.click(button);
    expect(button).toHaveClass("button--primary", "photo-upload-button");
    await waitFor(() => expect(mutateAsync).toHaveBeenCalledOnce());
    await waitFor(() => expect(input.value).toBe(""));
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(mutateAsync).toHaveBeenCalledOnce();
  });

  it("sends one request when upload is double-clicked while pending", async () => {
    let finishUpload: (() => void) | undefined;
    const mutateAsync = vi.fn(() => new Promise((resolve) => { finishUpload = () => resolve(evidence); }));
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    fireEvent.change(screen.getByLabelText("Photo", { exact: true }), { target: { files: [new File(["photo"], "photo.png", { type: "image/png" })] } });
    const button = screen.getByRole("button", { name: "Upload photo" });
    fireEvent.click(button);
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(mutateAsync).toHaveBeenCalledOnce();
    await act(async () => { finishUpload?.(); });
    await waitFor(() => expect(button).toBeDisabled());
  });

  it("lists saved photos after refresh and revokes safe previews on unmount", async () => {
    const hostileName = '<img onerror="alert(1)">.png';
    vi.mocked(useEvidence).mockReturnValue(queryState({
      ...evidenceList,
      items: [{ ...evidence, original_name: hostileName }],
    }) as unknown as ReturnType<typeof useEvidence>);
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:saved-photo");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    const view = renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    expect(await screen.findByText(hostileName)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Preview photo" }));
    expect(await screen.findByRole("img", { name: `${hostileName} for ticket TKT-102` })).toBeInTheDocument();
    expect(document.querySelector("img[onerror]")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download photo" })).toHaveAttribute("download", "evidence");
    expect(useDownloadEvidence).toHaveBeenCalledWith("TKT-102");
    view.unmount();
    expect(createUrl).toHaveBeenCalledWith(expect.any(Blob));
    expect(revokeUrl).toHaveBeenCalledWith("blob:saved-photo");
  });

  it("revokes the evidence preview URL when the preview dialog closes", async () => {
    const createUrl = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:close-photo");
    const revokeUrl = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    fireEvent.click(screen.getByRole("button", { name: "Preview photo" }));
    expect(await screen.findByRole("dialog", { name: "Evidence preview" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(revokeUrl).toHaveBeenCalledWith("blob:close-photo"));
    expect(createUrl).toHaveBeenCalledWith(expect.any(Blob));
  });

  it("renders saved chat cards and proposal amounts from message fields", () => {
    vi.mocked(useMessages).mockReturnValue(queryState({
      ...messageList,
      items: [{ ...messageList.items[0]!, card_type: "refund_proposal", card_payload: { amount_minor: 249900, currency: "INR", ticket_status: "investigating", status_text: "Checking your order and our return policy." } }],
    }) as unknown as ReturnType<typeof useMessages>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Chat, 2" }));
    expect(screen.getByText("₹2,499")).toBeInTheDocument();
    expect(screen.getByText("Checking your order and our return policy.")).toBeInTheDocument();
  });

  it("shows the saved in-transit shipment card with the Info tone", () => {
    vi.mocked(useMessages).mockReturnValue(queryState({
      ...messageList,
      items: [{ ...messageList.items[0]!, card_type: "order_card", card_payload: { amount_minor: 249900, currency: "INR", order_id: "ORD102", product_name: "Wireless headphones", shipment_status: "in_transit", ticket_status: "investigating", status_text: "Shipment status supplied by the API." } }],
    }) as unknown as ReturnType<typeof useMessages>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Chat, 2" }));
    const shipment = screen.getByText("In transit").closest(".status-chip");
    expect(shipment).toHaveClass("status-chip--info");
    expect(shipment).not.toHaveClass("status-chip--danger");
  });

  it("shows determinate upload progress and treats the 5 MB limit as advisory", async () => {
    vi.mocked(useMessages).mockReturnValue(queryState({
      ...messageList,
      items: [{ ...messageList.items[0]!, card_type: "upload_request", card_payload: { required_kind: "photo", max_size_bytes: 5242880, allowed_types: ["image/jpeg", "image/png"], ticket_status: "needs_information", status_text: "Please add a photo." } }],
    }) as unknown as ReturnType<typeof useMessages>);
    let finishUpload: (() => void) | undefined;
    const mutateAsync = vi.fn((input: { onProgress?: (percent: number) => void }) => new Promise((resolve) => {
      input.onProgress?.(37);
      finishUpload = () => resolve(evidence);
    }));
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Chat, 2" }));
    const largePhoto = new File([new Uint8Array(5 * 1024 * 1024 + 1)], "large.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Photo", { exact: true }), { target: { files: [largePhoto] } });
    expect(screen.getByText(/over the 5 MB guide/u)).toBeInTheDocument();
    fireEvent.submit(screen.getByRole("button", { name: "Upload photo" }).closest("form")!);
    await waitFor(() => expect(screen.getByLabelText("Uploading photo")).toHaveAttribute("value", "37"));
    expect(mutateAsync).toHaveBeenCalled();
    await act(async () => { finishUpload?.(); });
  });

  it("maps evidence server error codes to fixed friendly text", async () => {
    const mutateAsync = vi.fn().mockRejectedValue(new ApiError("INVALID_EVIDENCE", "raw server detail", 400));
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    const file = new File(["photo"], "photo.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Photo", { exact: true }), { target: { files: [file] } });
    fireEvent.submit(screen.getByRole("button", { name: "Upload photo" }).closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("This photo did not meet the upload requirements.");
    expect(screen.queryByText("raw server detail")).not.toBeInTheDocument();
  });

  it("does not display unrecognized server upload error text", async () => {
    const mutateAsync = vi.fn().mockRejectedValue(new ApiError("UNEXPECTED_UPLOAD_ERROR", "sensitive backend details", 422));
    vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync } as unknown as ReturnType<typeof useUploadEvidence>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Evidence, 1" }));
    const file = new File(["photo"], "photo.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Photo", { exact: true }), { target: { files: [file] } });
    fireEvent.submit(screen.getByRole("button", { name: "Upload photo" }).closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("The server could not accept this photo.");
    expect(screen.queryByText("sensitive backend details")).not.toBeInTheDocument();
  });

  it("shows Timeline as an honest empty state", () => {
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(screen.getByRole("heading", { name: "Activity will appear here as your request progresses" })).toBeInTheDocument();
  });

  it("renders server status text verbatim and does not invent a next-step note", () => {
    const view = renderPage("/complaints/TKT-102", <TicketDetailPage />);
    expect(screen.getByText("We are reviewing your request.")).toBeInTheDocument();
    view.unmount();
    vi.mocked(useTicket).mockReturnValue(queryState({ ...ticket, status_text: null }) as unknown as ReturnType<typeof useTicket>);
    renderPage("/complaints/TKT-102", <TicketDetailPage />);
    expect(screen.queryByText("What happens next")).not.toBeInTheDocument();
  });
});
