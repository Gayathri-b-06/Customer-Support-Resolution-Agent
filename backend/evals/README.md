# Phase 4 evaluation dataset (P4-1)

This version contains 60 synthetic cases: 10 in each of six groups. The split manifest identifies two held-out cases per group. It is committed before any case is run. Held-out cases must not be used to tune prompts or workflow behavior, and must not be near-duplicates of tuning cases.

## Modes and reporting

Each case stores `expected_mode`. The future runner computes `observed_mode` from whether a reviewer decision or action was actually consumed. A mismatch fails the case. An escalation with no reviewer action is fully automated; report escalations separately using the `is_escalation` flag. An escalation counts as human-assisted only when a reviewer action was consumed. `MI-10` is a validation-only case: its expected mode and stub profile are `workflow not invoked`; report it under validation checks and exclude it from workflow-based metrics.

Stub-mode results are **pipeline correctness**, not model accuracy. The rules engine, services, database, payment mock, refund execution, reconciliation and recovery run for real; only LLM and embedding calls are stubbed. A case that fails at request validation does not invoke the workflow or those stubs.

Any simulated reviewer wait must be labelled **simulated** and excluded from active run time. It is not evidence about actual reviewer response time.

## Running and use

P4-1 supplies data and validation only. It does not call an LLM, run a workflow, access a database or provide an evaluation harness. P4-2 will implement the runner after this dataset and split are reviewed.
