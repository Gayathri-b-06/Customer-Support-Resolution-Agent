import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AuthUserResponse } from "../api/generated";
import { ApiError } from "../api/client";
import { useApproval, useCreateMessage, useCreateTicket, useDownloadEvidence, useLogin, useLogout, useMe, useMessages, useOrder, useOrders, usePolicies, usePolicyDetail, useReviewerQueue, useReviewerTickets, useTicket, useTickets, useUploadEvidence } from "../api/hooks";
import { safeReturnTarget } from "../features/auth/routeSafety";
import { AppRoutes } from "./router";
import { PLACEHOLDER_ROUTES } from "./routes";

vi.mock("../api/hooks", () => ({
  useCreateMessage: vi.fn(), useCreateTicket: vi.fn(), useDownloadEvidence: vi.fn(), useEvidence: vi.fn(),
  useApproval: vi.fn(), useCreateReviewerNote: vi.fn(), useDecideApproval: vi.fn(), useEscalation: vi.fn(),
  usePolicies: vi.fn(), usePolicyDetail: vi.fn(),
  useReviewerTickets: vi.fn(),
  useLogin: vi.fn(), useLogout: vi.fn(), useMe: vi.fn(), useMessages: vi.fn(), useReviewerQueue: vi.fn(),
  useOrder: vi.fn(), useOrders: vi.fn(), useTicket: vi.fn(), useTickets: vi.fn(), useUploadEvidence: vi.fn(),
}));

const customer: AuthUserResponse = { id: "customer-1", display_name: "Ananya Rao", role: "customer" };
const reviewer: AuthUserResponse = { id: "reviewer-1", display_name: "Reena Rao", role: "reviewer" };
const unauthorized = {
  data: undefined,
  error: new ApiError("UNAUTHORIZED", "Not signed in.", 401),
  isPending: false,
  refetch: vi.fn(),
};

function setUser(user: AuthUserResponse | undefined) {
  vi.mocked(useMe).mockReturnValue((user === undefined
    ? unauthorized
    : { data: user, error: null, isPending: false, refetch: vi.fn() }) as unknown as ReturnType<typeof useMe>);
}

function renderAt(path: string, user: AuthUserResponse | null = customer, state?: unknown) {
  setUser(user ?? undefined);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const entry = state === undefined ? path : { pathname: path, state };
  const view = render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[entry]}><AppRoutes /></MemoryRouter></QueryClientProvider>);
  return { client, ...view };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useLogin).mockReturnValue({ isPending: false, mutateAsync: vi.fn() } as unknown as ReturnType<typeof useLogin>);
  vi.mocked(useLogout).mockReturnValue({ mutateAsync: vi.fn().mockResolvedValue(undefined) } as unknown as ReturnType<typeof useLogout>);
  const query = { data: { items: [], total: 0, limit: 100, offset: 0 }, error: null, isError: false, isPending: false, refetch: vi.fn() };
  vi.mocked(useOrders).mockReturnValue(query as unknown as ReturnType<typeof useOrders>);
  vi.mocked(useTickets).mockReturnValue(query as unknown as ReturnType<typeof useTickets>);
  vi.mocked(useReviewerQueue).mockImplementation((tab) => ({
    data: { items: [], limit: 20, offset: 0, tab, total: 0 },
    error: null,
    isPending: false,
    refetch: vi.fn(),
  } as unknown as ReturnType<typeof useReviewerQueue>));
  vi.mocked(useReviewerTickets).mockReturnValue({ data: { items: [], limit: 25, offset: 0, total: 0 }, error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof useReviewerTickets>);
  vi.mocked(usePolicies).mockReturnValue({ data: [{ document_key: "refund-eligibility", version: "v2", category: "refund_request", effective_from: "2025-01-01T00:00:00Z", effective_to: null, rule_params: {} }], error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicies>);
  vi.mocked(usePolicyDetail).mockReturnValue({ data: undefined, error: null, isError: false, isPending: false, refetch: vi.fn() } as unknown as ReturnType<typeof usePolicyDetail>);
  vi.mocked(useOrder).mockReturnValue({ ...query, data: { currency: "INR", delivered_at: null, display_id: "ORD102", estimated_delivery: null, items: [], paid_amount_minor: 0, shipment_status: "unknown", status: "unknown" } } as unknown as ReturnType<typeof useOrder>);
  vi.mocked(useTicket).mockReturnValue({ ...query, data: { category: "order_status", created_at: "2026-10-20T00:00:00Z", display_id: "TKT-102", evidence: [], order_id: "ORD102", status: "received", status_text: null, summary: "", updated_at: "2026-10-20T00:00:00Z" } } as unknown as ReturnType<typeof useTicket>);
  vi.mocked(useMessages).mockReturnValue({ ...query, data: { items: [], total: 0, limit: 200, offset: 0 } } as unknown as ReturnType<typeof useMessages>);
  vi.mocked(useCreateTicket).mockReturnValue({ isPending: false, isSuccess: false, error: null, mutateAsync: vi.fn() } as unknown as ReturnType<typeof useCreateTicket>);
  vi.mocked(useCreateMessage).mockReturnValue({ isPending: false, error: null, mutateAsync: vi.fn() } as unknown as ReturnType<typeof useCreateMessage>);
  vi.mocked(useUploadEvidence).mockReturnValue({ isPending: false, error: null, mutateAsync: vi.fn() } as unknown as ReturnType<typeof useUploadEvidence>);
  vi.mocked(useDownloadEvidence).mockReturnValue({ mutateAsync: vi.fn() } as unknown as ReturnType<typeof useDownloadEvidence>);
  setUser(customer);
});

