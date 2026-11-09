import { Link, Route, Routes, useLocation } from "react-router-dom";
import { PagePlaceholder } from "../components/PagePlaceholder";
import { PLACEHOLDER_ROUTES } from "./routes";

const customerNavigation = [
  { to: "/", label: "Home" },
  { to: "/orders", label: "My Orders" },
  { to: "/complaints/new", label: "Create Complaint" },
  { to: "/complaints", label: "My Complaints" },
] as const;

const reviewerNavigation = [{ to: "/reviewer", label: "Review Queue" }] as const;

function AppFrame() {
  const location = useLocation();
  const isReviewer = location.pathname.startsWith("/reviewer");
  const navigation = isReviewer ? reviewerNavigation : customerNavigation;
  const headerTitle = isReviewer
    ? "Reviewer Portal"
    : "Customer Support Resolution Agent";

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>
      <header className="app-header">
        <span className="brand-mark" aria-hidden="true">
          CS
        </span>
        <p>{headerTitle}</p>
      </header>
      <div className="app-body">
        <nav
          aria-label={isReviewer ? "Reviewer navigation" : "Customer navigation"}
          className={isReviewer ? "side-navigation side-navigation--reviewer" : "side-navigation"}
        >
          <ul>
            {navigation.map((item) => (
              <li key={item.to}>
                <Link
                  to={item.to}
                  aria-current={location.pathname === item.to ? "page" : undefined}
                >
                  {item.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <main id="main-content" tabIndex={-1}>
          <Routes>
            {PLACEHOLDER_ROUTES.map((route) => (
              <Route
                key={route.path}
                path={route.path}
                element={<PagePlaceholder title={route.label} />}
              />
            ))}
            <Route path="*" element={<PagePlaceholder title="Page not found" />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

export function AppRoutes() {
  return <AppFrame />;
}
