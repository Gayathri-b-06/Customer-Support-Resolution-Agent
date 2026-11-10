import type { ReactNode } from "react";

type CardProps = { title?: string; description?: string; children: ReactNode; className?: string };

export function Card({ title, description, children, className = "" }: CardProps) {
  return <section className={`shared-card ${className}`.trim()} aria-label={title}>
    {title && <h2>{title}</h2>}
    {description && <p>{description}</p>}
    {children}
  </section>;
}
