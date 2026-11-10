import { ClipboardList, FileText, Home, LogOut, MessageCircle, Package, PlusCircle, Search, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useLocation } from "react-router-dom";
import type { AuthUserResponse } from "../api/generated";

const customerLinks = [
  { to: "/", label: "Home", icon: Home },
  { to: "/orders", label: "My Orders", icon: Package },
  { to: "/complaints", label: "My Complaints", icon: ClipboardList },
  { to: "/complaints/new", label: "Create Complaint", icon: PlusCircle },
  { to: "/complaints", label: "Conversation History", icon: MessageCircle },
] as const;
const reviewerLinks = [{ to: "/reviewer", label: "Review Queue", icon: Search }] as const;

export function Sidebar({ user, onSignOut, open, onClose }: { user: AuthUserResponse; onSignOut: () => void; open: boolean; onClose: () => void }) {
  const location = useLocation();
  const drawer = useRef<HTMLElement>(null);
  const wasOpen = useRef(false);
  const reviewer = user.role === "reviewer";
  const links = reviewer ? reviewerLinks : customerLinks;
  useEffect(() => {
    if (wasOpen.current && !open) document.querySelector<HTMLButtonElement>(".mobile-menu-button")?.focus();
    wasOpen.current = open;
    if (!open) return;
    drawer.current?.querySelector<HTMLElement>("a,button")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab" || !drawer.current) return;
      const items = [...drawer.current.querySelectorAll<HTMLElement>('a[href], button:not([disabled])')];
      const first = items[0];
      const last = items.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, open]);
  const active = (to: string) => to === "/complaints" ? location.pathname.startsWith("/complaints") : location.pathname === to;
  return <>
    {open && <button className="drawer-scrim" aria-label="Dismiss navigation drawer" onClick={onClose} />}
    <nav ref={drawer} aria-label={reviewer ? "Reviewer navigation" : "Customer navigation"} className={`side-navigation${reviewer ? " side-navigation--reviewer" : ""}${open ? " side-navigation--open" : ""}`}>
      <button className="drawer-close" aria-label="Close navigation menu" onClick={onClose}><X aria-hidden="true" /></button>
      <ul>{links.map(({ to, label, icon: Icon }, index) => <li key={`${to}-${label}`}>
        {reviewer && index > 0 ? <button className="disabled-nav" disabled title="Coming later"> <Icon aria-hidden="true" /> <span>{label}</span></button> :
          <Link to={to} title={label === "Conversation History" ? "Same view as My Complaints in V1" : label} aria-current={active(to) ? "page" : undefined} onClick={onClose}><Icon aria-hidden="true" /><span>{label}</span></Link>}
      </li>)}
      {reviewer && <>
        <li><button className="disabled-nav" disabled title="Coming later"><FileText aria-hidden="true" /><span>All Tickets</span><span className="visually-hidden">, coming later</span></button></li>
        <li><button className="disabled-nav" disabled title="Coming later"><FileText aria-hidden="true" /><span>Policies</span><span className="visually-hidden">, coming later</span></button></li>
      </>}
      <li className="signout-nav"><button onClick={onSignOut} title="Sign out"><LogOut aria-hidden="true" /><span>Log Out</span></button></li>
      </ul>
    </nav>
  </>;
}
