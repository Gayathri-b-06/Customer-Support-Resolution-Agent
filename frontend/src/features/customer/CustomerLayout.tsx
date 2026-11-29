import type { ReactNode } from "react";
import type { AuthUserResponse } from "../../api/generated";
import { AppShell } from "../../components/AppShell";

export function CustomerLayout({
  user,
  onSignOut,
  children,
}: {
  user: AuthUserResponse;
  onSignOut: () => void;
  children: ReactNode;
}) {
  return (
    <AppShell user={user} onSignOut={onSignOut}>
      {children}
    </AppShell>
  );
}
