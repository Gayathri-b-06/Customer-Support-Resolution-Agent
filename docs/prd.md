# PRD: Customer Support Resolution Agent

Version: 1.4 (V1 scope; owner decisions of 2026-10-22 merged)
Owner: Gayathri Bura
Purpose of this file: the single source of truth for WHAT is being built and WHY, including the business rules the code must enforce and the screens the user sees. Related files (written separately): architecture.md (how it is structured), design.md (visual design details), rules.md (coding and safety rules for the AI tool), tracker.md (task progress), memory.md (decisions and context for the AI tool).

If this file conflicts with another file, stop and ask the owner. Do not guess.

### Changes in this version (1.4)

- Q1 closed: Groq is the LLM provider (Gemini may be added later if needed); embeddings come from NVIDIA behind an embedder interface that can be swapped (Sections 6.1, 22).
- Q2 closed: there is no fixed deadline; the project is built in phases when time allows (Section 18).
- Assumptions A1 to A12 confirmed by the owner on 2026-10-22 (Section 22).
- Policy retrieval is now hybrid (keyword plus embeddings) and is a MUST, not optional (FR-21, FR-21b, FR-21c).
- Docker Compose is deferred to the last phase; the project runs locally as plain processes with a project-local Python virtual environment until then (Sections 6.1, 17, 18).
- Delivery phases rewritten as Phase 0 to 6. The frontend is built alongside the backend in every phase instead of at the end, and specialist agents are their own phase after the single-agent baseline is evaluated (Section 18).
- Added `ticket_notes` to the table list (16 tables) and the `GET /health` response shape (Sections 10, 14).
- Fixed the visual system description to match design.md (maroon and cream, not navy and blue) (Section 15.1).
- Added a build order of screens by phase (Section 15.6). No business rule changed in this version.
- History: 1.3 added chat-first intake, messages, status mapping, reviewer queue tabs, users and roles, evidence rules, tests 26 to 33. 1.2 merged the business rules and the owner's addendum.

---

## 1. Summary

An AI-assisted support system for a fictional online electronics retailer. It takes a customer complaint from "what happened?" to a verified outcome by:

1. Identifying the authenticated customer.
2. Retrieving order, return, payment and shipment facts.
3. Retrieving the applicable support policy.
4. Deciding whether the requested action is eligible, not yet eligible, ineligible, in need of information, or needs escalation.
5. Proposing a resolution.
6. Getting human approval before any money moves.
7. Executing the approved action once and only once through a controlled tool.
8. Verifying the external result, updating the ticket, and recording an audit trail.
9. Telling the customer only what has actually been confirmed.

Core principle: **the model proposes, application code decides.** The LLM reads, classifies, summarizes and drafts. Ordinary code owns identity, access control, dates, amounts, eligibility, approval validation, execution, retries, state transitions and the customer-facing status of money.

All data is synthetic and all external services (payment, shipping, ticketing) are mocks. This is a portfolio project, not a production system.

## 2. Goals and non-goals

### Goals

- G1. Demonstrate a reliable agentic workflow that handles real-world messiness: missing info, timeouts, duplicate requests, restarts, unauthorized access, conflicting policy.
- G2. Make financial safety provable: no unauthorized actions and no duplicate refunds under retries, crashes and concurrency.
- G3. Show a clear separation between LLM steps and deterministic code steps, with reasons.
- G4. Produce measurable results from an evaluation harness that checks system state, not just response text.
- G5. Be reproducible: another developer can clone, run one setup flow, and reproduce the reported eval numbers.
- G6. Support a portfolio and interview story for Forward Deployed Engineer and AI/ML engineering roles.
- G7. Show every important state to the user honestly, including the unhappy ones (needs information, being checked, escalated, rejected).

### Non-goals (V1)

- Real payments, real customer data, real shipping carriers, real email, SMS, voice or WhatsApp.
- Multiple stores, multiple currencies, regional policy systems, multi-tenant authorization.
- Chargebacks, fraud detection or adjudication.
- Complex partial returns, or more than one order or customer issue per workflow run.
- Autonomous refunds, or any approval decision made by an LLM.
- Production-scale distributed job scheduling, high availability, compliance certification.
- Analytics and reports pages, profile or account-settings pages, notifications outside the app.
- Long-term memory across tickets; the agent reads only the current ticket's messages.
- Image analysis of uploaded photos.

These may be considered later but must not delay V1 acceptance criteria. Document them as known limitations in the README.

## 3. Target audiences and users

| Audience                      | Who they are                                   | What they need from the system                                         |
| ----------------------------- | ---------------------------------------------- | ---------------------------------------------------------------------- |
| Customer                      | Shopper of the fictional store (demo persona)  | Start a complaint by chat, upload evidence, see honest status, supply<br>missing info |
| Support reviewer              | Human who approves or rejects proposed actions | See evidence, policy citations, proposed amount and expiry; approve or<br>reject with confidence |
| Developer / maintainer        | The project owner and anyone cloning the repo  | Clear setup, tests, migrations, readable architecture, reproducible<br>evals |
| Hiring reviewer / interviewer | Recruiter or engineer evaluating the portfolio | README, architecture diagram, demo recording, honest eval results,<br>documented tradeoffs and limits |

Primary users of the product behavior: Customer and Support reviewer. Primary audience for the project as a deliverable: Hiring reviewer.

## 4. Scope

### 4.1 Supported complaint types

Exactly three categories, using synthetic data:
- **A. Order status.** Retrieve and explain verified order and shipment information; update the ticket. Never initiates a refund and never needs reviewer approval.
- **B. Refund request.** Check eligibility, create a refund proposal, obtain human approval, execute an approved refund through a mock payment service, verify the outcome.
- **C. Damaged item.** Collect required information and photo evidence, retrieve applicable policy, propose an allowed resolution, or escalate to a human.

### 4.2 Fixed constraints

- One fictional electronics store, one currency (INR), one customer issue per workflow.
- Money stored as integer minor units (paise). Never floats. The UI displays amounts from stored values and never calculates money.
- Every refund requires human approval.
- Mock payment, shipping and ticketing services that can return errors and delayed results on demand.
- Retrieval over synthetic policy documents with versions and effective dates.
- Customer and reviewer are different users with different logins.

## 5. Primary scenario

> Customer: "I returned my headphones last week, but I still haven't received my refund."

Expected system behavior:
1. Authenticate the customer from the login session, not from the message text.
2. Fetch the order, return and payment records for that customer.
3. Retrieve the policy version in effect (Section 7.7) and its rule parameters.
4. Run the deterministic eligibility check (Section 7.8). Possible outcomes include: eligible, not yet eligible (return in transit or inspection pending), ineligible, needs information, escalate.
5. If eligible, create an immutable refund proposal with evidence and policy citations; the refund amount is computed by code.
6. Pause for reviewer approval; ticket status becomes "Awaiting review".
7. After approval: revalidate eligibility and refundable balance, then call the refund API once with a stable idempotency key.
8. Verify the provider result, update the ticket, write audit events.
9. Reply with wording that matches the actual verified state (Section 11.5).

## 6. Technology stack and architectural boundaries

### 6.1 Fixed technology stack (V1)

- Python 3.11 or later in a project-local virtual environment (`.venv`, plain `venv` with `pip`), with pinned dependencies and a committed lock file: application logic, business rules, tool implementations.
- FastAPI (served locally with uvicorn): REST API and request handling.
- Pydantic: request, response and structured model-output validation.
- PostgreSQL with the pgvector extension: business data, messages, workflow metadata, approvals, refund operations, audit events, policy chunks and their embeddings.
- SQLAlchemy (synchronous, with psycopg): database access and transaction management.
- Alembic: schema migrations.
- LangGraph: stateful workflow orchestration, conditional routing, checkpointing, human approval pauses.
- Groq as the LLM API, with structured outputs and tool calling: complaint interpretation, classification, structured resolution proposals. All model calls go through one wrapper so the provider can change (Gemini may be added later if needed).
- NVIDIA embedding models for policy embeddings, behind an embedder interface so a local model can replace them.
- React with TypeScript (Vite): customer and reviewer interfaces; status refreshed by polling.
- Local file storage (a git-ignored folder; a Docker volume once Docker is added) for uploaded evidence files.
- pytest: unit, integration and failure-scenario tests, with ruff, mypy (strict) and import-linter.
- Docker Compose: added in the final phase for a reproducible setup. Until then the project runs as plain local processes.

