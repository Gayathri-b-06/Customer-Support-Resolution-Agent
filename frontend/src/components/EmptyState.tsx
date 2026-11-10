import type { ReactNode } from "react";

type EmptyStateProps = { title: string; detail: string; action?: ReactNode };

export function EmptyState({ title, detail, action }: EmptyStateProps) {
  return <section className="empty-state" aria-labelledby="empty-title"><span className="empty-mark" aria-hidden="true" /><h1 id="empty-title">{title}</h1><p>{detail}</p>{action}</section>;
}
