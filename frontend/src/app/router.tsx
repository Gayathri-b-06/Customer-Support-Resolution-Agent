import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { useMe, useLogout } from "../api/hooks";
import { PagePlaceholder } from "../components/PagePlaceholder";
import { EmptyState } from "../components/EmptyState";
import { ErrorPanel } from "../components/ErrorPanel";
import { LoginPage } from "../features/auth/LoginPage";
import { homeForRole, safeReturnTarget, targetForRole } from "../features/auth/routeSafety";
import { SessionSkeleton } from "../components/SessionSkeleton";
import { DashboardPage } from "../features/customer/dashboard/DashboardPage";
import { OrderDetailPage } from "../features/customer/dashboard/OrderDetailPage";
import { OrdersPage } from "../features/customer/dashboard/OrdersPage";
import { ComplaintsPage } from "../features/customer/tickets/ComplaintsPage";
import { CreateComplaintPage } from "../features/customer/tickets/CreateComplaintPage";
import { TicketDetailPage } from "../features/customer/tickets/TicketDetailPage";
import { CustomerLayout } from "../features/customer/CustomerLayout";
import { ReviewerLayout } from "../features/reviewer/ReviewerLayout";
import { ReviewerQueuePage } from "../features/reviewer/ReviewerQueuePage";
import { ReviewerDetailPage } from "../features/reviewer/ReviewerDetailPage";
import { ReviewerPoliciesPage } from "../features/reviewer/ReviewerPoliciesPage";
import { ReviewerPolicyDetailPage } from "../features/reviewer/ReviewerPolicyDetailPage";
import { ReviewerTicketsPage } from "../features/reviewer/ReviewerTicketsPage";
import { PLACEHOLDER_ROUTES } from "./routes";
import { RouteContent } from "./RouteContent";

const LocalComponentsGallery = import.meta.env.DEV
  ? lazy(() => import("../components/ComponentsGallery.local"))
  : null;

function isUnauthenticated(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

function SessionGate() {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const session = useMe();
  const logout = useLogout();
  const [showSkeleton, setShowSkeleton] = useState(false);
  const handled401 = useRef(false);

  useEffect(() => {
    const timer = window.setTimeout(() => setShowSkeleton(true), 300);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    if (session.isPending) return;
    if (isUnauthenticated(session.error)) {
      handled401.current = false;
      return;
    }
    if (session.error !== null && session.error !== undefined) return;
    if (session.data === undefined || handled401.current) return;
    const handleUnauthorized = (error: unknown) => {
      if (isUnauthenticated(error) && !handled401.current) {
        handled401.current = true;
        void queryClient.cancelQueries().finally(() => {
          queryClient.clear();
          navigate("/login", { replace: true, state: { from: location.pathname } });
        });
      }
    };
    const querySubscription = queryClient.getQueryCache().subscribe((event) => {
      if (event.type === "updated" && event.action.type === "error") handleUnauthorized(event.query.state.error);
    });
    const mutationSubscription = queryClient.getMutationCache().subscribe((event) => {
      if (event.type === "updated" && event.mutation.state.status === "error") handleUnauthorized(event.mutation.state.error);
    });
    return () => { querySubscription(); mutationSubscription(); };
  }, [location.pathname, navigate, queryClient, session.data, session.error, session.isPending]);

  if (session.isPending) return showSkeleton ? <SessionSkeleton /> : null;
  if (session.error !== null && session.error !== undefined && !isUnauthenticated(session.error)) {
    return <ErrorPanel onRetry={() => void session.refetch()} />;
  }

  const user = isUnauthenticated(session.error) ? undefined : session.data;
  if (location.pathname === "/login") {
    const target = safeReturnTarget((location.state as { from?: unknown } | null)?.from);
    return user === undefined ? <LoginPage /> : <Navigate to={target && targetForRole(target, user.role) ? target : homeForRole(user.role)} replace />;
  }
  if (user === undefined) {
    const target = safeReturnTarget(`${location.pathname}${location.search}${location.hash}`);
    return <Navigate to="/login" replace state={{ from: target }} />;
  }

  // I use role guards for navigation only; the backend remains the access-control authority.
  const role = user.role;
  const reviewerRoute = location.pathname === "/reviewer" || location.pathname.startsWith("/reviewer/");
  const customerRoute = location.pathname === "/" || location.pathname === "/orders" || location.pathname.startsWith("/orders/") || location.pathname === "/complaints" || location.pathname.startsWith("/complaints/");
  if ((reviewerRoute && role !== "reviewer") || (customerRoute && role !== "customer")) return <Navigate to={homeForRole(role)} replace />;

  const content = (
    <RouteContent>
      <Routes>
        {import.meta.env.DEV && LocalComponentsGallery && <Route path="/dev/components" element={<Suspense fallback={<p>Loading gallery…</p>}><LocalComponentsGallery /></Suspense>} />}
        <Route path="/" element={<DashboardPage />} />
        <Route path="/orders" element={<OrdersPage />} />
        <Route path="/orders/:orderId" element={<OrderDetailPage />} />
        <Route path="/complaints/new" element={<CreateComplaintPage />} />
        <Route path="/complaints" element={<ComplaintsPage />} />
        <Route path="/complaints/:id" element={<TicketDetailPage />} />
        <Route path="/reviewer" element={<ReviewerQueuePage />} />
        <Route path="/reviewer/policies" element={<ReviewerPoliciesPage />} />
        <Route path="/reviewer/policies/:documentKey/:version" element={<ReviewerPolicyDetailPage />} />
        <Route path="/reviewer/tickets" element={<ReviewerTicketsPage />} />
        <Route path="/reviewer/:approvalId" element={<ReviewerDetailPage />} />
        {PLACEHOLDER_ROUTES.filter((route) => route.path.startsWith("/reviewer/") && route.path !== "/reviewer/:approvalId").map((route) => (
          <Route key={route.path} path={route.path} element={<PagePlaceholder title={route.label} />} />
        ))}
        <Route path="*" element={<EmptyState title="Page not found" detail="That page is not available." />} />
      </Routes>
    </RouteContent>
  );
  const onSignOut = () => {
    void logout.mutateAsync().catch(() => undefined).finally(() => navigate("/login", { replace: true }));
  };
  if (user.role === "customer") {
    return <CustomerLayout user={user} onSignOut={onSignOut}>{content}</CustomerLayout>;
  }
  return <ReviewerLayout user={user} onSignOut={onSignOut}>{content}</ReviewerLayout>;
}

export function AppRoutes() {
  return <SessionGate />;
}