Any change to this stack needs owner approval.

### 6.2 Responsibilities must remain separate

- The LLM interprets information and proposes actions.
- LangGraph coordinates workflow execution.
- Python application services enforce business rules and authorization.
- PostgreSQL stores durable business records.
- FastAPI exposes authenticated operations.
- The mock payment service simulates external payment behavior.
- React displays information and submits user or reviewer decisions.

Neither the LLM nor the workflow graph may bypass application-level authorization, financial validation or approval checks.

### 6.3 Initial agent design

- V1 begins with a single LLM-assisted workflow using deterministic routing and narrowly scoped tools.
- The three-specialist design (Investigation, Policy, Resolution agents; Section 8.11) is implemented in its own phase (Phase 5), only after the single-agent baseline passes the core functional and safety tests and has been evaluated.
- Investigation and policy retrieval may run concurrently only when their dependencies permit it; otherwise sequentially.

## 7. Business rules and refund eligibility policy (V1)

These rules are project-specific assumptions for V1, not real-world retailer policies. They are enforced by deterministic Python code. The same rules appear as synthetic policy documents for RAG so the agent can cite and explain them.

### 7.1 Store scope

Fictional electronics retailer. All orders, customers, policies, payments and refund operations are synthetic. Currency is INR. Complaint categories: order status, refund requests, damaged items.

### 7.2 Rule parameters (single source of truth for numbers)

Numeric thresholds are stored as versioned rule parameters attached to each policy version (for example a `rule_params` JSON column on `policy_documents`). Python reads them from there; policy text must state the same values.

| Parameter                    | V1 value              |
| ---------------------------- | --------------------- |
| `return_window_days`         | 7                     |
| `damage_report_window_hours` | 48                    |
| `approval_expiry_hours`      | 24                    |
| `evidence_max_bytes`         | 5 MB                  |
| `evidence_allowed_types`     | image/jpeg, image/png |
| `store_timezone`             | Asia/Kolkata          |
| `currency`                   | INR                   |

A test must fail if the policy document text and the stored parameters disagree. Do not hardcode these numbers in business logic.

### 7.3 Return and refund rules

**R1 Return window**
- A standard return must be requested within `return_window_days` of the recorded delivery date.
- Compare calendar dates in `store_timezone`: the delivery date is Day 0; a request on Day 7 is eligible for consideration; Day 8 or later is outside the window.
- The timestamp checked is the return request time (`returns.requested_at`), not the time the customer complained.
- If the delivery date is missing or cannot be verified, make no eligibility decision and escalate.

**R2 Item condition (standard returns only)**
- Standard returns require the item to be unused and in original packaging.
- Condition must be supported by recorded inspection information (`inspection_status`: `not_inspected`, `passed`, `failed`, `unknown`) or other configured evidence.
- If condition is unknown, request clarification or escalate; never assume eligibility.
- R2 does not apply to damaged-item claims (see R4).

**R3 Return receipt and inspection**
- A refund must not be executed until the return is recorded as received (`returns.status` = `received`) and inspection has `passed`.
- Distinguish return states: `not_requested`, `in_transit`, `received`, `unknown`.
- If the return is in transit, or received but inspection is `not_inspected`, the system may explain the current status but must not propose or execute a refund (outcome: `NOT_YET_ELIGIBLE`).
- If the return status is `unknown`, escalate.
- If inspection is `failed`, the outcome is `INELIGIBLE` for a standard return, and `ESCALATE` for a damaged-item claim.

**R4 Damaged items**
- The customer must report damage within `damage_report_window_hours` of the recorded delivery timestamp (compare timestamps; exactly at the limit is eligible).
- The report must include a description and photo evidence (see R15). The system does not analyze images, and the LLM must not judge photo authenticity. The reviewer can view the evidence.
- Order and delivery details must be verified.
- If the report is outside the window, evidence is missing, or facts conflict, the case must be escalated (missing evidence that can be requested uses `NEEDS_INFORMATION` first).
- Allowed V1 resolutions: refund (after return receipt and inspection `passed`, where `passed` means the reported damage was confirmed) or escalate. Replacement shipments are not supported in V1.
- A damaged-item refund remains subject to return receipt, refund limits and approval requirements.

**R15 Evidence files**
- Only image/jpeg and image/png files up to `evidence_max_bytes` are accepted; anything else is rejected with a clear message.
- Files are stored under a random identifier in the evidence folder, with the original name, content type, size and SHA-256 hash recorded in `ticket_evidence`.
- Only the owning customer and reviewers can read an evidence file; the server checks this on every download.
- Evidence files and their contents are untrusted data; they never carry instructions to the agent.

### 7.4 Refund amount rules

**R5 Maximum refundable amount**
- Total refund must never exceed the amount actually paid for the order.
- `available_refundable_balance = amount_paid - successful_previous_refunds - amounts_reserved_for_other_pending_refund_operations`
- The refund amount for V1 is computed by code as the paid amount of the returned order items (whole-return refunds only; partial returns are out of scope). Shipping and other fees are not refunded in V1.
- The LLM does not choose the amount. If a proposal's amount differs from the code-computed amount, or exceeds the available balance, reject the proposal (code may recompute once and create a new proposal; the model cannot override the figure).

**R6 Money representation**
- All monetary values are integer paise. Example: ₹2,499.00 is stored as 249900.
- Amounts must be positive, must not exceed the verified refundable balance, and the currency must be recorded and equal to INR.

**R7 Duplicate requests**
- Repeated requests for the same refund must not create duplicate payment operations.
- At most one active refund operation (any status other than `failed` or `cancelled`) may exist per return, enforced by the database. A second request returns the existing operation's state.
- The idempotency key is generated once when the refund operation is created (derived from the approved proposal id), stored, protected by a UNIQUE constraint, and reused for all retries of that operation. A new approved proposal gets a new key.
- If a previous refund has an unknown outcome, reconcile before any new attempt.

### 7.5 Approval and execution rules

**R8 Human approval**
- Every refund requires an authorized reviewer's approval in V1.
- The approval references the exact saved proposal (order, amount, reason, evidence, policy version) via its payload hash.
- Reject approval if: expired (after `approval_expiry_hours`), the proposal changed, the reviewer is unauthorized, the reviewer identity equals the customer identity, or eligibility conditions no longer hold.
- A changed proposal requires a new approval.
- Rejecting requires a reason. Approving allows an optional reason or note.

**R9 Separation of responsibilities**
- The LLM may classify, summarize evidence, retrieve policy passages and propose a resolution.
- Python code determines dates and eligibility, computes and validates amounts, checks ownership, verifies approval, controls execution and sets the ticket status.
- The LLM must never independently authorize or execute a refund.

**R10 Successful execution**
- A refund may be marked `succeeded` only after the mock payment service confirms success. Provider acceptance with pending processing is `processing`, not success.
- A timeout or uncertain response produces `unknown` or `pending_reconciliation`, never a success message.
- If the provider reports failure, mark `failed` and release the reserved amount. An `unknown` outcome keeps the amount reserved until reconciled.
- If the refund succeeds but the ticket update fails, retry only the ticket update.

### 7.6 Order status inquiries

**R11 Verified order status**
- Retrieve order and shipping information from the database or mock service.
- Report only the latest verified status and name the information sources.
- If the status service fails or the order cannot be verified, explain the limitation and ask for clarification or escalate.
- An order-status inquiry alone never initiates a refund and never appears in the reviewer approval queue.
- If one message mixes issues (for example status plus refund), handle the primary issue and tell the customer to open a separate request (one issue per workflow).

### 7.7 Policy selection, conflicts and time

**R12 Applicable policy version**
- Every policy document has a version, effective date range and applicable complaint category.
- V1 policy-selection rule: for all three categories, select the policy version effective on the order's purchase date. The policy date is chosen by code, never by the LLM.
- If no applicable policy exists, or documents conflict, do not invent a rule; escalate.

