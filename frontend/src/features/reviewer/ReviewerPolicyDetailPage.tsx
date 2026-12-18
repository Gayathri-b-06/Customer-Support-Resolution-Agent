import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { usePolicyDetail } from "../../api/hooks";
import { formatKolkataCalendarDate } from "../../components/dateTextUtils";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { Skeleton } from "../../components/Skeleton";
import type { PolicySectionResponse } from "../../api/generated";
import { parsePolicySection, type PolicySectionBlock } from "./policyMarkdown";
import "./reviewerScreens.css";

function isNeutralPolicyDenial(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 403 || error.status === 404);
}

function formatValue(value: unknown): string {
  if (value !== null && typeof value === "object") return JSON.stringify(value, null, 2) ?? "null";
  return String(value);
}

function matchesRuleParameters(block: PolicySectionBlock, ruleParams: Record<string, unknown>): boolean {
  if (block.type !== "table" || block.headers.length !== 2
    || block.headers[0].toLocaleLowerCase() !== "name"
    || block.headers[1].toLocaleLowerCase() !== "value") return false;
  const entries = Object.entries(ruleParams);
  if (block.rows.length !== entries.length) return false;
  return block.rows.every(([name, value], index) => {
    const expected = entries[index];
    if (!expected || expected[0] !== name) return false;
    try {
      return formatValue(JSON.parse(value) as unknown) === formatValue(expected[1]);
    } catch {
      return formatValue(value) === formatValue(expected[1]);
    }
  });
}

function SectionTable({ block, sectionRef }: { block: Extract<PolicySectionBlock, { type: "table" }>; sectionRef: string }) {
  return <div className="reviewer-policy-section-table-wrap">
    <table className="reviewer-policy-section-table" aria-label={`Section ${sectionRef} table`}>
      <thead><tr>{block.headers.map((header, index) => <th scope="col" key={`${header}-${index}`}>{header}</th>)}</tr></thead>
      <tbody>{block.rows.map((row, rowIndex) => <tr key={rowIndex}>
        {row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

function PolicySection({ section, ruleParams }: { section: PolicySectionResponse; ruleParams: Record<string, unknown> }) {
  const blocks = parsePolicySection(section.content);
  return <li>
    <h2>Section {section.section_ref}</h2>
    <div className="reviewer-policy-section-content">
      {blocks.map((block, index) => {
        if (block.type === "text") return <p key={index}>{block.text}</p>;
        if (matchesRuleParameters(block, ruleParams)) return null;
        return <SectionTable key={index} block={block} sectionRef={section.section_ref} />;
      })}
    </div>
  </li>;
}

export function ReviewerPolicyDetailPage() {
  const { documentKey = "", version = "" } = useParams();
  const query = usePolicyDetail(documentKey, version);

  return <section className="reviewer-policies reviewer-policy-detail-page" aria-labelledby="reviewer-policy-detail-title">
    <Link className="reviewer-policy-back" to="/reviewer/policies">Back to policies</Link>
    <header><h1 id="reviewer-policy-detail-title">{documentKey} {version}</h1></header>
    {query.isPending && <Skeleton lines={7} label="Loading policy details" />}
    {!query.isPending && isNeutralPolicyDenial(query.error) && <EmptyState title="We couldn’t find that." detail="This policy may not exist or may not be available to your account." />}
    {!query.isPending && query.error && !isNeutralPolicyDenial(query.error) && <ErrorPanel onRetry={() => { void query.refetch(); }} />}
    {!query.isPending && !query.error && !query.data && <ErrorPanel onRetry={() => { void query.refetch(); }} />}
    {!query.isPending && !query.error && query.data && <>
      <dl className="reviewer-policy-facts">
        <div><dt>Category</dt><dd>{query.data.category}</dd></div>
        <div><dt>Effective from</dt><dd>{formatKolkataCalendarDate(query.data.effective_from)}</dd></div>
        <div><dt>Effective to</dt><dd>{query.data.effective_to ? formatKolkataCalendarDate(query.data.effective_to) : "No end date"}</dd></div>
      </dl>
      <section aria-labelledby="policy-rule-params-title">
        <h2 id="policy-rule-params-title">Rule parameters</h2>
        <div className="reviewer-policy-params-wrap">
          <table className="reviewer-policy-params-table" aria-label="Rule parameters">
            <thead><tr><th scope="col">Name</th><th scope="col">Value</th></tr></thead>
            <tbody>{Object.entries(query.data.rule_params).map(([name, value]) => (
              <tr key={name}><th scope="row">{name}</th><td>{value !== null && typeof value === "object"
                ? <pre>{formatValue(value)}</pre>
                : formatValue(value)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </section>
      <section aria-labelledby="policy-sections-title">
        <h2 id="policy-sections-title">Policy sections</h2>
        <ol className="reviewer-policy-sections">
          {query.data.sections.map((section) => <PolicySection key={section.section_ref} section={section} ruleParams={query.data.rule_params} />)}
        </ol>
      </section>
    </>}
  </section>;
}
