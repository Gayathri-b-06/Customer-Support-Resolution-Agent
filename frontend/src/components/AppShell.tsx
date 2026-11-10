import { useCallback, useState } from "react";
import type { ReactNode } from "react";
import type { AuthUserResponse } from "../api/generated";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";
import { ToastProvider } from "./Toast";

export function AppShell({ user, onSignOut, children }: { user: AuthUserResponse; onSignOut: () => void; children: ReactNode }) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const closeDrawer = useCallback(() => setDrawerOpen(false), []);
  return <ToastProvider><div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to main content</a>
    <Header user={user} onSignOut={onSignOut} onMenu={() => setDrawerOpen(true)} />
    <div className="app-body"><Sidebar user={user} onSignOut={onSignOut} open={drawerOpen} onClose={closeDrawer} />
      <main id="main-content" tabIndex={-1}>{children}</main>
    </div>
  </div></ToastProvider>;
}
