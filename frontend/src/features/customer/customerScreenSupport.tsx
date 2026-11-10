import type { ReactNode, RefObject } from "react";
import { Link } from "react-router-dom";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import "./customerScreens.css";

export function CustomerSkeleton({ label }: { label: string }) {
  return (
    <div className="customer-skeleton" role="status" aria-label={label} aria-busy="true">
      <span />
      <span />
      <span />
    </div>
  );
}

export function CustomerError({ retry }: { retry: () => void }) {
  return <ErrorPanel onRetry={retry} />;
}

export function CustomerNotFound() {
  return (
    <EmptyState
      title="We couldn’t find that."
      detail="This page may not exist or may not be available to your account."
      action={<Link to="/">Back to home</Link>}
    />
  );
}

export function FocusableHeading({
  children,
  headingRef,
}: {
  children: ReactNode;
  headingRef?: RefObject<HTMLHeadingElement | null>;
}) {
  return <h1 ref={headingRef} className="customer-page-title" tabIndex={-1}>{children}</h1>;
}

export function NoRows({ label }: { label: string }) {
  return <p className="customer-empty-inline" role="status">{label}</p>;
}
