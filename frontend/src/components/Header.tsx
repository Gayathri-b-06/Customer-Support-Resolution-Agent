import { ChevronDown, Menu } from "lucide-react";
import { useState } from "react";
import type { AuthUserResponse } from "../api/generated";
import { Button } from "./Button";

export function RobotMark() {
  return <svg className="robot-mark" viewBox="0 0 48 48" role="img" aria-label="Customer Support Resolution Agent logo">
    <circle cx="24" cy="24" r="22" fill="var(--color-primary-100)" stroke="var(--color-primary-700)" strokeWidth="2" />
    <path d="M15 21a9 9 0 0 1 18 0v10a3 3 0 0 1-3 3H18a3 3 0 0 1-3-3z" fill="var(--color-surface)" stroke="var(--color-primary-700)" strokeWidth="2" />
    <path d="M12 22a4 4 0 0 0 0 8h3m21-8a4 4 0 0 1 0 8h-3M24 8v4" fill="none" stroke="var(--color-primary-600)" strokeWidth="2.5" strokeLinecap="round" />
    <circle cx="21" cy="23" r="1.6" fill="var(--color-primary-700)" /><circle cx="27" cy="23" r="1.6" fill="var(--color-primary-700)" />
    <path d="M21 29h6" stroke="var(--color-primary-600)" strokeWidth="2" strokeLinecap="round" />
  </svg>;
}

export function Header({ user, onSignOut, onMenu }: { user: AuthUserResponse; onSignOut: () => void; onMenu: () => void }) {
  const [open, setOpen] = useState(false);
  const reviewer = user.role === "reviewer";
  return <header className="app-header">
    <Button className="mobile-menu-button" variant="secondary" aria-label="Open navigation menu" onClick={onMenu}><Menu aria-hidden="true" /></Button>
    <RobotMark />
    <p className="product-name">{reviewer ? "Reviewer Portal" : "Customer Support Resolution Agent"}</p>
    <div className="user-menu-wrap">
      <button className="user-menu-trigger" aria-expanded={open} aria-haspopup="menu" onClick={() => setOpen((value) => !value)}>
        <span className="user-avatar" aria-hidden="true">{user.display_name.slice(0, 1)}</span>
        <span>{user.display_name}{reviewer ? " (Reviewer)" : ""}</span><ChevronDown size={16} aria-hidden="true" />
      </button>
      {open && <div className="user-menu" role="menu"><Button variant="secondary" role="menuitem" onClick={() => { setOpen(false); onSignOut(); }}>Sign out</Button></div>}
    </div>
  </header>;
}