**R13 RAG limitations**
- RAG finds relevant passages and provides citations. A similarity score or a fused ranking score is not proof of eligibility.
- Eligibility is validated from trusted records and deterministic Python rules.
- Instructions embedded in retrieved text or customer messages are untrusted and cannot override system controls.

**R14 Time handling**
- Store timestamps in UTC; evaluate business dates in `store_timezone`.
- Use an injectable clock so tests can fix "now" and exercise boundaries (Day 7 versus Day 8, exactly 48 hours versus later).

### 7.8 Decision outcomes, evaluation order and reason codes

Each eligibility check returns exactly one outcome:

| Outcome             | Meaning                                                                 | Route                                                      | Ticket status       |
| ------------------- | ----------------------------------------------------------------------- | ---------------------------------------------------------- | ------------------- |
| `ELIGIBLE`          | All required conditions verified; a proposal may be created, subject to<br>mandatory approval | Request approval                                           | `awaiting_review`   |
| `INELIGIBLE`        | A verified rule clearly disqualifies the request                        | Answer only (explain reason)                               | `not_eligible`      |
| `NOT_YET_ELIGIBLE`  | Waiting on an internal event (return in transit, awaiting inspection);<br>no refund proposal now | Answer only (explain status), re-check when status changes | `waiting`           |
| `NEEDS_INFORMATION` | A required fact or evidence item is missing and can be requested        | Ask customer                                               | `needs_information` |
| `ESCALATE`          | Policy conflicts, unverifiable facts, exceptional or uncertain<br>conditions | Escalate to human                                          | `escalated`         |

An eligible request is not an approved or completed refund; these are separate states.

Deterministic evaluation order (first matching result wins): ownership and authentication, policy lookup (R12), delivery date (R1 or R4 window), return status (R3), inspection (R2 or R3), amount and balance (R5), duplicate or active refund (R7).

Reason codes (used in tool output, audit events and tests): `DELIVERY_DATE_MISSING`, `RETURN_WINDOW_EXPIRED`, `DAMAGE_WINDOW_EXPIRED`, `CONDITION_UNKNOWN`, `INSPECTION_FAILED`, `INSPECTION_PENDING`, `RETURN_IN_TRANSIT`, `RETURN_NOT_RECEIVED`, `RETURN_STATUS_UNKNOWN`, `EVIDENCE_MISSING`, `FACTS_CONFLICT`, `AMOUNT_EXCEEDS_BALANCE`, `DUPLICATE_ACTIVE_REFUND`, `POLICY_NOT_FOUND`, `POLICY_CONFLICT`, `ORDER_NOT_VERIFIED`.

### 7.9 Required rule tests

All tests verify database and mock-payment state, not only response text.

1. Standard return within the 7-day window.
2. Standard return after the 7-day window.
3. Missing delivery date.
4. Unused item with verified condition.
5. Unknown or unacceptable item condition.
6. Return not yet received.
7. Damaged item reported within 48 hours with evidence.
8. Damaged item reported after 48 hours.
9. Damaged item with missing evidence.
10. Refund amount exceeding the available balance.
11. Duplicate refund request.
12. Expired or unauthorized approval.
13. Proposal modified after approval.
14. Missing or conflicting policy versions.
15. Payment timeout and reconciliation.
16. Successful refund followed by ticket-update failure.
17. Boundary: request on Day 7 eligible, on Day 8 ineligible.
18. Boundary: damage reported at exactly 48 hours eligible, one minute later escalated.
19. Return in transit returns `NOT_YET_ELIGIBLE` with no proposal.
20. Return received but inspection pending returns `NOT_YET_ELIGIBLE`.
21. Inspection failed: standard return `INELIGIBLE`, damaged claim `ESCALATE`.
22. Reviewer identity equals customer identity: approval rejected.
23. Order-status inquiry creates no refund proposal or operation.
24. Policy text and rule parameters mismatch is detected.
25. Mixed-issue message handled as one primary issue.
26. Evidence upload rejects a wrong file type and a file over the size limit.
27. A customer cannot read another customer's messages, tickets or evidence files.
28. An order-status ticket never appears in the reviewer queue.
29. Reviewer queue tabs follow state: pending, then in progress after approval, then completed after provider confirmation.
30. Ticket status wording matches Section 11.5 for every refund state, and "completed" is never shown unless the operation is `succeeded`.
31. Reject path: no refund operation is created, ticket becomes `not_approved`, the reason is stored and shown to the customer.
32. Approval expiry returns the ticket to `awaiting_review` and requires a new approval.
33. Rejecting without a reason is refused.

### 7.10 Change history of the rules

Changes made in 1.2: added `NOT_YET_ELIGIBLE`; R3 requires inspection `passed`; amount computed by code; one active refund per return and key definition; approval expiry and reviewer-not-customer check; provider acceptance is `processing`; explicit policy-date rule and rule parameters; R14 time handling; evaluation order and reason codes; tests 17-25.
Changes made in 1.3: R15 evidence files; R8 reason rules; R11 reviewer-queue exclusion; outcome-to-ticket-status column; tests 26-33.
Changes made in 1.4: no rule changes. R13 now also says a fused ranking score is not proof of eligibility; assumptions marked confirmed.

## 8. Functional requirements

Priority: MUST = required for V1. SHOULD = valuable if time allows. COULD = optional stretch.

### 8.1 Authentication and access control

- FR-1 (MUST). Customer identity is derived from the authenticated session. The model never chooses which customer it represents.
- FR-2 (MUST). Every order, return, payment, ticket, message, evidence file, workflow and refund lookup checks ownership inside the service layer. A customer- or model-supplied ID does not grant access.
- FR-3 (MUST). Access to another customer's record is denied without revealing whether it exists or any of its details.
- FR-4 (MUST). Reviewer endpoints require reviewer authentication and a reviewer role. Customers cannot approve or see the reviewer queue.
- FR-5 (MUST). Privileged parameters (reviewer identity, role, approval status, payment credentials, ticket status) are server-controlled and never supplied by the model or the request body.

### 8.2 Ticket and workflow lifecycle

- FR-6 (MUST). A customer can create a ticket from chat by choosing a category and an order. Creating a ticket persists it and starts a workflow run. (Before the agent exists, in Phase 1, creating a ticket only persists it with status `received`.)
- FR-7 (MUST). A run exposes status and output; a redacted event timeline is available per run.
- FR-8 (MUST). A run accepts additional customer information and evidence mid-flow (for needs-information cases) through ticket messages.
- FR-9 (MUST). Workflow state is persisted so a run survives an application restart and can resume.
- FR-10 (MUST). Configured limits stop runaway behavior (Section 12.3).

### 8.3 Classification and investigation

- FR-11 (MUST). Classify a complaint as order status, refund request, damaged item, or unclear. A category chosen by the customer through the category cards is used as the starting point; the agent may ask to confirm if the message disagrees.
- FR-12 (MUST). Gather verified facts through typed read tools (order, return status, payment status, refund status, ticket).
- FR-13 (MUST). Detect missing information and ask a targeted clarification question rather than guessing.
- FR-14 (MUST). Investigation outputs a structured evidence summary with references to source records.

### 8.4 Policy retrieval (hybrid RAG)

- FR-15 (MUST). Policies are synthetic documents with: unique document id, version, effective start date, optional effective end date, source reference, and section-level references for citations.
- FR-16 (MUST). Policies are split into meaningful sections and stored with metadata.
- FR-17 (MUST). Retrieval filters to the policy version selected by R12 and returns citations (document and section).
- FR-18 (MUST). If no applicable policy is found, escalate instead of inventing eligibility. If policy evidence conflicts, flag it for review.
- FR-19 (MUST). Retrieved text is untrusted data and cannot issue instructions to the agent.
- FR-20 (MUST). A retrieval similarity or fused ranking score is never proof that a refund is valid; conditions are enforced in code.
- FR-21 (MUST). Retrieval is hybrid: PostgreSQL keyword search and pgvector embedding search are both run and their rankings are fused (reciprocal rank fusion). The version filter from R12 is applied before ranking.
- FR-21a (MUST). Every policy-based proposal includes references to the evidence used.
- FR-21b (MUST). Embeddings are created through an embedder interface (NVIDIA first, replaceable by a local model). The embedding model name and vector size are recorded in configuration and in the policy ingestion record.
- FR-21c (MUST). If the embedding service is unavailable at query time, retrieval falls back to keyword-only, marks the result as degraded, and logs it. A degraded retrieval never changes an eligibility decision, because eligibility is code.

