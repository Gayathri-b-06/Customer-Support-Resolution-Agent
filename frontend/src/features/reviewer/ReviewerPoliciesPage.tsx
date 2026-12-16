import { useState } from "react";
import { ApiError } from "../../api/client";
import type { PolicyDocumentSummary } from "../../api/generated";
import { usePolicies, usePolicyDetail } from "../../api/hooks";
import { DateText } from "../../components/DateText";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { Skeleton } from "../../components/Skeleton";
import "./reviewerScreens.css";

type SelectedPolicy = Pick<PolicyDocumentSummary, "document_key" | "version">;

function isNeutralPolicyDenial(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}

function formatPolicyValue(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? "null";
}

function PolicyDetails({ selected }: { selected: SelectedPolicy }) {
  const query = usePolicyDetail(selected.document_key, selected.version);
  if (query.isPending) return <Skeleton lines={5} label="Loading policy details" />;
  if (isNeutralPolicyDenial(query.error)) {
    return <EmptyState title="We couldn’t find that." detail="This policy may not exist or may not be available to your account." />;
  }
  if (query.error || query.data === undefined) {
    return <ErrorPanel onRetry={() => { void query.refetch(); }} />;
  }

  const policy = query.data;
  return <div className="reviewer-policy-detail-content">
    <dl className="reviewer-policy-facts">
      <div><dt>Category</dt><dd>{policy.category}</dd></div>
      <div><dt>Effective from</dt><dd><DateText value={policy.effective_from} /></dd></div>
      <div><dt>Effective to</dt><dd>{policy.effective_to ? <DateText value={policy.effective_to} /> : "No end date"}</dd></div>
    </dl>
    <section aria-labelledby="policy-rule-params-title">
      <h3 id="policy-rule-params-title">Rule parameters</h3>
      <dl className="reviewer-policy-params">
        {Object.entries(policy.rule_params).map(([key, value]) => (
          <div key={key}><dt>{key}</dt><dd><pre>{formatPolicyValue(value)}</pre></dd></div>
        ))}
      </dl>
    </section>
    <section aria-labelledby="policy-sections-title">
      <h3 id="policy-sections-title">Policy sections</h3>
      <ol className="reviewer-policy-sections">
        {policy.sections.map((section) => (
          <li key={section.section_ref}>
            <h4>Section {section.section_ref}</h4>
            <p>{section.content}</p>
          </li>
        ))}
      </ol>
    </section>
  </div>;
}

export function ReviewerPoliciesPage() {
  const policies = usePolicies();
  const [selected, setSelected] = useState<SelectedPolicy | null>(null);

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
          <th scope="col">Details</th>
        </tr></thead>
        <tbody>{items.map((item) => {
          const isSelected = selected?.document_key === item.document_key && selected.version === item.version;
          const label = `${item.document_key} ${item.version}`;
          return <tr key={`${item.document_key}:${item.version}`}>
            <td data-label="Document">{item.document_key}</td>
            <td data-label="Version">{item.version}</td>
            <td data-label="Category">{item.category}</td>
            <td data-label="Effective from"><DateText value={item.effective_from} /></td>
            <td data-label="Effective to">{item.effective_to ? <DateText value={item.effective_to} /> : "No end date"}</td>
            <td data-label="Details"><button
              className="reviewer-policy-toggle"
              type="button"
              aria-expanded={isSelected}
              aria-controls={isSelected ? "reviewer-policy-detail" : undefined}
              onClick={() => setSelected(isSelected ? null : { document_key: item.document_key, version: item.version })}
            >{isSelected ? `Hide details for ${label}` : `View details for ${label}`}</button></td>
          </tr>;
        })}</tbody>
      </table>
    </div>
    {selected && <section id="reviewer-policy-detail" className="reviewer-policy-detail" aria-labelledby="reviewer-policy-detail-title">
      <h2 id="reviewer-policy-detail-title">{selected.document_key} {selected.version}</h2>
      <PolicyDetails selected={selected} />
    </section>}
  </section>;
}
