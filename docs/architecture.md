# Architecture: Customer Support Resolution Agent

Version: 1.1 (derived from prd.md v1.4)
Owner: Gayathri Bura
Purpose of this file: HOW the system is structured: tech stack, repository layout, backend layers, agents and workflow, API flows, database, and frontend. WHAT the system must do and the business rules live in prd.md. If this file conflicts with prd.md, stop and ask the owner. Do not guess.

Related files (written separately): prd.md, design.md, rules.md, tracker.md, memory.md.

### Changes in this version (1.1)

- Docker is deferred to Phase 6. Until then every part runs as a plain local process, with a project-local `.venv` (Sections 1, 2.3, 3, 11).
- Python packaging is a plain `venv` with `pip`, exact pins in `pyproject.toml` and a lock file made with `pip freeze`; `uv` is no longer used (Section 2.1).
- Groq is the LLM provider and NVIDIA the embedding provider; retrieval is hybrid (keyword plus embeddings), described in the new Section 6.3 (Sections 2.1, 5, 6.2, 6.3).
- All proposed choices from the earlier Section 15 are confirmed (Section 15).
- `/health` returns per-component status without leaking details (Section 8.2).
- Added `embedding_client.py` for the embedding API, and noted that the rules for external calls need a matching update (Sections 3, 4.2, 9).
- The frontend styling choice is plain CSS with design tokens (Section 2.2). Build order is mapped to Phases 0 to 6 (Section 14).
- Removed a stray trailing space and rewrote the old "Open from the PRD" line.

---

## 1. Architecture at a glance

Three deployable parts plus the database. Through Phase 5 they run locally as plain processes in separate terminals; Docker Compose is added in Phase 6.

```
                        ┌─────────────────────────────┐
                        │  frontend (React + TS)      │
                        │  customer UI + reviewer UI  │
                        └──────────────┬──────────────┘
                                       │ HTTP/JSON, cookie auth, polling
                        ┌──────────────▼──────────────┐
                        │  backend (FastAPI, Python)  │
                        │                             │
                        │  api  →  services  →  db    │
                        │            ▲                │
                        │            │ (only via      │
                        │            │  tools)        │
                        │  agents + workflows         │
                        │  (LangGraph, LLM, RAG)      │
                        └───┬──────────┬───────────┬──┘
                            │          │           │
         ┌──────────────────▼──┐  ┌────▼─────────┐ │ ┌──────────────────────────┐
         │ PostgreSQL          │  │ mock_services│ └►│ LLM (Groq) and embedding │
         │ app schema          │  │ (FastAPI)    │   │ (NVIDIA) APIs            │
         │ langgraph schema    │  │ payments,    │   │ via one wrapper each     │
         │ + pgvector          │  │ shipping,    │   └──────────────────────────┘
         └─────────────────────┘  │ ticketing    │
                  + evidence      └──────────────┘
                    folder (uploaded photos)
```

Core principle carried from the PRD: **the model proposes, application code decides.** The agents package can only read data and draft proposals. Everything that decides or moves money lives in `services/`, behind the API and the workflow's code nodes.

### 1.1 Separation rules

- **Frontend** never talks to the database, the LLM, the embedding service or the mock services. It only calls the backend API.
- **Backend** owns all business rules, authentication, authorization, statuses and customer-facing status wording.
- **Agents** live inside the backend as a package (`backend/app/agents`) and workflow package (`backend/app/workflows`). They are not a separate service in V1.
- **Mock services** are a separate small FastAPI app that simulates external systems. The backend reaches them only through client classes in `backend/app/clients`.

## 2. Technology stack

All choices below are confirmed by the owner (2026-10-22) unless marked as open.

### 2.1 Backend

| Concern                 | Choice                                                                   | Notes                                                                 |
| ----------------------- | ------------------------------------------------------------------------ | --------------------------------------------------------------------- |
| Language                | Python 3.11 or later                                                     | Type hints everywhere; the newest stable installed version is used    |
| Environment             | Project-local `.venv` at the repository root, plain `venv`               | Shared by the backend and the mock services; never install globally   |
| Web framework           | FastAPI                                                                  | Typed routers, dependency injection for auth                          |
| Server                  | uvicorn, started with `--env-file .env`                                  | python-dotenv loads the file at runtime; AI tools never open `.env`   |
| Validation and settings | Pydantic v2 (and pydantic-settings from P1-2)                            | API schemas, agent output schemas, settings                           |
| Database                | PostgreSQL with the pgvector extension                                   | Installed locally                                                     |
| ORM and migrations      | SQLAlchemy 2.x (synchronous) with psycopg 3, Alembic                     | Sync chosen for simpler transactions and locking                      |
| Workflow                | LangGraph                                                                | Checkpointer in Postgres (separate schema), `interrupt()` and<br>`Command(resume=...)` |
| LLM                     | Groq, behind `agents/llm_client.py`                                      | Exact model confirmed in Phase 2 after a structured-output and<br>tool-calling check; Gemini may be added later behind the same wrapper |
| Embeddings              | NVIDIA embedding model, behind an embedder interface                     | Exact model and vector size confirmed in Phase 2; a local model can<br>replace it |
| Retrieval               | Hybrid: PostgreSQL full-text search plus pgvector, fused with reciprocal<br>rank fusion | Section 6.3                                                           |
| HTTP client             | httpx                                                                    | Calls to mock services and to the embedding API, with timeouts        |
| Auth                    | Signed JWT (PyJWT) in an httpOnly cookie, passwords hashed with argon2   | Role claim: customer or reviewer                                      |
| Testing                 | pytest, httpx test client                                                | Real PostgreSQL test database in tests                                |
| Packaging               | `pyproject.toml` with exact pins, plus a lock file from<br>`pip freeze --exclude-editable` | Committed                                                             |
| Lint and types          | ruff, mypy (strict), import-linter                                       | Run before every task goes to review                                  |