afterEach(() => vi.useRealTimers());

describe("authenticated app shell and route guards", () => {
  it("keeps shell scrolling in main while the header and sidebar fill the viewport", () => {
    const css = readFileSync(resolve(process.cwd(), "src/app/app.css"), "utf8");
    expect(css).toMatch(/\.app-shell\s*\{[^}]*height:\s*100dvh;[^}]*overflow:\s*hidden;/u);
    expect(css).toMatch(/\.app-header\s*\{[^}]*position:\s*sticky;[^}]*top:\s*0;/u);
    expect(css).toMatch(/\.app-body\s*\{[^}]*min-height:\s*0;[^}]*overflow:\s*hidden;/u);
    expect(css).toMatch(/\.side-navigation\s*\{[^}]*height:\s*100%;[^}]*overflow-y:\s*auto;/u);
    expect(css).toMatch(/main\s*\{[^}]*min-height:\s*0;[^}]*overflow-y:\s*auto;/u);
    expect(css).toMatch(/\.side-navigation \.signout-nav\s*\{[^}]*margin-top:\s*auto;/u);
  });

  it("uses the documented visible focus ring on interactive controls", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles/base.css"), "utf8");
    expect(css).toMatch(/:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--color-primary-600\);[^}]*outline-offset:\s*2px;/u);
  });

  it.each([["customer", customer, "/"], ["reviewer", reviewer, "/reviewer"]] as const)(
    "gives every %s shell button an accessible name",
    (_role, user, path) => {
      const { container } = renderAt(path, user);
      const unnamedButtons = [...container.querySelectorAll("button")].filter((button) => {
        const labelledBy = button.getAttribute("aria-labelledby")
          ?.split(/\s+/u)
          .map((id) => container.querySelector(`#${CSS.escape(id)}`)?.textContent ?? "")
          .join(" ");
        return !(
          button.getAttribute("aria-label")?.trim()
          || labelledBy?.trim()
          || button.textContent?.trim()
          || button.getAttribute("title")?.trim()
        );
      });
      expect(unnamedButtons).toEqual([]);
    },
  );

  it("shows the accessible customer shell landmarks and skips to main", () => {
    renderAt("/");
    expect(screen.getByRole("link", { name: "Skip to main content" })).toHaveAttribute("href", "#main-content");
    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Customer navigation" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("button", { name: "Ananya Rao" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Conversation History" })).toHaveAttribute("title", "Same view as My Complaints in V1");
  });

  it.each(PLACEHOLDER_ROUTES.filter((route) => route.path.startsWith("/reviewer/") && route.path !== "/reviewer/:approvalId"))("renders reviewer placeholder $path", (route) => {
    const user = reviewer;
    renderAt(route.testPath, user);
    expect(screen.getByRole("heading", { level: 1, name: route.label })).toBeInTheDocument();
    expect(screen.getByText("This page is a placeholder for the next frontend task.")).toBeInTheDocument();
  });

  it("matches /reviewer/policies as a page instead of approval detail", () => {
    vi.mocked(useApproval).mockReturnValue({ data: undefined, error: null, isPending: true, refetch: vi.fn() } as unknown as ReturnType<typeof useApproval>);
    renderAt("/reviewer/policies", reviewer);
    expect(screen.getByRole("heading", { level: 1, name: "Policies" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Policy documents" })).toBeInTheDocument();
    expect(useApproval).not.toHaveBeenCalled();
  });

  it("keeps /reviewer/:approvalId routed to approval detail", () => {
    vi.mocked(useApproval).mockReturnValue({ data: undefined, error: null, isPending: true, refetch: vi.fn() } as unknown as ReturnType<typeof useApproval>);
    renderAt("/reviewer/APR-102", reviewer);
    expect(useApproval).toHaveBeenCalledWith("APR-102");
  });

  it("renders a policy detail route instead of the approval detail page", () => {
    renderAt("/reviewer/policies/refund-eligibility/v2", reviewer);
    expect(screen.getByRole("heading", { level: 1, name: "refund-eligibility v2" })).toBeInTheDocument();
    expect(useApproval).not.toHaveBeenCalled();
  });

  it("renders All Tickets at /reviewer/tickets instead of approval detail", () => {
    vi.mocked(useApproval).mockReturnValue({ data: undefined, error: null, isPending: true, refetch: vi.fn() } as unknown as ReturnType<typeof useApproval>);
    renderAt("/reviewer/tickets", reviewer);
    expect(screen.getByRole("heading", { level: 1, name: "All Tickets" })).toBeInTheDocument();
    expect(useApproval).not.toHaveBeenCalled();
  });

  it("shows unknown pages inside the current role layout", () => {
    renderAt("/missing", reviewer);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Reviewer navigation" })).toBeInTheDocument();
  });

  it("redirects a signed-out visitor to login and remembers a safe target", () => {
    renderAt("/orders/ORD102?tab=recent", null);
    expect(screen.getByRole("heading", { name: "Welcome back!" })).toBeInTheDocument();
    expect(safeReturnTarget("/orders/ORD102?tab=recent")).toBe("/orders/ORD102?tab=recent");
  });

  it.each(["//evil.com", "https://evil.com", "/\\evil.com", "/%5C%5Cevil.com", "/not-a-route"]) (
    "rejects unsafe remembered target %s",
    (target) => expect(safeReturnTarget(target)).toBeUndefined(),
  );

  it("sends a signed-in user away from login to their role home", () => {
    renderAt("/login", reviewer);
    expect(screen.getByRole("heading", { name: "Review queue" })).toBeInTheDocument();
  });

  it("blocks customers from reviewer routes and reviewers from customer routes", () => {
    const customerView = renderAt("/reviewer/tickets", customer);
    expect(screen.getByRole("heading", { name: "Hello, Ananya!" })).toBeInTheDocument();
    customerView.unmount();
    const reviewerView = renderAt("/orders", reviewer);
    expect(screen.getByRole("heading", { name: "Review queue" })).toBeInTheDocument();
    reviewerView.unmount();
  });

  it("shows role-specific navigation with only implemented reviewer links enabled", () => {
    const customerView = renderAt("/", customer);
    const customerNav = screen.getByRole("navigation", { name: "Customer navigation" });
    for (const label of ["Home", "My Orders", "My Complaints", "Create Complaint", "Conversation History"]) {
      expect(within(customerNav).getByRole("link", { name: label })).toBeInTheDocument();
    }
    expect(within(customerNav).getByRole("button", { name: "Log Out" })).toBeInTheDocument();
    for (const label of ["Review Queue", "All Tickets", "Policies"]) {
      expect(within(customerNav).queryByText(label)).not.toBeInTheDocument();
    }
    customerView.unmount();
    renderAt("/reviewer", reviewer);
    const reviewerNav = screen.getByRole("navigation", { name: "Reviewer navigation" });
    expect(within(reviewerNav).getByRole("link", { name: "Review Queue" })).toBeInTheDocument();
    const allTicketsLink = within(reviewerNav).getByRole("link", { name: "All Tickets" });
    expect(allTicketsLink).toHaveAttribute("href", "/reviewer/tickets");
    expect(within(reviewerNav).queryByText("Unavailable in V1")).not.toBeInTheDocument();
    const policiesLink = within(reviewerNav).getByRole("link", { name: "Policies" });
    expect(policiesLink).toHaveAttribute("href", "/reviewer/policies");
    expect(within(policiesLink).queryByText("Unavailable in V1")).not.toBeInTheDocument();
    expect(within(reviewerNav).getByRole("button", { name: "Log Out" })).toBeInTheDocument();
    for (const label of ["Home", "My Orders", "My Complaints", "Create Complaint", "Conversation History"]) {
      expect(within(reviewerNav).queryByText(label)).not.toBeInTheDocument();
    }
    expect(screen.getByText("Reviewer Portal")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reena Rao (Reviewer)" })).toBeInTheDocument();
  });

  it("signs out, clears the session through the logout hook, and returns to login", async () => {
    const mutateAsync = vi.fn().mockImplementation(async () => setUser(undefined));
    vi.mocked(useLogout).mockReturnValue({ mutateAsync } as unknown as ReturnType<typeof useLogout>);
    renderAt("/", customer);
    fireEvent.click(screen.getByRole("button", { name: /Ananya Rao/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Welcome back!" })).toBeInTheDocument();
    expect(mutateAsync).toHaveBeenCalledOnce();
  });

  it("shows the session skeleton only after the 300 ms delay", () => {
    vi.useFakeTimers();
    vi.mocked(useMe).mockReturnValue({ data: undefined, error: null, isPending: true, refetch: vi.fn() } as unknown as ReturnType<typeof useMe>);
    const client = new QueryClient();
    render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/"]}><AppRoutes /></MemoryRouter></QueryClientProvider>);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(300); });
    expect(screen.getByRole("status", { name: "Loading your account" })).toBeInTheDocument();
  });

  it("shows a friendly retry panel for a service error", () => {
    const refetch = vi.fn();
    vi.mocked(useMe).mockReturnValue({ data: undefined, error: new ApiError("SERVICE_UNAVAILABLE", "private detail", 503), isPending: false, refetch } as unknown as ReturnType<typeof useMe>);
    render(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={["/"]}><AppRoutes /></MemoryRouter></QueryClientProvider>);
    expect(screen.getByRole("heading", { name: "We couldn’t connect" })).toBeInTheDocument();
    expect(screen.queryByText("private detail")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalledOnce();
  });

  it("returns to login and clears cached data after a mid-session 401", async () => {
    const { client } = renderAt("/", customer);
    setUser(undefined);
    await act(async () => {
      await client.fetchQuery({ queryKey: ["expired-session-test"], queryFn: async () => { throw new ApiError("UNAUTHORIZED", "Not signed in.", 401); } }).catch(() => undefined);
    });
    await waitFor(() => expect(screen.getByRole("heading", { name: "Welcome back!" })).toBeInTheDocument());
    expect(client.getQueryCache().getAll()).toHaveLength(0);
  });

  it("provides the skip link and a mobile drawer that closes with Escape", () => {
    renderAt("/", customer);
    fireEvent.click(screen.getByRole("button", { name: "Open navigation menu" }));
    const navigation = screen.getByRole("navigation", { name: "Customer navigation" });
    expect(navigation).toHaveClass("side-navigation--open");
    expect(within(navigation).getByRole("button", { name: "Close navigation menu" })).toHaveFocus();
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "Log Out" })).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(navigation).not.toHaveClass("side-navigation--open");
    expect(screen.getByRole("button", { name: "Open navigation menu" })).toHaveFocus();
  });

  it("opens the drawer at 360px and keeps Log Out reachable in its keyboard loop", () => {
    const originalWidth = window.innerWidth;
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 360 });
    try {
      renderAt("/", customer);
      fireEvent.click(screen.getByRole("button", { name: "Open navigation menu" }));
      const navigation = screen.getByRole("navigation", { name: "Customer navigation" });
      expect(navigation).toHaveClass("side-navigation--open");
      fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
      expect(screen.getByRole("button", { name: "Log Out" })).toHaveFocus();
    } finally {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: originalWidth });
    }
  });
});

