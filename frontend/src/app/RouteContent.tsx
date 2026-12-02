import type { ReactNode } from "react";
import { useLocation } from "react-router-dom";

export function RouteContent({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  return <div key={pathname} className="route-content">{children}</div>;
}