### 2.2 Frontend

| Concern                  | Choice                                              | Notes                                                            |
| ------------------------ | --------------------------------------------------- | ---------------------------------------------------------------- |
| Framework                | React with TypeScript, built with Vite              | Fixed by PRD: React                                              |
| Routing                  | React Router                                        | Role-guarded route groups                                        |
| Server state and polling | TanStack Query                                      | `refetchInterval` for 3 to 5 second polling                      |
| API types                | Generated from the backend OpenAPI schema           | Avoids hand-written drift; generated files are never hand-edited |
| Styling                  | Plain CSS with design tokens in `styles/tokens.css` | Matches design.md; no CSS framework                              |
| Icons                    | Lucide                                              | Outline set from design.md                                       |
| Testing                  | Vitest and React Testing Library                    | Component tests for status rendering                             |

### 2.3 Infrastructure

| Concern                           | Choice                                                                   |
| --------------------------------- | ------------------------------------------------------------------------ |
| Local environment (Phases 0 to 5) | Plain processes in separate terminals: backend on 8000, mock services on<br>8100, frontend on 5173; PostgreSQL installed locally |
| Local environment (Phase 6)       | Docker Compose (postgres with pgvector, backend, mock_services,<br>frontend) |
| File storage                      | A git-ignored local folder (`EVIDENCE_DIR`); a Docker volume mounted at<br>the same path in Phase 6 |
| Configuration                     | Environment variables; `.env.example` committed, `.env` git-ignored and<br>never read by AI tools |

## 3. Repository layout

One monorepo with clearly separated top-level folders. The root is the project folder itself (there is no extra wrapper folder).

```
<project root>/
├── docs/
│   ├── prd.md
│   ├── architecture.md
│   ├── design.md
│   ├── rules.md
│   ├── tracker.md
│   └── memory.md
│
├── frontend/                          React + TypeScript app
│   ├── src/
│   │   ├── main.tsx
│   │   ├── app/                       router, providers, route guards
│   │   ├── api/                       typed API client, generated types, query hooks
│   │   ├── features/
│   │   │   ├── auth/                  login page, session hook
│   │   │   ├── customer/
│   │   │   │   ├── dashboard/
│   │   │   │   ├── chat/              category cards, message list, cards, input, upload
│   │   │   │   ├── tickets/           list, details tabs (overview, chat, evidence, timeline)
│   │   │   │   └── history/
│   │   │   └── reviewer/
│   │   │       ├── queue/             tabs, table, flags
│   │   │       └── detail/            proposal, evidence, checklist, decision form
│   │   ├── components/                shared UI: status chip, money text, timeline, layout shells
│   │   ├── lib/                       formatters (display only), constants
│   │   └── styles/                    tokens.css and component styles
│   ├── public/
│   ├── package.json
│   ├── vite.config.ts
│   └── Dockerfile                     added in Phase 6
│
├── backend/                           Python application (API + agents + workflow)
│   ├── app/
│   │   ├── main.py                    app factory, router registration, startup recovery hook
│   │   ├── config.py                  settings from environment (Pydantic settings)
│   │   │
│   │   ├── api/                       HTTP layer only
│   │   │   ├── deps.py                auth dependencies, db session, current user, role guards
│   │   │   ├── errors.py              error responses and exception handlers
│   │   │   └── routers/
│   │   │       ├── auth.py
│   │   │       ├── orders.py
│   │   │       ├── tickets.py
│   │   │       ├── messages.py
│   │   │       ├── evidence.py
│   │   │       ├── runs.py
│   │   │       ├── approvals.py       reviewer queue, detail, decision
│   │   │       └── health.py
│   │   │
│   │   ├── schemas/                   Pydantic models for API requests and responses
│   │   │
│   │   ├── domain/                    pure logic, no I/O
│   │   │   ├── enums.py               statuses, outcomes, reason codes, roles
│   │   │   ├── money.py               integer paise helpers
│   │   │   ├── state_machines.py      refund operation, ticket and run transitions
│   │   │   ├── status_messages.py     fixed customer wording keyed to status (prd 11.5)
│   │   │   └── clock.py               injectable clock
│   │   │
│   │   ├── services/                  business logic; the only place that decides
│   │   │   ├── health_service.py      database and mock service checks (generic results only)
│   │   │   ├── auth_service.py
│   │   │   ├── ownership.py           ownership checks used by every service
│   │   │   ├── eligibility.py         deterministic rules engine (prd section 7)
│   │   │   ├── policy_params.py       rule parameter loading and version selection
│   │   │   ├── ticket_service.py      ticket lifecycle and status updates
│   │   │   ├── message_service.py     saved conversation and cards
│   │   │   ├── evidence_service.py    upload validation, storage, access checks
│   │   │   ├── proposal_service.py    immutable proposals, payload hash
│   │   │   ├── approval_service.py    approvals, expiry, reviewer checks
│   │   │   ├── refund_service.py      reserve, execute, verify, reconcile
│   │   │   ├── run_service.py         workflow runs, status, recovery
│   │   │   ├── queue_service.py       reviewer queue tabs and flags
│   │   │   └── audit_service.py       audit events with redaction
│   │   │
│   │   ├── db/
│   │   │   ├── session.py             engine and session factory
│   │   │   ├── models/                SQLAlchemy models, one file per table group
│   │   │   └── repositories/          queries; no business decisions
│   │   │
│   │   ├── clients/                   adapters to external systems
│   │   │   ├── payment_client.py      idempotent refund calls, status lookup
│   │   │   ├── shipping_client.py
│   │   │   ├── ticketing_client.py
│   │   │   └── embedding_client.py    NVIDIA embedding API behind an embedder interface (Phase 2)
│   │   │
│   │   ├── policies/                  RAG support
│   │   │   ├── documents/             synthetic policy files with versions
│   │   │   ├── ingest.py              chunking, embedding and storing
│   │   │   └── retrieval.py           version-filtered hybrid search with citations
│   │   │
│   │   ├── tools/                     typed tools the agents may call
│   │   │   ├── read_tools.py          get_order, get_return_status, get_payment_status,
│   │   │   │                          get_refund_status, search_policy, get_ticket,
│   │   │   │                          get_ticket_messages
│   │   │   ├── write_tools.py         create_refund_proposal, update_ticket, post_ticket_message
│   │   │   ├── registry.py            named tool sets (allowlists) per agent
│   │   │   └── results.py             structured success and failure results
│   │   │
│   │   ├── agents/                    LLM-facing code only
│   │   │   ├── llm_client.py          Groq wrapper, retries, call limits, cost logging
│   │   │   ├── prompts/               versioned prompt files
│   │   │   ├── schemas.py             structured outputs (classification, evidence, proposal)
│   │   │   ├── classifier.py
│   │   │   ├── single_agent.py        V1 baseline
│   │   │   ├── investigation_agent.py specialist (Phase 5)
│   │   │   ├── policy_agent.py        specialist (Phase 5)
│   │   │   └── resolution_agent.py    specialist (Phase 5)
│   │   │
│   │   └── workflows/                 LangGraph orchestration
│   │       ├── state.py               typed workflow state
│   │       ├── graph.py               graph construction and routing
│   │       ├── nodes/                 one file per node (llm nodes and code nodes)
│   │       ├── routing.py             outcome to route mapping
│   │       ├── checkpointer.py        Postgres checkpointer setup
│   │       └── runner.py              start, resume, recover runs
│   │
│   ├── migrations/                    Alembic versions
│   ├── scripts/
│   │   ├── seed_data.py               customers, reviewers, orders, returns, tickets
│   │   ├── ingest_policies.py
│   │   └── phase1_walkthrough.py      Phase 1 exit check
│   ├── evals/
│   │   ├── datasets/                  about 60 cases, with held-out split
│   │   ├── run_evals.py
│   │   └── reports/
│   ├── tests/
│   │   ├── unit/                      eligibility, state machines, money, status messages
│   │   ├── integration/               API and database
│   │   └── failure_scenarios/         timeouts, crashes, concurrency, injection
│   ├── pyproject.toml
│   ├── requirements.lock              pinned versions from pip freeze
│   ├── alembic.ini
│   └── Dockerfile                     added in Phase 6
│
├── mock_services/                     separate FastAPI app simulating external systems
│   ├── app/
│   │   ├── main.py
│   │   ├── payments/                  idempotent refund API, fault injection
│   │   ├── shipping/
│   │   └── ticketing/
│   ├── pyproject.toml
│   └── Dockerfile                     added in Phase 6
│
├── .venv/                             project-local Python environment (git-ignored)
├── evidence_store/                    uploaded evidence files (git-ignored)
├── docker-compose.yml                 added in Phase 6
├── .env.example
├── .gitignore
└── README.md
```