describe("login screen", () => {
  it("shows the original illustration, email and password inputs, and unavailable account actions", () => {
    renderAt("/login", null);
    expect(screen.getByRole("img", { name: /support assistant helping/i })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("autocomplete", "username");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "current-password");
    expect(screen.getByText("Forgot password?")).toHaveAttribute("title", "Password recovery is not available yet");
    expect(screen.getByText("Sign up")).toHaveAttribute("title", "Sign up is not available yet");
  });

  it("links inline field validation messages to their inputs", () => {
    renderAt("/login", null);
    fireEvent.invalid(screen.getByLabelText("Email"));
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-describedby", "email-error");
    expect(screen.getByText("Enter a valid email address.")).toHaveAttribute("id", "email-error");
    fireEvent.invalid(screen.getByLabelText("Password"));
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-describedby", "password-error");
    expect(screen.getByText("Enter your password.")).toHaveAttribute("id", "password-error");
  });

  it("signs in and returns to the remembered same-role route", async () => {
    const mutateAsync = vi.fn().mockImplementation(async () => {
      setUser(customer);
      return customer;
    });
    vi.mocked(useLogin).mockReturnValue({ isPending: false, mutateAsync } as unknown as ReturnType<typeof useLogin>);
    renderAt("/login", null, { from: "/orders/ORD102" });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ananya@example.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "synthetic" } });
    fireEvent.submit(screen.getByRole("button", { name: "Sign in" }).closest("form")!);
    expect(await screen.findByRole("heading", { name: "Order ORD102" })).toBeInTheDocument();
    expect(mutateAsync).toHaveBeenCalledWith({ email: "ananya@example.test", password: "synthetic" });
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it.each(["Invalid email or password", "Account is not recognized"])("shows one generic message for a 401 with server detail %s", async (serverMessage) => {
    vi.mocked(useLogin).mockReturnValue({ isPending: false, mutateAsync: vi.fn().mockRejectedValue(new ApiError("UNAUTHORIZED", serverMessage, 401)) } as unknown as ReturnType<typeof useLogin>);
    renderAt("/login", null);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "person@example.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "bad-password" } });
    fireEvent.submit(screen.getByRole("button", { name: "Sign in" }).closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
    if (serverMessage !== "Invalid email or password") {
      expect(screen.queryByText(serverMessage, { exact: true })).not.toBeInTheDocument();
    }
  });

  it("uses a friendly message for network failures", async () => {
    vi.mocked(useLogin).mockReturnValue({ isPending: false, mutateAsync: vi.fn().mockRejectedValue(new ApiError("NETWORK_ERROR", "raw network detail", 0)) } as unknown as ReturnType<typeof useLogin>);
    renderAt("/login", null);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "person@example.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password" } });
    fireEvent.submit(screen.getByRole("button", { name: "Sign in" }).closest("form")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("We couldn’t sign you in right now. Please try again.");
    expect(screen.queryByText("raw network detail")).not.toBeInTheDocument();
  });

  it("shows and hides the password with an accessible control", () => {
    renderAt("/login", null);
    const password = screen.getByLabelText("Password");
    expect(password).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(password).toHaveAttribute("type", "text");
    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(password).toHaveAttribute("type", "password");
  });

  it("ignores repeated submits while a sign-in is pending", async () => {
    let finish: (user: AuthUserResponse) => void = () => undefined;
    const mutateAsync = vi.fn(() => new Promise<AuthUserResponse>((resolve) => { finish = resolve; }));
    vi.mocked(useLogin).mockReturnValue({ isPending: false, mutateAsync } as unknown as ReturnType<typeof useLogin>);
    renderAt("/login", null);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "person@example.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password" } });
    const form = screen.getByRole("button", { name: "Sign in" }).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(mutateAsync).toHaveBeenCalledTimes(1);
    await act(async () => { finish(customer); });
  });
});