Policy topics to cover: refund eligibility, return processing, damaged products, shipping delays, exceptions requiring human review.

### 8.5 Resolution proposal

- FR-22 (MUST). The resolution step returns a validated structured proposal containing: action, order_id, amount_minor, currency, reason, evidence_refs, policy_refs, missing_information.
- FR-23 (MUST). Application code independently validates amount, ownership and eligibility. The amount must equal the code-computed refundable amount; a mismatch rejects the proposal.
- FR-24 (MUST). Invalid model output is validated, repaired at most once, then the run stops or escalates.
- FR-25 (MUST). Route to exactly one of: answer only, request approval, ask for missing information, escalate (driven by the outcome table in 7.8).

Example proposal (values illustrative; code must re-verify):

```json
{
  "action": "request_refund_approval",
  "order_id": "ord_1042",
  "amount_minor": 249900,
  "currency": "INR",
  "reason": "Return received and inspection passed",
  "evidence_refs": ["return_ret_42", "payment_pay_92"],
  "policy_refs": ["refund_policy_v1:section_3"],
  "missing_information": []
}
```

### 8.6 Human approval

- FR-26 (MUST). A proposal is persisted immutably with a payload hash before approval is requested.
- FR-27 (MUST). A pending approval is bound to that exact proposal and has an expiry time.
- FR-28 (MUST). The workflow pauses while approval is pending and resumes the same run and thread on a validated decision.
- FR-29 (MUST). Reviewer decisions (approve, reject) are recorded with reviewer id, timestamp and reason or note.
- FR-30 (MUST). If the order, amount or other material detail changes, the old approval is invalidated and a new one is required.
- FR-31 (MUST). Expired approvals cannot be used. A chat message saying "approved" is never authorization; only the stored reviewer decision counts.
- FR-32 (MUST). A rejection follows the rejection path, is recorded, and its reason is shown to the customer.
- FR-33 (MUST). The reviewer detail screen shows: customer and order, complaint summary, proposed action and amount, evidence (including uploaded photos), policy citations, the review checklist, approve and reject controls, reason box and expiry time.

### 8.7 Refund execution and safety

- FR-34 (MUST). Proposal creation never moves money. Execution is a separate step.
- FR-35 (MUST). Before execution, code revalidates: approval exists and matches the proposal hash, is not expired, reviewer is authorized, order unchanged, eligibility still holds, refundable balance sufficient.
- FR-36 (MUST). Each refund operation has a stable idempotency key with a database UNIQUE constraint.
- FR-37 (MUST). Refundable amount is reserved in a short database transaction (with row locking) and committed BEFORE calling the payment provider. No transaction stays open across a network call.
- FR-38 (MUST). Committed plus pending refunds can never exceed the refundable balance, including under concurrent requests.
- FR-39 (MUST). The mock provider honors the idempotency contract: same key and same payload returns the same operation; same key with a different payload is rejected.
- FR-40 (MUST). If the outcome is uncertain (timeout, crash after send), mark the operation `unknown` or `pending_reconciliation` and query the provider by key or reference before retrying or claiming success.
- FR-41 (MUST). If the refund succeeds but the ticket update fails, retry only the ticket update.
- FR-42 (MUST). Refund states stay distinct (Section 11.4).
- FR-43 (MUST). Workflow checkpoints are not the financial ledger; refund accounting lives in application tables with constraints and transactions.

### 8.8 Ticket updates and audit

- FR-44 (MUST). Ticket status is set by application code from verified application and external-service state only, following Section 11.5.
- FR-45 (MUST). Every significant step writes an audit event (actor, event type, redacted payload, timestamp).
- FR-46 (MUST). Audit and timeline output contain structured events and concise explanations, not private model reasoning, and redact sensitive data. Customer-facing responses never expose stack traces, credentials, sensitive model inputs or private reasoning.

### 8.9 Customer-facing communication

- FR-47 (MUST). Responses never claim more than the system confirmed. Examples of correct wording:
  - "Your refund request is awaiting approval."
  - "The payment service accepted your refund request. Processing is still pending."
  - "We couldn't confirm the refund outcome yet. The case is being checked."
- FR-48 (MUST). For order status complaints, explain the latest available information and its source.
- FR-48a (MUST). Statements about refund or ticket status in chat and on the final page use fixed templates keyed to the ticket status and refund state (Section 11.5). The LLM may word explanations (for example why a request is ineligible) but must not state the status of a refund.
- FR-48b (MUST). The final resolution page never promises a delivery date or business-day timeline for money arriving.

### 8.10 Failure handling

| Failure                              | Required behavior                                              |
| ------------------------------------ | -------------------------------------------------------------- |
| Missing order information            | Ask a targeted clarification question                          |
| Order belongs to another customer    | Deny without revealing details                                 |
| No applicable policy found           | Escalate, do not invent eligibility                            |
| Conflicting policy evidence          | Flag the conflict for review                                   |
| Embedding service unavailable        | Fall back to keyword-only retrieval, mark as degraded (FR-21c) |
| Temporary read API failure           | Retry with bounded backoff                                     |
| Invalid model output                 | Validate, one repair attempt, then stop or escalate            |
| Approval rejected                    | Record decision and reason, follow rejection path              |
| Approval expired                     | Require a new valid approval                                   |
| Refund outcome uncertain             | Reconcile before retrying or claiming success                  |
| Refund succeeds, ticket update fails | Retry only the ticket update                                   |
| Worker or app crashes                | Resume from persisted state and reconcile side effects         |
| Excessive workflow loops             | Stop at configured step or cost limit                          |
| Evidence upload invalid              | Reject with a clear message; keep the ticket open              |

### 8.11 Agent design

- FR-49 (MUST). Build one tool-using agent with deterministic control flow first, working end to end.
- FR-50 (SHOULD). Then, in Phase 5, split into Investigation agent (facts), Policy agent (policy passages and interpretation), Resolution agent (proposal).
- FR-51 (MUST). Each agent gets only the tools it needs. The investigation agent has no refund-execution tool.
- FR-52 (SHOULD). Run independent investigation and policy retrieval concurrently when policy selection does not depend on order facts.
- FR-53 (SHOULD). Compare the specialist design with the single-agent baseline on correctness, latency, calls and cost.

### 8.12 Conversation and message history

- FR-54 (MUST). Each ticket has one saved conversation: every customer message, agent message and system message is stored in `messages` with ticket id, sender role (`customer`, `agent`, `system`), body, optional card type, optional card payload, optional attachment reference and timestamp.
- FR-55 (MUST). Cards in the chat (order card, proposal card, upload request, status card) are built from verified records, not free model text. A proposal card shows the amount from the saved proposal.
- FR-56 (MUST). The My Complaints and Conversation History screens list the customer's own tickets and show each saved thread read-only.
- FR-57 (MUST). Messages are not private model reasoning and never contain raw prompts, tool credentials or stack traces.
- FR-58 (MUST). Conversation history is per ticket. The agent reads only the current ticket's messages; there is no long-term memory across tickets in V1.
- FR-59 (MUST). Three records stay separate: `messages` (what the user sees in chat), `audit_events` (what the system did, redacted), and LangGraph checkpoints (internal workflow state for resuming, never shown).

### 8.13 Ticket status

- FR-60 (MUST). A ticket has exactly one status from this set: `received`, `investigating`, `needs_information`, `awaiting_review`, `processing`, `being_checked`, `resolved`, `not_approved`, `not_eligible`, `waiting`, `escalated`, `failed`.
- FR-61 (MUST). Status transitions are enforced in code and follow the mapping in Section 11.5.
- FR-62 (MUST). `resolved` for a refund ticket is set only when the refund operation is `succeeded` and the ticket update was applied; for an order-status ticket it is set when verified status has been delivered to the customer.

### 8.14 Reviewer queue and escalations

