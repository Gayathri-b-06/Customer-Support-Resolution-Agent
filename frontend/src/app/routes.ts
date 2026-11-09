export const PLACEHOLDER_ROUTES = [
  { path: "/login", testPath: "/login", label: "Login" },
  { path: "/", testPath: "/", label: "Dashboard" },
  { path: "/orders", testPath: "/orders", label: "My orders" },
  {
    path: "/orders/:orderId",
    testPath: "/orders/ORD102",
    label: "Order details",
  },
  {
    path: "/complaints/new",
    testPath: "/complaints/new",
    label: "Start a new complaint",
  },
  {
    path: "/complaints",
    testPath: "/complaints",
    label: "My complaints",
  },
  {
    path: "/complaints/:id",
    testPath: "/complaints/TKT-102",
    label: "Complaint details",
  },
  { path: "/reviewer", testPath: "/reviewer", label: "Reviewer queue" },
  {
    path: "/reviewer/:approvalId",
    testPath: "/reviewer/APR-102",
    label: "Reviewer detail",
  },
] as const;