## 4. Backend layers and dependency rules

### 4.1 Layers (top calls down, never up)

```
api/routers   ──►  services  ──►  db/repositories
                      │       ──►  clients  ──►  mock_services, embedding API
                      │       ──►  domain (pure)
workflows/nodes ──►  tools ──►  services
workflows/nodes ──►  agents (LLM calls)
agents ──►  tools (allowlisted only)
```

### 4.2 Hard rules

- R-A1. Routers contain no business logic. They validate input, call one service function, and shape the response.
- R-A2. Ownership and role checks live in services (`ownership.py`), not only in routers, so the workflow path is protected too.
- R-A3. `agents/` must not import `db/`, `services/` or `clients/`. Agents reach data only through tools.
- R-A4. Tools call services; they never contain business rules of their own.
- R-A5. No agent has `execute_approved_refund`. Execution is a code node in the workflow that calls `refund_service` directly after approval validation.
- R-A6. Only `services/` write ticket status, and only through `domain/state_machines.py`.
- R-A7. Customer-facing status text comes only from `domain/status_messages.py`.
- R-A8. Every external call goes through `clients/` with a timeout and structured errors. The one exception is the LLM provider, which is reached only through `agents/llm_client.py` with the same timeout and error rules. The embedding API is reached only through `clients/embedding_client.py`.
- R-A9. `domain/` has no I/O and no imports from other app layers.

Enforcement: an import-linter configuration fails the build when these directions are violated.

## 5. Agents and workflow (inside the backend)

### 5.1 What is LLM and what is code

| Step                                     | Type                                                    | Where                                                 |
| ---------------------------------------- | ------------------------------------------------------- | ----------------------------------------------------- |
| Authenticate, load user                  | Code                                                    | api deps, run start                                   |
| Classify complaint                       | LLM (structured output)                                 | `agents/classifier.py`                                |
| Gather order, return, payment facts      | Code via tools (agent chooses which tools, allowlisted) | `tools/read_tools.py`                                 |
| Embed the retrieval query                | Embedding API through code                              | `clients/embedding_client.py`                         |
| Retrieve policy passages (hybrid)        | Code via tool                                           | `policies/retrieval.py`                               |
| Check missing information                | Code (rules engine)                                     | `services/eligibility.py`                             |
| Run eligibility rules and compute amount | Code                                                    | `services/eligibility.py`                             |
| Draft resolution proposal                | LLM (structured output)                                 | `agents/single_agent.py`                              |
| Validate proposal against rules          | Code                                                    | `services/proposal_service.py`                        |
| Route (answer, approve, ask, escalate)   | Code                                                    | `workflows/routing.py`                                |
| Save proposal and request approval       | Code                                                    | workflow node, `proposal_service`, `approval_service` |
| Wait for reviewer                        | LangGraph `interrupt()`                                 | dedicated node                                        |
| Revalidate and execute refund            | Code                                                    | `refund_service`                                      |
| Verify provider result, update ticket    | Code                                                    | `refund_service`, `ticket_service`                    |
| Compose customer message                 | Code templates; LLM may word explanations only          | `status_messages.py`, agent text                      |