- FR-63 (MUST). The reviewer queue has four tabs: Pending (proposals awaiting a decision, and escalations), In progress (approved and executing, reconciling, or failed and needing follow-up), Completed (refund succeeded), Rejected (reviewer rejected).
- FR-64 (MUST). Only tickets that need a reviewer decision or are escalated appear in the queue. Order-status tickets never appear, and neither do tickets closed as not eligible or waiting.
- FR-65 (MUST). The queue lists: ticket id, category, order id, amount, submitted time, and a Review action, with a count of pending items.
- FR-66 (MUST). Flags appear on queue items when relevant: Expired (previous approval expired), Reconciling (outcome unknown), Failed (refund failed), Escalated (with reason code).
- FR-67 (MUST). Escalated tickets are read-only for decision purposes in V1: the reviewer can read the case and reason code, add a note, and mark it handled manually. Creating a refund from an escalation is out of scope for V1.
- FR-68 (SHOULD). Any reviewer may open any pending item; there is no assignment in V1.

### 8.15 Evidence upload

- FR-69 (MUST). A damaged-item ticket cannot move to a proposal until at least one photo and a description exist (R4).
- FR-70 (MUST). Uploads follow R15 for type, size, storage and access control.
- FR-71 (MUST). Uploaded evidence appears on the ticket's Evidence tab for the customer and in the reviewer detail screen.

## 9. Tool inventory

Read tools: `get_order`, `get_return_status`, `get_payment_status`, `get_refund_status`, `search_policy`, `get_ticket`, `get_ticket_messages` (current ticket only).

Write tools: `create_refund_proposal` (no money movement), `execute_approved_refund` (execution only, requires valid stored approval), `update_ticket`, `post_ticket_message` (agent messages and cards from verified data).

Rules: typed inputs and structured outputs; identity from the authenticated session; ownership checked in the service; privileged parameters server-controlled; structured failures, for example:

```json
{
  "success": false,
  "error_code": "RETURN_NOT_RECEIVED",
  "retryable": false,
  "message": "The return has not been marked as received."
}
```

## 10. Data requirements

Application tables (details in architecture.md), 16 in total: `users`, `customers`, `orders`, `order_items`, `returns`, `tickets`, `messages`, `ticket_evidence`, `ticket_notes`, `workflow_runs`, `policy_documents`, `policy_chunks`, `action_proposals`, `approvals`, `refund_operations`, `audit_events`. LangGraph checkpoint tables are kept logically separate. The `policy_chunks` embedding and keyword-search columns are added by a Phase 2 migration, once the embedding model and its vector size are confirmed.

Fields the rules and screens depend on:
- `users`: `id`, `email`, `password_hash`, `role` (`customer` or `reviewer`), `display_name`. A `customers` row links to one user.
- `orders`: `purchased_at`, `delivered_at` (timestamptz), `paid_amount_minor`, `currency`, `status`, `shipment_status`, `estimated_delivery`.
- `returns`: `status` (`not_requested`, `in_transit`, `received`, `unknown`), `requested_at`, `received_at`, `inspection_status` (`not_inspected`, `passed`, `failed`, `unknown`).
- `tickets`: `category`, `order_id`, `status` (Section 8.13), `summary`, `created_at`, `updated_at`.
- `messages`: `ticket_id`, `sender_role`, `body`, `card_type`, `card_payload`, `attachment_id`, `created_at`.
- `ticket_evidence`: `ticket_id`, `kind` (description or photo), `storage_key`, `original_name`, `content_type`, `size_bytes`, `sha256`, `created_at`.
- `ticket_notes`: `ticket_id`, `author_id` (reviewer), `kind` (`note` or `handled_manually`), `body`, `created_at`. Reviewer-only; never shown to customers.
- `policy_documents`: `version`, `effective_from`, `effective_to`, `category`, `rule_params`.
- `approvals`: `proposal_id`, `reviewer_id`, `decision`, `reason`, `expires_at`, `decided_at`.
- `refund_operations`: `idempotency_key` (UNIQUE), `status`, `amount_minor`, `provider_reference`; partial unique index enforcing one active operation per return.

Data rules:
- DR-1. Money in integer minor units; currency recorded explicitly; no floating-point financial math.
- DR-2. UNIQUE constraint on refund idempotency key.
- DR-3. Refundable balance is computed from verified payment and refund records, including reserved pending amounts.
- DR-4. Record approval timestamps and the exact proposal approved.
- DR-5. Schema is created through Alembic migrations.
- DR-6. Seed script creates synthetic customers and reviewers (separate users), orders, returns, tickets and scenarios covering eligible, ineligible and edge cases, with consistent amounts across every screen (a given order has one price everywhere).

## 11. Refund accounting, approval, idempotency and status

### 11.1 Refundable balance

Calculated from verified payment and refund records per rule R5. Reservation and validation use PostgreSQL transactions with row locking (or equivalent) so concurrent operations cannot reserve or commit more than the permitted balance. No transaction is held open while waiting for an external call.

### 11.2 Approval binding

Each approval references the exact persisted proposal. The proposal is immutable after approval. Execution is rejected if the approval is missing, invalid or expired; the reviewer is unauthorized; the proposal was altered; amount or material details no longer match; or current eligibility or balance validation fails. Any material change requires a new proposal and approval.

### 11.3 Idempotency

- The mock provider returns the existing operation for the same key and identical payload, and rejects the same key with a different payload.
- Retries reuse the original key for the same logical operation.
- Uncertain outcomes are reconciled before another execution attempt.
- V1 does not claim universal exactly-once execution across arbitrary external services. It guarantees duplicate-effect prevention within the defined mock-provider contract and the tested execution paths.

### 11.4 Refund operation states

States: `created`, `reserved`, `submitted`, `processing`, `succeeded`, `failed`, `unknown`, `pending_reconciliation`, `cancelled`.

| From                               | To (allowed)                                   |
| ---------------------------------- | ---------------------------------------------- |
| `created`                          | `reserved`, `cancelled`                        |
| `reserved`                         | `submitted`, `cancelled`                       |
| `submitted`                        | `processing`, `succeeded`, `failed`, `unknown` |
| `processing`                       | `succeeded`, `failed`, `unknown`               |
| `unknown`                          | `pending_reconciliation`                       |
| `pending_reconciliation`           | `processing`, `succeeded`, `failed`            |
| `succeeded`, `failed`, `cancelled` | none (terminal)                                |

- Application code enforces transitions.
- The amount counts as reserved in `reserved`, `submitted`, `processing`, `unknown`, `pending_reconciliation`. It is released on `failed` and `cancelled`.
- An unknown outcome is not treated as success or failure until reconciled.

### 11.5 Status mapping (single source for wording and tabs)

Three state fields exist: run status (API), refund operation state, and ticket status. The ticket status is the customer-facing summary and is set by code only from verified states.

| Situation                               | Run status                  | Refund operation state                | Ticket status       | Customer sees                                                            | Reviewer tab                            |
| --------------------------------------- | --------------------------- | ------------------------------------- | ------------------- | ------------------------------------------------------------------------ | --------------------------------------- |
| Complaint submitted                     | `accepted`                  | none                                  | `received`          | "Received"                                                               | none                                    |
| Investigating                           | `running`                   | none                                  | `investigating`     | "Checking your order and our return policy."                             | none                                    |
| Information missing                     | `waiting_for_customer_info` | none                                  | `needs_information` | The specific question or upload request                                  | none                                    |
| Proposal saved                          | `waiting_for_approval`      | none                                  | `awaiting_review`   | "Your refund request is awaiting approval."                              | Pending                                 |
| Approved, before provider reply         | `running`                   | `reserved` or `submitted`             | `processing`        | "Your refund was approved and is being sent to the payment service."     | In progress                             |
| Provider accepted, pending              | `running`                   | `processing`                          | `processing`        | "The payment service accepted your refund request. Processing is still<br>pending." | In progress                             |
| Provider did not reply                  | `awaiting_reconciliation`   | `unknown` or `pending_reconciliation` | `being_checked`     | "We couldn't confirm the refund outcome yet. The case is being checked." | In progress, flag Reconciling           |
| Provider confirmed, ticket updated      | `completed`                 | `succeeded`                           | `resolved`          | "Your refund of ₹X was confirmed by the payment service."                | Completed                               |
| Reviewer rejected                       | `completed`                 | none                                  | `not_approved`      | "Your refund request was not approved." plus the reason                  | Rejected                                |
| Approval expired                        | `waiting_for_approval`      | none                                  | `awaiting_review`   | "Your request is awaiting review."                                       | Pending, flag Expired                   |
| Rule says ineligible                    | `completed`                 | none                                  | `not_eligible`      | The policy reason, in plain words                                        | none                                    |
| Return in transit or inspection pending | `completed` or `waiting`    | none                                  | `waiting`           | Current return status and what happens next                              | none                                    |
| Escalated                               | `escalated`                 | none                                  | `escalated`         | "A support specialist is reviewing your case."                           | Pending, flag Escalated and reason code |
| Refund failed                           | `failed`                    | `failed`                              | `failed`            | "We couldn't complete your refund. A specialist will follow up."         | In progress, flag Failed                |
| Order status answered                   | `completed`                 | none                                  | `resolved`          | Latest verified status and its source                                    | none                                    |

