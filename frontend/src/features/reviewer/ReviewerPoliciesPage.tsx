import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { usePolicies } from "../../api/hooks";
import { formatKolkataCalendarDate } from "../../components/dateTextUtils";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { Skeleton } from "../../components/Skeleton";
import "./reviewerScreens.css";

function isNeutralPolicyDenial(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}

export function ReviewerPoliciesPage() {
  const policies = usePolicies();

  if (isNeutralPolicyDenial(policies.error)) {
    return <EmptyState title="We couldn’t find that." detail="Policy information may not be available to your account." />;
  }
  if (policies.isPending) {
    return <section className="reviewer-policies" aria-labelledby="reviewer-policies-title">
      <h1 id="reviewer-policies-title">Policies</h1>
      <Skeleton lines={6} label="Loading policies" />
    </section>;
  }
  if (policies.error) return <ErrorPanel onRetry={() => { void policies.refetch(); }} />;

  const items = policies.data ?? [];
  if (items.length === 0) {
    return <EmptyState title="No policy documents are available." detail="There are no policy documents to show." />;
  }

  return <section className="reviewer-policies" aria-labelledby="reviewer-policies-title">
    <header><h1 id="reviewer-policies-title">Policies</h1><p>Read-only policy documents and rule parameters.</p></header>
    <div className="reviewer-policy-table-wrap">
      <table className="data-table reviewer-policy-table" aria-label="Policy documents">
        <thead><tr>
          <th scope="col">Document</th>
          <th scope="col">Version</th>
          <th scope="col">Category</th>
          <th scope="col">Effective from</th>
          <th scope="col">Effective to</th>
        </tr></thead>
        <tbody>{items.map((item) => {
          const href = `/reviewer/policies/${encodeURIComponent(item.document_key)}/${encodeURIComponent(item.version)}`;
          return <tr key={`${item.document_key}:${item.version}`}>
            <td data-label="Document"><Link className="reviewer-policy-toggle" to={href}>{item.document_key}</Link></td>
            <td data-label="Version">{item.version}</td>
            <td data-label="Category">{item.category}</td>
            <td data-label="Effective from">{formatKolkataCalendarDate(item.effective_from)}</td>
            <td data-label="Effective to">{item.effective_to ? formatKolkataCalendarDate(item.effective_to) : "No end date"}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>
  </section>;
}