### 5.2 Workflow graph

```
start
  │
  ▼
load_context (code)  ── user, ticket, order ownership verified
  │
  ▼
classify (LLM)
  │
  ▼
gather_facts (agent + read tools)
  │
  ▼
retrieve_policy (tool, hybrid search)
  │
  ▼
run_rules (code)  ── outcome + reason codes + computed amount
  │
  ├─ NEEDS_INFORMATION ──► ask_customer ──► interrupt(wait for message) ──► gather_facts
  ├─ INELIGIBLE / NOT_YET_ELIGIBLE ──► answer_only ──► finish
  ├─ ESCALATE ──► escalate ──► finish
  └─ ELIGIBLE
        │
        ▼
     draft_proposal (LLM)
        │
        ▼
     validate_proposal (code)  ── amount equals computed amount, else reject or recompute once
        │
        ▼
     save_proposal (code)  ── immutable, payload hash, creates pending approval
        │
        ▼
     wait_for_approval (interrupt only, no side effects in this node)
        │
        ▼
     apply_decision (code)  ── reject path ──► not_approved ──► finish
        │ approved
        ▼
     execute_refund (code)  ── revalidate, reserve, call provider (section 7)
        │
        ▼
     verify_and_update (code)  ── ticket status, audit, customer message
        │
        ▼
     finish
```

Notes:
- `wait_for_approval` contains only the `interrupt()` call. All persistence happens in `save_proposal` before it, because an interrupted node restarts from its beginning when resumed.
- Order-status tickets run the same graph but end after `run_rules` with an answer; they never reach `draft_proposal`.
- The single-agent baseline implements `gather_facts` and `draft_proposal` as one tool-using agent. The Phase 5 specialist split replaces them with Investigation, Policy and Resolution agents, with the same inputs and outputs.

### 5.3 Workflow state (typed)

Fields: `run_id`, `ticket_id`, `authenticated_user_id`, `customer_id`, `order_id`, `complaint_category`, `verified_facts`, `policy_references`, `missing_information`, `eligibility_outcome`, `reason_codes`, `computed_amount_minor`, `proposed_action_id`, `approval_id`, `execution_status`, `external_result_reference`, `retry_counts`, `error_details`, `final_response`, `step_count`, `model_call_count`.

State holds ids and small structured facts. Money truth lives in database tables, never only in state.

### 5.4 Agent rules

- Each agent receives an allowlist from `tools/registry.py`. Investigation: read tools only. Policy: `search_policy` only. Resolution: no tools; it receives facts and policy as input and returns a structured proposal.
- Identity and ids that grant access (customer id, reviewer id) are injected by the tool layer from workflow state, not from model arguments.
- Model outputs are Pydantic-validated; one repair attempt, then escalate (FR-24).
- Customer messages, uploaded file names, and retrieved policy text are untrusted input. Prompts mark them as data; code never obeys instructions found in them.
- `llm_client.py` enforces: per-run model call limit, per-call timeout, retry with bounded backoff, token and cost logging per run.
- Prompts live in `agents/prompts/` with a version string recorded in audit events.

### 5.5 Checkpointing

- LangGraph's Postgres checkpointer uses its own schema (`langgraph`). Thread id equals the `run_id`.
- Checkpoints let a run resume; they are not the financial ledger. Refund state lives in `refund_operations`.

## 6. Database design

PostgreSQL with two schemas: `app` (business tables, below) and `langgraph` (checkpointer tables, created by the library). The pgvector extension is enabled in the database.

### 6.1 Conventions

- Primary keys: UUID. Human-readable `display_id` where users see ids (for example ORD102, TKT-102), unique.
- Money: BIGINT paise, with a `currency` column constrained to `INR`.
- Timestamps: `timestamptz`, stored in UTC.
- Enumerations: Postgres enums or text with CHECK constraints, mirrored by `domain/enums.py`.
- Every table has `created_at`; mutable tables have `updated_at`.
- Schema changes only through Alembic migrations.
- Two databases are used locally: a dev database and a test database. Tests refuse to run if both URLs are the same.

### 6.2 Tables (16)