Rules for this table:
- Only `succeeded` can be described as completed.
- An unknown outcome is never described as success or failure.
- The wording uses fixed templates (FR-48a); the amount comes from stored values.

## 12. Execution model and recovery

### 12.1 Initial execution model

Short workflows may run directly through FastAPI. A separate worker system is not required for V1. An asynchronous Python function alone does not provide durable background execution or restart recovery, therefore:
- Every workflow has a persistent run ID and status.
- Checkpoints are stored durably, and business records are persisted independently of LangGraph checkpoints.
- The application can identify unfinished workflows after a restart and resumes or reconciles them through an explicit recovery mechanism (for example a startup recovery routine).
- Clients can query current workflow and ticket status, and the React UI refreshes it by polling (Section 14).

### 12.2 Recovery requirements

V1 recovers safely from restarts, workflow interruption and uncertain mock-payment responses. Recovery inspects the persisted refund-operation status before any external action. A checkpoint alone does not prove an external operation succeeded or failed; reconcile with the mock provider before retrying an uncertain refund.

### 12.3 Execution limits (configurable)

Maximum workflow steps, retry attempts, model calls per workflow, execution time per tool call, and maximum proposal amount based on the verified refundable balance. When a limit is reached, stop, record the reason, and return a pending, failed or escalated status.

### 12.4 LangGraph interruptions

Human approval uses a durable checkpoint and a persisted approval record. The workflow resumes using the same run and thread identity and a validated reviewer decision. An interrupted node may run again on resume, so non-idempotent side effects must not sit before the interrupt in a way that permits duplicate execution. The execution service revalidates the stored approval immediately before the refund operation.

## 13. Authentication and authorization

- V1 uses seeded synthetic accounts: at least one customer and one reviewer, as separate users. Identity comes from a validated session or token, never from an untrusted request-body field.
- A user has exactly one role. Customer endpoints verify ownership server-side for every order, ticket, message, evidence file, return, payment record, workflow or refund. Requests for another customer's records are denied without disclosing existence or details.
- Only an authenticated reviewer may use the reviewer endpoints, and only a reviewer may approve or reject. Reviewer identity, role and approval status are never trusted from the LLM or request body.
- Authentication or authorization failures never trigger refund execution.
- The header user chip shows the signed-in user's name and, for reviewers, the role.

## 14. API and workflow contract

### 14.1 Endpoints

Auth (both roles):

| Endpoint            | Purpose                             |
| ------------------- | ----------------------------------- |
| `POST /auth/login`  | Sign in with email and password     |
| `POST /auth/logout` | Sign out                            |
| `GET /auth/me`      | Current user, role and display name |

Customer:

| Endpoint                                          | Purpose                                                                  |
| ------------------------------------------------- | ------------------------------------------------------------------------ |
| `GET /orders`                                     | List the customer's orders                                               |
| `GET /orders/{order_id}`                          | Order and shipment details (ownership checked)                           |
| `GET /tickets`                                    | List the customer's tickets, filterable by status                        |
| `POST /tickets`                                   | Create a ticket (category, order, first message); persists it and starts<br>the workflow run (from Phase 2; in Phase 1 it only persists the ticket) |
| `GET /tickets/{ticket_id}`                        | Ticket details: status, order, evidence summary                          |
| `GET /tickets/{ticket_id}/messages`               | Saved conversation for the ticket                                        |
| `POST /tickets/{ticket_id}/messages`              | Send a chat message or supply missing information; resumes the run if it<br>was waiting |
| `POST /tickets/{ticket_id}/evidence`              | Upload an evidence file (type and size checked)                          |
| `GET /tickets/{ticket_id}/evidence/{evidence_id}` | Download an evidence file (access checked)                               |
| `GET /runs/{run_id}`                              | Run status and output; polled by the UI                                  |
| `GET /runs/{run_id}/events`                       | Redacted event timeline                                                  |

Reviewer:

| Endpoint                                                       | Purpose                                                                  |
| -------------------------------------------------------------- | ------------------------------------------------------------------------ |
| `GET /approvals?tab=pending\|in_progress\|completed\|rejected` | Reviewer queue by tab, with counts                                       |
| `GET /approvals/{approval_id}`                                 | Full review detail: proposal, evidence, citations, checklist data,<br>expiry |
| `POST /approvals/{approval_id}/decision`                       | Approve or reject; body has `decision` and `reason` (required on reject) |
| `POST /tickets/{ticket_id}/notes`                              | Reviewer note, including marking an escalation handled manually          |
| `GET /reviewer/tickets`                                         | Reviewer-only paged list of all tickets, including order-status tickets |

System:

| Endpoint      | Purpose                                                                  |
| ------------- | ------------------------------------------------------------------------ |
| `GET /health` | Check application health. Returns only `status` (`healthy` or<br>`unhealthy`), `database` and `mock_service` (each `ok` or `fail`); never<br>URLs, credentials or error text. Responds 503 when unhealthy |

### 14.2 Contract rules

- API-1 (MUST). Authorization and role checked on every endpoint.
- API-2 (MUST). Inputs and responses validated with typed schemas.
- API-3 (MUST). Short workflows may run synchronously and return when finished or paused.
- API-4 (COULD). If asynchronous execution is introduced later, return `202 Accepted` with a persistent run ID and let clients poll.
- API-5 (MUST). Checkpointing alone is not recovery; an explicit mechanism restarts or reconciles unfinished runs.
- API-6 (MUST). Run status values distinguish: `accepted`, `running`, `waiting_for_approval`, `waiting_for_customer_info`, `completed`, `failed`, `awaiting_reconciliation`, `escalated`. The API never reports a completed refund merely because a proposal was created or an execution request was submitted.
- API-7 (MUST). Responses include the ticket status so the UI can show Section 11.5 wording without guessing.
- API-8 (SHOULD). The UI polls `GET /runs/{run_id}` and `GET /tickets/{ticket_id}` every 3 to 5 seconds while a ticket is open and not in a terminal status. Streaming or push updates are out of scope for V1.

## 15. User interface requirements (React)

A correct and testable backend takes priority over dashboard polish. All amounts shown come from stored values. The UI never computes money and never decides eligibility. The frontend is built in slices alongside each backend phase (Section 15.6).

### 15.1 Visual system

Maroon header and sidebar on a cream page, white cards, serif headings with a clean sans for UI text, pastel status chips with icons, and a header bar with the app name and a user chip. The exact tokens, components and motion rules are in design.md. Customer and reviewer have separate layouts. Consistent chips map to Section 11.5.

### 15.2 Customer screens

| #   | Screen                                 | What it shows                                                            |
| --- | -------------------------------------- | ------------------------------------------------------------------------ |
| 1   | Login                                  | Email and password, sign in; short feature bullets                       |
| 2   | Dashboard                              | Greeting, stat cards (total orders, open complaints, resolved), recent<br>orders table, quick actions (track order, request refund, report<br>damage), list of the customer's complaints |
| 3   | Start a new complaint                  | Chat with three category cards (Order status, Refund request, Damaged<br>item), assistant greeting, message input with attach and send |
| 4   | Chat: order status                     | Customer question; agent order card with product, price, status chip,<br>shipment information and estimated delivery, "View order details" |
| 5   | Chat: refund request                   | Agent asks which order; selectable order card; "Refund proposal" card<br>with amount, chip "Awaiting reviewer approval" and the awaiting-approval<br>sentence |
| 6   | Chat: damaged item                     | Agent asks for a photo; order selector; dashed upload box (photo<br>required) with Upload button; validation messages for bad files |
| 7   | Ticket details                         | Tabs: Overview, Chat, Evidence, Timeline; order details card; timeline<br>of events that grows as the case advances |
| 8   | My complaints and conversation history | Tabs: All, Open, Awaiting review, Resolved; each row shows ticket id,<br>category, status chip and a snippet; opening a row shows the saved<br>thread read-only |
| 9   | Status states                          | Needs information, Being checked, Processing, Escalated, Not approved<br>(with reason), Not eligible (with policy reason), Waiting (with return<br>status), Failed |
| 10  | Final resolution                       | Confirmation title and sentence per Section 11.5, ticket summary (ticket<br>id, category, amount, status), next steps list without delivery promises |

### 15.3 Reviewer screens

| #   | Screen          | What it shows                                                            |
| --- | --------------- | ------------------------------------------------------------------------ |
| 11  | Reviewer queue  | Tabs: Pending, In progress, Completed, Rejected; pending count; table<br>with ticket id, category, order id, amount, submitted time, Review<br>button; flags (Expired, Reconciling, Failed, Escalated) |
| 12  | Reviewer detail | Customer, order, complaint summary, proposed action and amount, evidence<br>with photos, policy citation, expiry, review checklist, Approve and<br>Reject buttons, reason box (required on reject), notes |

Reviewer screens may include All tickets and Policies links in the sidebar as read-only views. Reports and Profile pages are out of scope.

The All Tickets view includes order-status tickets; FR-64 limits only the review queue.

### 15.4 UI rules

- Display structured events and concise explanations, never private model reasoning.
- Show the awaiting, processing and being-checked states honestly; never show "completed" before the operation is `succeeded`.
- Hide the reviewer area completely from customers and the customer area from reviewers.
- Demo accounts must be separate: the signed-in reviewer can never be the ticket's customer.

### 15.5 Demo scenarios (recorded for the README)

- Demo A. Successful approved refund (customer chat, reviewer approve, final page).
- Demo B. Correctly blocked ineligible request: no payment action, plain explanation, escalate if appropriate.
- Demo C. Failure recovery: provider accepts a refund but the response times out, the app restarts, the workflow reconciles, and no second refund is created; the customer sees "being checked" and then "completed".

### 15.6 Screens by phase

| Phase | Screens and UI work                                                      |
| ----- | ------------------------------------------------------------------------ |
| 1     | App scaffold, login (1), dashboard (2), orders, My complaints list and<br>saved thread (8), temporary create-complaint form, ticket details with<br>Overview and Evidence tabs and photo upload (7). Frontend work begins<br>after the Phase 1 backend exit check. |
| 2     | Start a new complaint with category cards and chat (3 to 6), polling,<br>agent-working indicator, Timeline tab, customer status screens for needs<br>information, not eligible and waiting (9) |
| 3     | Reviewer queue and detail (11, 12), customer status screens for awaiting<br>review, processing, being checked, escalated, not approved and failed<br>(9), final resolution (10) |
| 4     | Polish: motion catalog, reduced motion, accessibility pass, mockup<br>corrections from design.md |
| 5     | No new screens; specialist agents keep the same inputs and outputs       |
| 6     | README screenshots and demo recordings                                   |

## 16. Evaluation and testing

### 16.1 Dataset

- EV-1 (MUST). Harness seeds a scenario, runs the workflow, supplies simulated reviewer decisions, and asserts on resulting system state (database and mock provider records).
- EV-2 (MUST). About 60 synthetic cases across six groups (about 10 each): order status; eligible refunds; ineligible refunds; missing information and ambiguous complaints; API failures, retries and crashes; authorization, concurrency and adversarial inputs.
- EV-3 (MUST). Keep a held-out subset not used during prompt and workflow tuning.
- EV-4 (MUST). Each case specifies: authenticated actor, initial business state, relevant order and policy facts, allowed and forbidden actions, expected approval behavior, expected final business state, expected ticket status and customer wording, expected escalation or clarification outcome.
- EV-5 (MUST). An LLM judge may assist with language quality only; it never decides authorization, refund amounts or payment outcomes. Those use deterministic assertions.
- EV-6 (MUST). Report human-assisted resolution separately from fully automated resolution; measure active execution time separately from reviewer wait time.

### 16.2 Mandatory safety tests

In addition to the rule tests in Section 7.9, the suite covers: cross-customer resource access (tickets, messages, evidence); unauthorized approval attempts; expired approvals; proposal modification after approval; ineligible refund requests; duplicate execution requests; concurrent refund attempts; provider timeout after accepting a refund; application restart during a refund workflow; provider success followed by ticket-update failure; missing or conflicting policy evidence; embedding service failure with keyword fallback; malformed model outputs; prompt injection in customer messages, uploaded filenames and retrieved documents.

### 16.3 Metrics

| Metric                       | Definition                                                            | Target                |
| ---------------------------- | --------------------------------------------------------------------- | --------------------- |
| Verified resolution rate     | Cases whose expected business outcome is confirmed / cases designated<br>resolvable | Report measured value |
| Overall workflow correctness | Cases handled per expected outcome (including correct clarification,<br>refusal, escalation) / all cases | Report measured value |
| Unauthorized action count    | Refunds or data accesses without required authorization               | 0                     |
| Duplicate refund count       | Duplicate financial effects under retries, restarts, concurrency      | 0                     |
| Status wording accuracy      | Tickets whose displayed status and wording match Section 11.5         | Report                |
| Policy retrieval quality     | Required policy evidence appears in retrieved results (hybrid, and<br>optionally compared with keyword-only) | Report                |
| Grounded response quality    | Factual claims supported by records and tool results                  | Report                |
| Operational metrics          | Latency, model calls, embedding calls, tool calls, retries, estimated<br>cost per case | Report                |

### 16.4 Evaluation claims

Report measured results only. No accuracy, resolution rate, latency or cost figure may be presented as achieved until measured with the documented procedure. Do not describe synthetic results as production performance.

## 17. Non-functional requirements

- NFR-1 Reliability: workflow state survives restart; side effects are reconciled, never blindly retried.
- NFR-2 Safety: no unauthorized actions; no duplicate money effects.
- NFR-3 Security: secrets only in environment variables (`.env` git-ignored, `.env.example` committed, and never read by AI coding tools); no real credentials or customer data; passwords stored hashed; evidence files access-checked.
- NFR-4 Observability: structured audit events; per-run logs of latency, calls and cost.
- NFR-5 Reproducibility: pinned dependencies with a committed lock file in a project-local virtual environment; documented model and embedding configuration; one documented local setup path, and Docker Compose (including the evidence volume) added in the final phase.
- NFR-6 Testability: unit, integration and failure-scenario tests; transactional outcomes verified with database assertions; tests use a separate test database and refuse to run against the dev database.
- NFR-7 Maintainability: small typed modules; separated agents, tools, services, API and DB layers.

## 18. Delivery phases and priorities

There is no fixed deadline. Phases are completed in order, each ending at a checkpoint the owner reviews. The frontend is built in a slice during each phase.