| Table               | Key columns                                                             | Notes                                                                |
| ------------------- | ----------------------------------------------------------------------- | -------------------------------------------------------------------- |
| `users`             | id, email (unique), password_hash, role (`customer` or `reviewer`),<br>display_name | One role per user                                                    |
| `customers`         | id, user_id (unique, FK), name                                          | Links a customer user to business data                               |
| `orders`            | id, display_id, customer_id, status, currency, paid_amount_minor,<br>purchased_at, delivered_at | Shipment detail comes from the shipping mock                         |
| `order_items`       | id, order_id, product_name, quantity, paid_amount_minor                 | Product name stored here (no products table in V1)                   |
| `returns`           | id, order_id, status, requested_at, received_at, inspection_status      | Status and inspection enums per PRD                                  |
| `tickets`           | id, display_id, customer_id, order_id, category, status, summary,<br>created_at, updated_at | Status set only by code                                              |
| `messages`          | id, ticket_id, sender_role (`customer`, `agent`, `system`), body,<br>card_type, card_payload (jsonb), attachment_id, created_at | The saved conversation                                               |
| `ticket_evidence`   | id, ticket_id, kind, storage_key, original_name, content_type,<br>size_bytes, sha256, created_at | File itself is in the evidence folder                                |
| `ticket_notes`      | id, ticket_id, author_id (reviewer), kind (`note`, `handled_manually`),<br>body, created_at | Reviewer-only; not shown to customers                                |
| `workflow_runs`     | id, ticket_id, thread_id, status, started_at, completed_at, metrics<br>(jsonb) | Metrics: model calls, embedding calls, tool calls, retries, latency,<br>estimated cost |
| `policy_documents`  | id, document_key, version, category, effective_from, effective_to,<br>source_uri, rule_params (jsonb) | Rule parameters per version                                          |
| `policy_chunks`     | id, document_id, section_ref, content, metadata (jsonb); embedding and<br>keyword-search columns added in Phase 2 (Section 6.3) | For citations                                                        |
| `action_proposals`  | id, run_id, action_type, payload (jsonb), payload_hash, status,<br>created_at | Immutable payload                                                    |
| `approvals`         | id, proposal_id, status (`pending`, `approved`, `rejected`, `expired`,<br>`superseded`), reviewer_id, decision, reason, expires_at, decided_at | Bound to one proposal                                                |
| `refund_operations` | id, order_id, return_id, proposal_id, amount_minor, currency,<br>idempotency_key (unique), provider_reference, status, created_at,<br>updated_at | The financial ledger                                                 |
| `audit_events`      | id, run_id, ticket_id, actor, event_type, redacted_payload (jsonb),<br>created_at | Append-only                                                          |

`messages` and `audit_events` follow the redaction rules in Section 9: no raw prompts, credentials or stack traces.

### 6.3 Hybrid retrieval storage (added by a Phase 2 migration)

The Phase 1 migration creates `policy_chunks` without any embedding column, because the embedding model and its vector size are not confirmed until Phase 2. The Phase 2 migration adds:
- `embedding`: a pgvector column whose size equals the chosen NVIDIA model's output size.
- `search_vector`: a generated full-text search column over `content`, with a GIN index.
- Columns or metadata recording the embedding model name used for each chunk.

How retrieval works (`policies/retrieval.py`):
1. Code selects the policy version for the order's purchase date (rule R12). Only chunks of that version are searched.
2. Keyword search ranks the chunks with PostgreSQL full-text search.
3. The query is embedded through `clients/embedding_client.py` and chunks are ranked by vector similarity. The policy set is small, so an exact scan is enough and no approximate index is needed.
4. The two rankings are fused with reciprocal rank fusion. The fusion constant and the number of results are retrieval settings, not business thresholds.
5. Results return the passage text plus its citation: document, version and section.
6. If the embedding call fails, retrieval runs keyword-only, marks the result as degraded and logs it. This never changes an eligibility decision.
Embedding models that distinguish queries from passages are called with the matching input type at query time and ingest time.

### 6.4 Key constraints and indexes

- `refund_operations.idempotency_key` UNIQUE.
- Partial unique index: one active refund operation per return, `UNIQUE (return_id) WHERE status NOT IN ('failed', 'cancelled')`.
- CHECK `amount_minor > 0` on refund operations and proposals; CHECK `currency = 'INR'`.
- `action_proposals`: payload and payload_hash cannot be updated after insert (database trigger or privileges; application tests verify it).
- `approvals`: at most one `pending` approval per proposal (partial unique index).
- Foreign keys everywhere; ownership columns (`customer_id`) indexed for ownership checks.
- `messages (ticket_id, created_at)` and `audit_events (run_id, created_at)` indexed for timelines.
- Reserved-balance rule: the application locks the order row with `SELECT ... FOR UPDATE` while it computes the available balance and inserts the reservation, then commits (see section 7).

### 6.5 Reviewer queue derivation

| Tab         | Rule                                                                     |
| ----------- | ------------------------------------------------------------------------ |
| Pending     | `approvals.status = 'pending'`, or ticket `escalated` with no<br>`handled_manually` note |
| In progress | Approval `approved` and the refund operation is not `succeeded`<br>(including `unknown`, `pending_reconciliation`, `failed`) |
| Completed   | Refund operation `succeeded`, or an escalation marked `handled_manually` |
| Rejected    | `approvals.status = 'rejected'`                                          |

Order-status tickets, `not_eligible` and `waiting` tickets never appear. Flags: Expired (a previous approval expired), Reconciling (`unknown` or `pending_reconciliation`), Failed (`failed`), Escalated (with reason code).

### 6.6 Evidence files

Stored in the git-ignored evidence folder (`EVIDENCE_DIR`; a Docker volume in Phase 6) under a random `storage_key`. The database holds the metadata. Downloads go through the API, which checks ownership or reviewer role every time.

### 6.7 Seed data

`scripts/seed_data.py` creates separate customer and reviewer users, orders, returns and tickets covering the PRD scenarios. It is the only source of demo amounts and dates; the UI reads everything from the API.

## 7. Refund execution architecture

Implemented in `services/refund_service.py`. Called only by the workflow's `execute_refund` node (and recovery).

```
Step 1 (transaction A, short)
  - lock the order row (SELECT ... FOR UPDATE)
  - revalidate: approval matches proposal hash, not expired, reviewer role valid,
    reviewer is not the customer, eligibility still holds
  - compute available balance (paid - succeeded - reserved)
  - insert refund_operation (status reserved) with idempotency key
  - commit                                    ◄── before any network call

Step 2 (no transaction open)
  - payment_client.refund(idempotency_key, payload)   timeout enforced
  - status submitted

Step 3 (transaction B, short)
  - persist provider response:
      accepted/pending    → processing
      confirmed           → succeeded
      rejected            → failed (release reservation)
      timeout/unknown     → unknown → pending_reconciliation
  - commit

Step 4
  - if succeeded: update ticket, write audit events, compose customer message
  - if unknown: ticket becomes being_checked; start reconciliation
```

Reconciliation: query the payment mock by idempotency key or reference. Resolve to `processing`, `succeeded` or `failed`. Retry the provider call with the same key only when the provider contract allows it. Never create a new key for the same operation.

Ticket update failure after a successful refund retries only the ticket update.

Startup recovery (`run_service`, called from `main.py` startup): find runs not in a terminal state, and refund operations in `submitted`, `processing`, `unknown` or `pending_reconciliation`, then resume the run or reconcile before any new external call. Also expire approvals past `expires_at` and return those tickets to `awaiting_review` with a new pending approval.

Payment mock contract: same key and same payload returns the same operation; same key with a different payload is rejected. Fault injection for tests: an admin endpoint on the mock sets the next behavior (`normal`, `delay`, `fail`, `timeout_after_accept`).

## 8. API design and flows

All endpoints are defined in prd.md section 14. This section shows how a request travels.

### 8.1 Request lifecycle

```
HTTP request
  → CORS and logging middleware
  → auth dependency: read cookie, verify JWT, load user and role
  → role guard (customer or reviewer)
  → router: validate body with Pydantic schema
  → service function: ownership check, business logic, database work
  → response schema (includes ticket status and customer-facing text where relevant)
```

Error conventions: 401 not signed in; 403 wrong role; 404 for records the user does not own (no disclosure of existence); 409 for state conflicts (for example approval already decided, expired); 422 for validation; 400 for rejected uploads. Errors return a code and a short message, never stack traces.

### 8.2 Endpoint to service map

| Endpoint                                                          | Router    | Main service                                                          |
| ----------------------------------------------------------------- | --------- | --------------------------------------------------------------------- |
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`           | auth      | `auth_service`                                                        |
| `GET /orders`, `GET /orders/{id}`                                 | orders    | `ownership` plus order queries, `shipping_client`                     |
| `GET /tickets`, `GET /tickets/{id}`                               | tickets   | `ticket_service`                                                      |
| `POST /tickets`                                                   | tickets   | `ticket_service`, then `workflows.runner.start` from Phase 2 (Phase 1<br>only persists the ticket) |
| `GET /tickets/{id}/messages`, `POST /tickets/{id}/messages`       | messages  | `message_service`, runner resume (from Phase 2)                       |
| `POST /tickets/{id}/evidence`, `GET /tickets/{id}/evidence/{eid}` | evidence  | `evidence_service`                                                    |
| `GET /runs/{id}`, `GET /runs/{id}/events`                         | runs      | `run_service`, `audit_service`                                        |
| `GET /approvals`, `GET /approvals/{id}`                           | approvals | `queue_service`, `approval_service`                                   |
| `POST /approvals/{id}/decision`                                   | approvals | `approval_service` then runner resume                                 |
| `POST /tickets/{id}/notes`                                        | tickets   | `ticket_service` (reviewer only)                                      |
| `GET /health`                                                     | health    | `health_service`                                                      |

`GET /health` runs `SELECT 1` against the database with a short connect timeout and calls the mock service's own `/health` (built from the scheme, host and port of `PAYMENT_SERVICE_URL`). It returns only `status` (`healthy` or `unhealthy`), `database` and `mock_service` (`ok` or `fail`), with HTTP 503 when unhealthy. It never returns URLs, credentials or exception text; the server logs only the exception class name.

### 8.3 Flow: customer creates a refund ticket

```
Customer UI            Backend API              Workflow               Mock services / DB
    │ POST /tickets          │                       │                        │
    │ (category, order, msg) │                       │                        │
    ├───────────────────────►│ auth, ownership check │                        │
    │                        │ create ticket, message│                        │
    │                        ├──────────────────────►│ start run              │
    │                        │                       │ classify, gather facts │
    │                        │                       ├───────────────────────►│ read order, return, payment
    │                        │                       │ retrieve policy        │
    │                        │                       │ run rules (code)       │
    │                        │                       │ draft + validate       │
    │                        │                       │ save proposal, pending │
    │                        │                       │ approval, interrupt    │
    │◄───────────────────────┤ 201 ticket, run id,   │                        │
    │                        │ status awaiting_review│                        │
    │ poll GET /runs/{id}    │                       │                        │
    │ every 3 to 5 seconds   │                       │                        │
```

### 8.4 Flow: reviewer approves and refund executes

```
Reviewer UI           Backend API             Workflow / Services          Payment mock
    │ GET /approvals?tab=pending                                                │
    ├──────────────────────►│ role guard, queue_service                         │
    │ GET /approvals/{id}   │                                                   │
    ├──────────────────────►│ proposal, evidence, citations, expiry             │
    │ POST decision         │                                                   │
    │ (approve)             │                                                   │
    ├──────────────────────►│ validate reviewer, not customer, not expired      │
    │                       │ save decision ───► resume run (same thread id)    │
    │                       │                    apply_decision                 │
    │                       │                    execute_refund: transaction A  │
    │                       │                    (lock, revalidate, reserve)    │
    │                       │                    call provider with key ───────►│ accepted
    │                       │                    transaction B: processing      │
    │                       │                    verify → succeeded             │
    │                       │                    update ticket, audit, message  │
    │◄──────────────────────┤ 200 decision recorded                             │
Customer UI polls and sees: Processing → Resolved
```

### 8.5 Flow: provider times out

```
execute_refund → provider call times out
  → refund_operation unknown → pending_reconciliation
  → ticket status being_checked ("We couldn't confirm the refund outcome yet...")
  → reviewer tab In progress with flag Reconciling
  → reconcile: query payment mock by key
        found succeeded → succeeded → ticket resolved (one refund only)
        found failed    → failed → release reservation → ticket failed
        not found       → retry with the same key