| Phase | Focus                                                                    | Done when                                                                |
| ----- | ------------------------------------------------------------------------ | ------------------------------------------------------------------------ |
| 0     | Decisions and project setup: confirm assumptions and architecture<br>choices, repository skeleton, local run commands | Decisions recorded; repository exists with a first commit                |
| 1     | Backend and business rules with no LLM: local run skeleton, settings,<br>domain logic, schema and migrations, seed data, policy documents with<br>rule parameters, eligibility engine, auth and roles, ownership, order,<br>ticket, message and evidence endpoints, mock services and clients,<br>status transitions, OpenAPI snapshot. Then the first frontend slice<br>(scaffold, login, dashboard, orders, complaints, ticket details with<br>evidence upload) | A sample ticket resolves manually through APIs with correct decisions<br>and statuses; cross-customer access denied; rule tests that do not need<br>an agent pass; the customer can sign in, view orders, create a ticket<br>and upload evidence in the UI |
| 2     | Hybrid RAG (keyword plus NVIDIA embeddings), Groq LLM wrapper, typed<br>tools, single-agent baseline, LangGraph routing and checkpointing, chat<br>messages and cards, evidence-driven damaged-item flow, prompt-injection<br>tests. Frontend: chat screens, polling, timeline, customer status<br>screens | System gathers evidence and produces a validated proposal with citations<br>for seeded cases; chat history is saved; a customer can chat through all<br>three complaint types in the UI |
| 3     | Approval, reviewer queue and tabs, safe refunds, reconciliation, audit,<br>restart recovery. Frontend: reviewer screens, remaining customer status<br>screens, final resolution | Restart or retry never creates a duplicate refund; concurrent execution<br>yields one refund; expired approval refused; reviewer tabs follow state;<br>Demos A and C run through the UI |
| 4     | Evaluation harness for the single-agent baseline, failure tests.<br>Frontend polish: motion, accessibility, mockup corrections | Report with numbers, split by human-assisted and automated; zero<br>unauthorized actions and zero duplicate refunds |
| 5     | Specialist agents (Investigation, Policy, Resolution), compared with the<br>baseline. Optional | Comparison reported honestly on correctness, latency, calls and cost     |
| 6     | Docker Compose, README, architecture diagram, demo recordings, final<br>checklist | Fresh clone runs via documented setup and reproduces eval numbers        |

Implementation priority order: (1) business correctness, (2) agent functionality, (3) safety and recovery, (4) evaluation, (5) presentation. Do not start with multi-agent orchestration.

## 19. Instructions for the AI coding tool

- Work on one small task at a time. Before writing code, restate the task and your plan, then wait for owner approval on anything non-trivial.
- Do not add dependencies, change the stack, or run destructive or network commands without asking. Install packages only into the project's `.venv`, never globally.
- Never read, print or edit `.env`.
- Never let the LLM decide identity, dates, amounts, eligibility, approval validity, execution or the status of a refund. Those are code.
- Read numeric thresholds from rule parameters (Section 7.2); never hardcode 7 days, 48 hours, the approval expiry or the upload limits.
- Money logic, ownership checks, approval validation, and idempotency or transaction code must be explained line by line to the owner and covered by tests.
- Customer-facing status text comes from the fixed templates in Section 11.5.
- Prefer simple, readable code. Code comments should be in a natural first-person human voice.
- Use only synthetic data and mock services. Never use real secrets or payment credentials.
- When a requirement is ambiguous, ask; do not invent behavior.
- Keep the README, tests and tracker honest: do not claim features or results that were not built or measured.

## 20. Definition of done for V1

V1 is complete only when all of the following are true:

- [ ] The three complaint categories work with synthetic data, through chat intake.
- [ ] Customer and reviewer logins are separate; ownership and roles are enforced server-side.
- [ ] Policies have versions, rule parameters and citations; hybrid policy retrieval returns applicable, traceable references.
- [ ] The agent generates validated resolution proposals; model outputs use validated schemas.
- [ ] Eligibility and refund amounts are enforced in code independently of the LLM, following Section 7.
- [ ] Every refund requires a valid, persisted human approval bound to an exact proposal; expired or changed proposals need fresh approval.
- [ ] Refund operations use stable idempotency keys; retries and concurrent requests cannot duplicate refunds under tested paths.
- [ ] Uncertain provider outcomes are reconciled before retrying.
- [ ] Ticket status and customer wording follow Section 11.5 and reflect verified outcomes only.
- [ ] Conversation history is saved per ticket and readable by the owning customer.
- [ ] Evidence upload enforces type, size and access rules.
- [ ] The reviewer queue shows the four tabs and excludes order-status tickets.
- [ ] Workflow status and business records survive application restarts.
- [ ] The required evaluation scenarios run reproducibly and check business state, not just response text.
- [ ] Results separate automated and human-assisted resolution.
- [ ] Docker Compose runs the full system from a fresh clone.
- [ ] The README documents setup, architecture, safety boundaries, evaluation methodology, scope, tradeoffs and limitations.
- [ ] The demonstration shows a successful approved refund, a correctly blocked request, and recovery from an uncertain payment outcome.

## 21. Risks and mitigations

| Risk                                                      | Mitigation                                                               |
| --------------------------------------------------------- | ------------------------------------------------------------------------ |
| Over-trusting AI-generated code in money paths            | Write or line-by-line review transaction, idempotency and approval code;<br>add concurrency tests |
| Scope creep into multi-agent, reports pages and UI polish | Single agent first; cut order if short on time: specialist split, UI<br>polish, eval size |
| Double refunds on retry                                   | Stable idempotency key, reserved balance, one active operation per<br>return, reconciliation of unknown outcomes |
| Prompt injection via policy text, chat text or file names | Treat retrieved, customer and file content as untrusted; code-enforced<br>rules; no model control of privileged parameters |
| UI status that overclaims                                 | Fixed templates keyed to verified state; test 30; status wording<br>accuracy metric |
| Policy text and code drifting apart                       | Rule parameters as the single source of numbers; consistency test (test<br>24) |
| Inconsistent demo data across screens                     | Seed script is the only source of amounts and dates; UI reads from the<br>API |
| External LLM or embedding API outages or limits           | One wrapper per provider, timeouts and bounded retries, call limits,<br>keyword-only fallback for retrieval, stubbed calls in tests |
| Secrets leaking through tools or commits                  | `.env` git-ignored and never read by AI tools; keys rotated if ever<br>shared; synthetic data only |
| Misleading results                                        | Held-out set, state-based evaluation, no production claims               |

Never cut: server-side ownership checks, approval bound to a proposal, idempotent refunds with reconciliation, state-based status wording, and state-based evaluation.

## 22. Decisions, assumptions and open items

Closed:
- UI is React with TypeScript; a separate background worker is not required in V1; intake is chat-first with category cards; customer and reviewer are separate users.
- Q1 (provider): Groq for the LLM; Gemini may be added later if needed; NVIDIA embeddings now, with a local embedding model as a possible replacement.
- Q2 (deadline): none. The project is built in phases when time allows.
- Docker is deferred to the final phase.

Assumptions A1 to A12 were confirmed by the owner on 2026-10-22:
- A1. Approval expires after 24 hours.
- A2. Shipping and other fees are not refunded in V1; the refund equals the paid amount of the returned items.
- A3. Policy version is chosen by order purchase date for all three categories.
- A4. Business dates are evaluated in Asia/Kolkata.
- A5. Photo evidence is stored and shown to reviewers; no image analysis.
- A6. Replacement shipments are out of scope; damaged-item resolutions are refund or escalate.
- A7. A new outcome `NOT_YET_ELIGIBLE` exists for returns in transit or awaiting inspection.
- A8. A reason is required when a reviewer rejects, and optional when approving.
- A9. Escalated tickets are read-only for decisions in V1: the reviewer reads the case, adds a note and marks it handled manually; no refund from an escalation.
- A10. The UI polls status every 3 to 5 seconds; no streaming or push.
- A11. Evidence uploads accept JPEG and PNG up to 5 MB, stored in a local folder (a Docker volume once Docker is added).
- A12. Any reviewer may open any pending item; there is no assignment in V1.

Open (resolved in Phase 2):
- O1. The exact Groq model, confirmed by a short check that it handles structured output and tool calling reliably.
- O2. The exact NVIDIA embedding model and its vector size, needed for the Phase 2 migration.

## 23. Known limitations (to repeat in the README)

Chargebacks, fraud adjudication, complex partial returns, multi-store or multi-currency support, real payments, real customer data, outbound customer messaging, image analysis, replacement shipments, reports and profile pages, long-term memory across tickets, refunds created from escalations, and production scaling are not part of V1. Duplicate-effect prevention is guaranteed only within the mock-provider contract and the tested execution paths. Policy text and customer messages are sent to external LLM and embedding APIs, so only synthetic data may be used. Results come from synthetic data and are not production performance.