App restart during any of this: startup recovery repeats the reconciliation step.
```

### 8.6 Flow: order status ticket

Same ticket creation call. Workflow runs classify, gather facts (order and `shipping_client`), `run_rules` returns an answer-only outcome, `answer_only` posts an order card message, ticket becomes `resolved`. No proposal, approval or refund tables are touched, and the ticket never appears in the reviewer queue.

### 8.7 Flow: damaged item with photo

1. Customer starts a damaged-item ticket; the agent posts an upload request card.
2. Customer uploads a photo to `POST /tickets/{id}/evidence`. `evidence_service` checks type and size (rule R15), stores the file, records metadata, posts a system message.
3. The run, waiting for customer information, resumes. Rules check the 48-hour window and evidence presence; then the flow continues like a refund, or escalates.

### 8.8 Polling

The frontend polls `GET /runs/{id}` and `GET /tickets/{id}` every 3 to 5 seconds while the ticket is non-terminal. Responses carry `ticket_status` and the template text from `status_messages.py`. Push or streaming is out of scope for V1.

## 9. Security design

- Authentication: login verifies an argon2 hash and sets a signed JWT in an httpOnly, SameSite cookie with short expiry. The frontend is served same-origin (through the Vite dev proxy locally) to keep cookie handling simple.
- Authorization: role guard in routers, plus ownership and role checks inside services. The LLM never receives or supplies user ids.
- Reviewer integrity: approval requires the reviewer role and a user id different from the ticket's customer.
- Secrets: environment variables only, loaded from a git-ignored `.env`. AI coding tools never read `.env`. No real keys or customer data. Keys that were ever shared in a chat are rotated.
- Data sent to third parties: customer text, order facts and policy passages are sent to the Groq and NVIDIA APIs, so only synthetic data may be used. Prompts never contain secrets, password hashes or other users' data.
- Evidence: type and size limits, random storage keys, access checked on every download, content treated as untrusted.
- Prompt injection: customer text, file names and policy text are passed as quoted data; critical decisions are code; tool arguments are validated; privileged values are injected server-side.
- Audit and logs: redaction function in `audit_service` removes sensitive fields; logs never contain prompts with secrets, stack traces for users, or card-like data. Health and error responses never include connection details.

## 10. Frontend architecture

### 10.1 Structure

Feature folders under `frontend/src/features`, shared components under `components/`, one typed API client under `api/`. Customer and reviewer areas are separate route groups with separate layouts. Visual tokens, components and motion follow design.md.

### 10.2 Routes

| Route                   | Role     | Screen (prd section 15)                                                 |
| ----------------------- | -------- | ----------------------------------------------------------------------- |
| `/login`                | public   | Login                                                                   |
| `/`                     | customer | Dashboard                                                               |
| `/orders`               | customer | My orders                                                               |
| `/complaints/new`       | customer | Start a new complaint (a plain form in Phase 1, category cards and chat<br>from Phase 2) |
| `/complaints`           | customer | My complaints and conversation history                                  |
| `/complaints/:id`       | customer | Ticket details (tabs: Overview, Chat, Evidence, Timeline)               |
| `/reviewer`             | reviewer | Queue with tabs (a placeholder page until Phase 3)                      |
| `/reviewer/:approvalId` | reviewer | Reviewer detail and decision                                            |

Route guards read `GET /auth/me`. A customer hitting a reviewer route, or the reverse, is redirected.

### 10.3 Data and state

- TanStack Query for all server state; `refetchInterval` for active tickets and the reviewer queue.
- No business logic in the UI: it never computes money, eligibility or status. It formats stored values for display only.
- Status chips map the API's `ticket_status` to label and color in one place (`components/StatusChip`). Customer text is rendered from the API's `status_text`; the frontend does not write refund-status sentences.
- API types are generated from the OpenAPI schema so renamed fields fail at build time.
- Upload component validates type and size client-side for friendliness; the server remains the authority.

## 11. Configuration and deployment (local)

### 11.1 Running locally (Phases 0 to 5)

| Process         | How it runs                                              | Port | Notes                                   |
| --------------- | -------------------------------------------------------- | ---- | --------------------------------------- |
| PostgreSQL      | Installed locally with pgvector                          | 5432 | Dev and test databases                  |
| `backend`       | uvicorn from the project `.venv`, with `--env-file .env` | 8000 | Migrations are run by hand with Alembic |
| `mock_services` | uvicorn from the same `.venv`                            | 8100 | Payments, shipping, ticketing           |
| `frontend`      | Vite dev server                                          | 5173 | Proxies `/api` to the backend           |

The exact PowerShell commands live in memory.md section 9.

### 11.2 Docker Compose (added in Phase 6)

| Service         | Image or build             | Port         | Notes                                                    |
| --------------- | -------------------------- | ------------ | -------------------------------------------------------- |
| `postgres`      | postgres with pgvector     | 5432         | Volume for data; healthcheck                             |
| `backend`       | `backend/Dockerfile`       | 8000         | Runs migrations then the API; mounts the evidence volume |
| `mock_services` | `mock_services/Dockerfile` | 8100         | Payments, shipping, ticketing                            |
| `frontend`      | `frontend/Dockerfile`      | 5173 or 3000 | Proxies `/api` to the backend                            |

### 11.3 Environment variables (`.env.example`)

`DATABASE_URL`, `TEST_DATABASE_URL`, `JWT_SECRET`, `JWT_EXPIRY_MINUTES`, `BACKEND_PORT`, `EVIDENCE_DIR`, `PAYMENT_SERVICE_URL`, `SHIPPING_SERVICE_URL`, `TICKETING_SERVICE_URL`, `PROVIDER_TIMEOUT_SECONDS`, `LLM_PROVIDER`, `GROQ_API_KEY`, `LLM_MODEL`, `EMBEDDING_PROVIDER`, `NVIDIA_API_KEY`, `EMBEDDING_MODEL`, `MAX_WORKFLOW_STEPS`, `MAX_MODEL_CALLS_PER_RUN`, `MAX_RETRIES`, `POLL_INTERVAL_HINT_SECONDS`.

Numeric business thresholds (7 days, 48 hours, approval expiry, upload limits) are not environment variables; they live in versioned rule parameters in `policy_documents.rule_params` (prd section 7.2).

### 11.4 Setup path

Local path (Phases 0 to 5): create `.venv`, install the pinned dependencies, copy `.env.example` to `.env` and fill it in, create the dev and test databases with the pgvector extension, run migrations, run `seed_data.py` and (from Phase 2) `ingest_policies.py`, start the mock services, the backend and the frontend. Phase 6 replaces this with one `docker compose up` flow. Another developer must be able to reproduce eval results from a fresh clone.

## 12. Observability

- Audit events for every significant step (actor, event type, redacted payload). The Timeline tab and `GET /runs/{id}/events` read from them.
- `workflow_runs.metrics` stores model calls, embedding calls, tool calls, retries, active time, reviewer wait time and estimated cost per run.
- Structured JSON logs with a request id and run id on every line.
- A run's model, embedding model and prompt versions are recorded for reproducibility.

## 13. Testing and evaluation architecture

- `tests/unit`: eligibility rules and boundaries, money helpers, state machines, status message templates, payload hashing, rank fusion with a stub embedder, import-direction rules.
- `tests/integration`: API plus real PostgreSQL; ownership, roles, queue tabs, evidence rules, retrieval with version filtering.
- `tests/failure_scenarios`: provider timeout, crash and restart, concurrent execution, duplicate requests, ticket update failure, expired approvals, embedding failure with keyword fallback, prompt injection.
- Tests use `TEST_DATABASE_URL` only and refuse to run if it equals `DATABASE_URL`.
- Fault injection through the payment mock admin endpoint; the clock is injectable (`domain/clock.py`).
- `evals/`: dataset of about 60 cases with a held-out split; `run_evals.py` seeds a scenario, runs the workflow, supplies a simulated reviewer decision, then asserts on database and mock-provider state and expected ticket status and wording. Results are reported separately for human-assisted and fully automated resolution.
- LLM judges may grade wording only; money and authorization use deterministic assertions.
- LLM and embedding calls in tests use recorded or stubbed responses; live-model runs are limited to evals.

## 14. Build order mapped to PRD phases

| Phase                          | Backend folders mainly touched                                          | Frontend slice                                                    |
| ------------------------------ | ----------------------------------------------------------------------- | ----------------------------------------------------------------- |
| 0 Decisions and setup          | docs only, repository skeleton                                          | none                                                              |
| 1 Backend without LLM          | `backend/app/domain`, `services`, `db`, `api`, `clients`, `migrations`,<br>`scripts`, `mock_services`, `tests/unit`, `tests/integration` | After the backend exit check: scaffold, login, dashboard, orders,<br>complaints, ticket details with evidence upload |
| 2 Hybrid RAG and first agent   | `policies`, `tools`, `agents`, `workflows`,<br>`clients/embedding_client.py`, message and evidence services, Phase 2<br>migration | Chat screens, polling, timeline, customer status screens          |
| 3 Approval and safe refunds    | `approval_service`, `refund_service`, `queue_service`, recovery in<br>`run_service`, `tests/failure_scenarios` | Reviewer screens, remaining status screens, final resolution      |
| 4 Evaluation                   | `backend/evals`                                                         | Polish: motion, accessibility, mockup corrections                 |
| 5 Specialist agents (optional) | `agents/investigation_agent.py`, `policy_agent.py`,<br>`resolution_agent.py` | none                                                              |
| 6 Docker and presentation      | Dockerfiles, `docker-compose.yml`, README                               | Screenshots and demo recordings                                   |

## 15. Decisions and open items

Confirmed by the owner (2026-10-22):
1. Vite and TypeScript, React Router, TanStack Query, plain CSS with tokens for the frontend.
2. A project-local `.venv` with pip and a pinned lock file (replacing uv); ruff, mypy (strict) and import-linter for checks.
3. Synchronous SQLAlchemy with psycopg.
4. JWT (PyJWT) in an httpOnly cookie with argon2 password hashing.
5. Import-linter to enforce the layer rules.
6. Agents run in-process inside the backend (no separate agent service) for V1.
7. Groq for the LLM, NVIDIA for embeddings, hybrid retrieval, Docker in the last phase, frontend built alongside the backend.

Open (resolved in Phase 2): the exact Groq model, and the exact NVIDIA embedding model with its vector size. The `llm_client.py` and `embedding_client.py` wrappers isolate both choices.

Process notes for the rules file (rules.md is changed only by the owner): S3 and D2 should be updated to name the embedding API and the dependencies approved so far (PyJWT, argon2-cffi, python-dotenv, uvicorn, psycopg).

## 16. Instructions for the AI coding tool

- Follow the folder layout and layer rules exactly. If a change needs a new folder or breaks a dependency rule, ask first.
- Put code in the layer it belongs to: rules in `services/eligibility.py`, status text in `domain/status_messages.py`, LLM calls only in `agents/`, the embedding API only in `clients/embedding_client.py`.
- Never give an agent the refund execution path, a database session, or a user id parameter.
- Use migrations for every schema change; never edit tables by hand.
- Install packages only into the project `.venv`, and never read, print or edit `.env`.
- Add or update tests with every service change; money, approval and idempotency code needs tests before it is considered done.
- Build one phase at a time in the order in section 14, and keep tracker.md updated.
