# System failures and fixes

## 2026-11-27 — Full backend suite included full evaluation runner

- **Symptom:** The full backend suite ended with 1220 passed and 2 failed; it also invoked the full eval runner even though this task said not to rerun the 60 evals.
- **Cause:** `test_all_cases_run_in_split_order_and_report_failures_without_stopping` runs all 60 cases inside pytest; I did not identify this before starting the full suite.
- **Fix:** No further eval run was started. P3-14 focused refund tests passed; no eval fixtures, expectations, or application code outside this task were changed.
- **Avoid next time:** Inspect full-suite integration tests for embedded eval execution before following a request to run the suite but not the evals.
- **Verification:** Focused refund tests: 7 passed; full backend suite: 1220 passed, 2 failed, 3 warnings. Failures: the policy corpus reset expectation and the full-eval test's five known case failures.

Purpose: record observed system failures, their confirmed causes, and safe fixes.
Never add passwords, connection strings, tokens, personal data, or other secrets.

## Entry format

- **Date:** when the issue was observed.
- **Symptom:** the safe, user-visible failure.
- **Cause:** the confirmed technical cause.
- **Fix:** the minimal corrective action.
- **Verification:** the command or result that confirms the fix.

## 2026-10-22 — Database health check failed

- **Symptom:** The backend health endpoint reported the database component as failed.
- **Cause:** A reserved `@` character in the PostgreSQL password was not percent-encoded in the database URL, so the URL parser treated part of the password as the hostname.
- **Fix:** Percent-encode the reserved character in the password component only (`@` becomes `%40`); preserve the database user, host, port, database name, and password value.
- **Verification:** A SQLAlchemy connection using the environment configuration executed `SELECT 1` successfully, and the backend health endpoint reported the database component as `ok`.

## 2026-10-22 — Mock-service health check failed

- **Symptom:** The backend health endpoint reported the mock-service component as failed while the database component was healthy.
- **Cause:** The mock service was unavailable to the backend on its configured local health endpoint.
- **Fix:** Start the mock service on its configured local port before starting or checking the backend.
- **Verification:** Request the mock-service `/health` endpoint, then request the backend `/health` endpoint and confirm both components report `ok`.

## 2026-10-27 — Ticket timestamp test compared timezone spellings

- **Symptom:** The ticket creation integration test failed when it compared the returned timestamp text to a UTC `Z` string.
- **Cause:** PostgreSQL returned the same fixed instant with its session timezone offset (`+05:30`), so the text differed even though the instant was correct.
- **Fix:** Compare parsed, timezone-aware datetime values rather than requiring one JSON timezone spelling.
- **Verification:** `tests/integration/test_orders_tickets.py` passed (9 tests) after comparing aware datetime values.

## 2026-10-27 — New endpoint code failed initial lint and typing checks

- **Symptom:** Ruff reported import ordering, long lines, and an unused import; mypy reported an evidence-kind response type mismatch.
- **Cause:** The first implementation pass had formatting issues and a database string needed narrowing to the response schema's allowed values.
- **Fix:** Format the imports and long expressions, remove the unused import, and validate/cast evidence kinds at the schema boundary.
- **Verification:** Ruff and strict mypy passed after the formatting/type fixes.

## 2026-10-27 — Retry test kept its collision override active

- **Symptom:** The test for a non-display-ID integrity error received the retry-exhaustion response.
- **Cause:** The preceding half of that test still monkeypatched the numeric maximum to force a ticket-ID collision.
- **Fix:** Restore the real numeric maximum query before injecting the unrelated integrity error.
- **Verification:** `tests/integration/test_orders_tickets.py` passed (12 tests) after restoring the real maximum query.

## 2026-10-27 — Ticket status-filter test expected every seed row

- **Symptom:** The backend-wide suite failed because the `received` filter returned 12 tickets, not 15.
- **Cause:** Three of the customer's seeded order-status tickets are `resolved`, so the filtered total should exclude them.
- **Fix:** Assert the seeded `received` subset count and verify every returned row has that status.
- **Verification:** The focused integration file passed (14 tests), and the full suite passed from both backend and project root (549 tests each).

## 2026-10-27 — Git could not create a task branch

- **Symptom:** `git switch -c` failed because Git could not create a ref lock under `.git`.
- **Cause:** The current workspace permission profile allows reading `.git` but denies writing there.
- **Fix:** Request an approved Git write operation for the task branch, staging, and commit.
- **Verification:** The approved Git operation created `codex/p1-10-orders-tickets`; task files were staged on that branch.

## 2026-10-27 — Internal-message endpoint test inspected deferred routes incorrectly

- **Symptom:** The message integration test first reported a route missing despite successful POST requests; a follow-up run then found a stale reference to the removed route set.
- **Cause:** This FastAPI version keeps included routers deferred, so direct iteration over `app.routes` did not expose their paths as expected, and the first edit left one assertion using the deleted local variable.
- **Fix:** Check the generated OpenAPI paths for the customer GET/POST routes and confirm no internal route is exposed; remove the stale assertion.
- **Verification:** The affected internal-message integration test passed (1 test).

## 2026-10-27 — P1-11 static checks found typing and formatting issues

- **Symptom:** Ruff found an unused import and a long test decorator line; strict mypy rejected SQLAlchemy's generic result row count, typed access to the FastAPI app override map, and an implicit package re-export.
- **Cause:** The initial code used result metadata without a declared type, accessed a dependency override through Starlette's broad ASGI type, and reached a repository module through a service namespace.
- **Fix:** Use `UPDATE ... RETURNING` to identify the updated ticket, cast the test client's app to `FastAPI`, import the repository module directly, and clean the test imports/formatting.
- **Verification:** Ruff and strict mypy passed after the fixes; targeted transaction tests passed (2), and both full suites passed (572 tests each).

## 2026-10-27 — Pytest default temporary directory is owned by another account

- **Symptom:** Even a parser-only test failed during fixture setup with WinError 5 while pytest scanned `pytest-of-Geetha` under the Windows temporary directory.
- **Cause:** The pytest temporary root belongs to a different Windows account and the current process cannot list it.
- **Fix:** Run pytest with a new, task-specific `--basetemp` directory under the workspace, after verifying that the target does not already exist; ignore that generated directory in Git.
- **Verification:** The parser tests passed (13) using the task-specific workspace temp directory.

## 2026-10-27 — Guarded test fixture would read `.env` when test environment variables are absent

- **Symptom:** The pytest process did not expose `TEST_DATABASE_URL` or `DATABASE_URL`; the guarded fixture used `Settings()`, which would load `.env`.
- **Cause:** The fixture sourced its guarded test connection through application settings instead of requiring process environment values.
- **Fix:** Read only `TEST_DATABASE_URL` and optional `DATABASE_URL` from the process environment. Preserve the local-host and test-database-name checks, and refuse to start when the test URL is missing.
- **Verification:** The environment-only guard test passed. PostgreSQL integration verification is waiting for `TEST_DATABASE_URL` to be available to the test process.

## 2026-10-27 — Initial parser tests assumed a temporary folder always existed

- **Symptom:** Two parser tests failed while checking cleanup after oversized uploads.
- **Cause:** The parser correctly delays directory and temp-file creation until it has accepted the first file bytes; a too-large first chunk can be rejected before any file is written.
- **Fix:** Accept an absent evidence directory as clean, and stream smaller test chunks to measure the maximum amount written before rejection.
- **Verification:** All 13 bounded-parser unit tests passed.

## 2026-10-27 — P1-12 database tests are isolated from the current shell

- **Symptom:** PostgreSQL integration fixtures refused to start because this Codex shell has no `TEST_DATABASE_URL`; running them produced setup errors before any database connection.
- **Cause:** The owner's process-scoped PowerShell variable is not inherited by the separate Codex process.
- **Fix:** Keep the guard environment-only and have the owner run the backend and root pytest commands from the PowerShell process where the dedicated test URL is already set. Never copy the URL into chat or a file.
- **Verification:** The environment-only guard test passed (1); parser tests and all unit tests passed. Full PostgreSQL verification remains pending the owner's run.

## 2026-10-27 — P1-12 first static pass found test cleanup issues

- **Symptom:** Ruff and strict mypy flagged import order, one long assertion, and a redundant cast in the new integration tests; the first import-linter invocation used a nonexistent Python module name.
- **Cause:** The test draft had not completed its final cleanup, and import-linter is installed as the `lint-imports` command.
- **Fix:** Correct the imports and assertion formatting, remove the cast, and invoke the supported `lint-imports` executable.
- **Verification:** Ruff, strict mypy, and import-linter passed; 448 unit tests and 17 bounded-parser tests passed.

## 2026-10-28 — Reused pytest temporary root denied cleanup

- **Symptom:** The guarded full suite ran 573 tests successfully but 47 tests using temporary paths errored with `WinError 5` while pytest tried to remove `backend/.pytest-tmp-p1-12`.
- **Cause:** The same explicitly named pytest base directory was reused, and Windows denied removal of that existing root. The error is in pytest temporary-directory cleanup, not a PostgreSQL assertion.
- **Fix:** Leave that existing directory untouched. For each test command, give pytest a fresh GUID-based base path under `backend/` so the runner creates a new directory rather than clearing the old one; ignore those generated paths in Git.
- **Verification:** Pending rerunning the full suites with fresh GUID-based base directories.

## 2026-10-28 — P1-12 full suite exposed six evidence-test defects

- **Symptom:** With a fresh pytest base directory, the full suite ran without permission errors but six evidence tests failed (614 passed).
- **Cause:** The small-limit test changed only one policy version; multipart encodes NUL in the filename as `%00`; two log assertions did not set the evidence logger level; the foreign-ticket body-read assertion ran after switching back to the owner; and the rollback test monkeypatched the service function at a module that was no longer its call site.
- **Fix:** Update every version for the selected policy document in the test, percent-decode the multipart filename before sanitizing it, set the named logger level in log-capture tests, assert body non-reading while signed in as the foreign customer, and patch the function where the evidence service calls it.
- **Verification:** Pending focused and full-suite reruns in the guarded PostgreSQL PowerShell process.

## 2026-10-28 — Pytest caplog did not capture two service warning assertions

- **Symptom:** After the other P1-12 failures were fixed, two tests still had empty `caplog.text` for expected evidence-service warnings (619 passed).
- **Cause:** The test client and logger capture setup did not reliably expose those warnings through pytest's root capture handler in this environment.
- **Fix:** Spy on the evidence service logger's `warning` method and assert the exact safe message and reason-code arguments, including that filenames, ticket identifiers, and storage paths are absent.
- **Verification:** Pending focused and full-suite reruns in the guarded PostgreSQL PowerShell process.

## 2026-10-28 — PowerShell test command used the wrong virtual-environment path

- **Symptom:** After entering `backend`, PowerShell could not find `\.venv\Scripts\python.exe` at the backend level.
- **Cause:** The virtual environment is in the repository root, one directory above `backend`.
- **Fix:** From `backend`, call `..\.venv\Scripts\python.exe`; from the repository root, call `.\.venv\Scripts\python.exe`.
- **Verification:** Pytest collected all 621 tests from the backend folder; database execution remains for the owner's PowerShell session.

## 2026-11-05 — Git stage path did not match the current directory

- **Task:** P1-14 follow-up.
- **Symptom and cause:** A stage command used the repository-root path while PowerShell was in `backend`, so Git staged nothing.
- **Fix:** Retry with the backend-relative path; only `app/api/errors.py` was staged.
- **Prevention:** Match Git paths to the shell's working directory and inspect the staged list before committing.

## 2026-11-05 — P1-15 Git index write was denied

- **Symptom and cause:** The first tracker-only commit attempt could not create `.git/index.lock` because the workspace permission boundary denied Git metadata writes.
- **Fix:** Retry the already-authorized commit with reviewed Git write access; only `docs/tracker.md` was staged and committed.
- **Prevention:** Use the approved Git write path when a workspace permits file edits but restricts `.git` metadata.

## 2026-11-05 — P1-15 integration run overlapped a schema reset

- **Symptom and cause:** An initial status-service run showed migration/schema errors and timestamp assertions; a second pytest process had started before the first finished, and the fixed test clock was earlier than database-generated timestamps.
- **Fix:** Reran only one suite at a time and moved the test clock later than the generated timestamps; the focused status suite passed.
- **Prevention:** Keep the pytest session id and wait for completion before another database suite; use fixed test times after database-created defaults.

## 2026-11-05 — P1-15 process inspection was blocked

- **Symptom and cause:** The Windows process query returned `Access denied` under the workspace permission boundary.
- **Fix:** Used the local PowerShell process list instead; no Python test process remained active.
- **Prevention:** Prefer process inspection available within the workspace permissions.

## 2026-11-05 — P1-15 wording test used a non-enum run status

- **Symptom and cause:** A PRD 11.5 row used `waiting` as a run status, but the domain enum does not include it; a test assertion failed.
- **Fix:** Used `completed` for the run status in the test data, consistent with the existing approved documentation proposal; no PRD or runtime rule changed.
- **Prevention:** Validate status-table test values against domain enums while preserving approved documentation proposals.

## 2026-11-05 — P1-15 staged diff check found an extra EOF blank line

- **Symptom and cause:** The staged diff check found an extra blank line at the end of the new integration test; the commit command continued because PowerShell ran the next statement.
- **Fix:** Removed the extra line and reran the staged diff check before a whitespace-only follow-up commit.
- **Prevention:** Stop a commit sequence when any validation command fails, and check untracked files after staging.

## 2026-11-05 — P1-15 root Ruff command used a backend-relative Python path

- **Symptom and cause:** PowerShell could not find `..\.venv\Scripts\python.exe` from the repository root.
- **Fix:** Reran Ruff with the root-relative `\.venv\Scripts\python.exe` path.
- **Prevention:** Select the virtualenv path based on the current working directory.

## 2026-11-06 — P1-16 OpenAPI response helper typing failed strict checks

- **Symptom and cause:** Ruff flagged a long health description, and mypy rejected the shared response mapping type expected by FastAPI.
- **Fix:** Wrapped the description and annotated the helper with FastAPI-compatible response mapping types.
- **Prevention:** Check helper annotations against the framework decorator signatures when adding shared OpenAPI metadata.

## 2026-11-06 — P1-16 snapshot contract tests exposed checker and metadata gaps

- **Symptom and cause:** The first focused snapshot run found a recursive portability-helper argument mismatch and `/auth/me` still had FastAPI's default 422 schema because its route omitted explicit 422 metadata.
- **Fix:** Corrected the helper signature and documented `/auth/me` 422 with the shared structured error response model; this changes OpenAPI metadata only.
- **Prevention:** Run the focused snapshot checks against every operation and verify framework-generated default responses are explicitly overridden where required.

## 2026-11-06 — P1-16 new helper failed Ruff and strict mypy

- **Symptom and cause:** Ruff found import/line formatting issues, while mypy found untyped JSON parsing and a `Mapping` to `dict` mismatch in the new snapshot helper.
- **Fix:** Sorted imports, wrapped long expressions, and added explicit typed conversions; the 20 focused tests, Ruff and strict mypy now pass.
- **Prevention:** Run lint and strict typing as soon as a shared test helper is introduced.

## 2026-11-06 — P1-16 full suite found a stale OpenAPI path assertion

- **Symptom and cause:** The full backend suite had one failure because an existing unit test still expected `/tickets/{display_id}` after the approved OpenAPI placeholder rename to `/tickets/{ticket_id}`.
- **Fix:** Not applied; the test was left unchanged pending owner direction because the approved path-name instruction also said all tests should remain unchanged.
- **Prevention:** Locate OpenAPI assertions before renaming documented placeholders and clarify whether those schema-only expectations may be updated.

## 2026-11-06 — P1-16 approved schema assertion update

- **Symptom and cause:** Both backend full-suite commands reproduced the stale placeholder assertion; the owner approved updating its expected schema key.
- **Fix:** Changed only that OpenAPI test expectation from `{display_id}` to `{ticket_id}`; runtime routes and URL values remain unchanged.
- **Prevention:** Keep schema-only tests aligned with the owner's approved OpenAPI parameter names.

## 2026-11-07 — P1-17 walkthrough verification failures

- **Symptom:** The first walkthrough run hit a Windows temporary-folder permission error and the photo upload returned 422.
- **Cause:** The mock log file was still open during folder cleanup, and FastAPI received the fixed-clock class instead of a clock instance.
- **Fix:** Stop the mock before leaving the temporary directory and override the clock dependency with `lambda: FixedClock()`; the guarded walkthrough then passed 8/8 in about 11 seconds.
- **Prevention:** Close subprocess resources before temp cleanup and return dependency instances from test overrides.

## 2026-11-07 — P1-17 walkthrough assumed one list response field

- **Symptom:** The walkthrough stopped while checking customer order ownership.
- **Cause:** The order response uses `display_id`; only ticket list items use `order_id`.
- **Fix:** Check the correct response field for each list, then rerun the walkthrough successfully.
- **Prevention:** Verify response schemas before writing end-to-end assertions.

## 2026-11-07 — P1-17 import-linter command used a module name

- **Symptom:** `python -m lint_imports` stopped because that module is not installed.
- **Cause:** This repository exposes import-linter as the `lint-imports` command.
- **Fix:** Use the project virtual-environment executable `..\.venv\Scripts\lint-imports.exe` from `backend`; it passes all four contracts.
- **Prevention:** Follow the recorded executable command instead of guessing a Python module name.

## 2026-11-07 — P1-17 failure-log path was relative to the wrong folder

- **Symptom:** Appending to `docs/system-failures.md` failed while the shell was inside `backend`.
- **Cause:** The log path was given as a project-root-relative path from the backend directory.
- **Fix:** Append from the project root; the failure entries are now recorded.
- **Prevention:** Use the repository-root working directory for documentation paths.

## 2026-11-07 — P1-17 root test command used a backend-relative interpreter path

- **Symptom:** PowerShell could not find `..\\.venv\\Scripts\\python.exe` from the project root.
- **Cause:** The backend-relative path was reused after changing the working directory.
- **Fix:** Use `.`\\.venv`\\Scripts`\\python.exe` from the project root.
- **Prevention:** Match the virtual-environment path to the current directory.

## 2026-11-07 — P1-17 repeated root interpreter path mistake

- **Symptom:** The final project-root test rerun again could not find the interpreter.
- **Cause:** I typed the parent-relative `..\\.venv` path instead of the root-relative `.` path.
- **Fix:** Reran with `.` plus `.venv\\Scripts\\python.exe`; the command completed successfully.
- **Prevention:** Verify the full command against the current working directory before starting a long suite.

## 2026-11-07 — P1-17 test session handle expired

- **Symptom:** Polling an earlier root pytest session returned an unknown process id without its final report.
- **Cause:** The command session ended before its output was retrieved.
- **Fix:** Checked that no Python test process remained and reran the root suite; it completed with 757 passing tests.
- **Prevention:** If a session handle expires, verify no test remains active and rerun the command to capture a final result.

### 2026-11-07 — P1-17

- What went wrong: Git could not create `.git/index.lock` while staging the reviewed files.
- Cause: the sandbox denied Git write access to repository metadata.
- Fix: retry the explicitly requested staging and commit with repository write permission.
- Avoid next time: check Git metadata permissions before staging in the restricted shell.

### 2026-11-08 — P1-17 validation

- What went wrong: the sandboxed full-suite run hit `WinError 5` while pytest cleaned its temp directory, and could not create a fresh run folder.
- Cause: the restricted process lacked access to the Windows temp path.
- Fix: reran the full suite with approved access to the requested temp location; all 757 tests passed.
- Avoid next time: run this suite with the approved temp-directory access from the start.

### 2026-11-08 — P1-17 validation

- What went wrong: the process-command-line inspection was denied by Windows CIM permissions.
- Cause: this shell cannot query process command lines.
- Fix: checked process names and confirmed no Python or Uvicorn processes remained.
- Avoid next time: use the permitted process inventory and report its scope.

### 2026-11-08 — P1-F1

- What went wrong: `npm install` stopped with `Class extends value undefined` before installing packages.
- Cause: Node was v26, but npm loaded a stale Node 25 dependency tree; `minipass-flush` required minipass 7.x and resolved minipass 3.3.6.
- Fix: no repository change can repair this; pause install until npm is paired with the active Node 26 installation.
- Avoid next time: verify the resolved Node and npm executable paths match before package installation.

### 2026-11-08 — P1-F1

- What went wrong: npm install produced a partial dependency tree; lint, typecheck, test and build then failed, and `npm audit` could not reach the advisory endpoint.
- Cause: package fetches stalled or returned EACCES, the shared npm cache returned EPERM, and the incomplete tree lacked/corrupted required package files.
- Fix: no safe project code change fixes a partial install; use a clean `npm ci` after registry/cache access is available.
- Avoid next time: confirm registry access and a writable npm cache before installing; verify `npm ci` completes before running checks.

### 2026-11-09 — P1-F2

- What went wrong: the approved `openapi-typescript` install could not fetch its package metadata.
- Cause: npm returned `EACCES` for the request to the public npm registry from the Codex process; the generator was not present in the local cache.
- Fix: no dependency version or lockfile was changed; retry the approved install after registry access is available to this process.
- Avoid next time: verify `npm view openapi-typescript version --registry=https://registry.npmjs.org` and the generator engine requirement before pinning or installing.

### 2026-11-09 — P1-F2

- What went wrong: installing `openapi-typescript@7.13.0` failed dependency resolution.
- Cause: that release declares a TypeScript `^5.x` peer, while the approved frontend currently pins TypeScript 6.0.3.
- Fix: no peer override or TypeScript version change was applied; implementation is paused at dependency installation pending an approved compatibility choice.
- Avoid next time: inspect peer and engine ranges against the existing pinned toolchain before installing a package.

### 2026-11-09 — P1-F2 recovery

- What went wrong: the Codex shell could not fetch the approved generator from npm (`EACCES`); its direct HTTPS request also could not open a registry socket.
- Cause: outbound socket access was restricted for that process; the project cache was writable.
- Fix: the owner installed the exact approved version from PowerShell; no override or version change was used.
- Avoid next time: run approved registry installs from the PowerShell process with confirmed registry access.

### 2026-11-09 — P1-F2 verification

- What went wrong: strict typecheck found a nullable generated ticket-status query parameter, and the first logout-race test used a request fixture that ignored abort signals.
- Cause: the query helper did not skip `null`; the fixture did not model the real fetch client’s cancellation behavior.
- Fix: the query helper now omits null values, and the race test uses an abortable mocked fetch; all requested checks pass.
- Avoid next time: derive query input types from generated schemas and make slow-request fixtures honor abort signals.

### 2026-11-09 — P1-F2 live-check helper

- What went wrong: the first helper typecheck found that the query result may have no data even on the non-error branch.
- Cause: React Query represents absent data in its result type.
- Fix: added an explicit missing-data response; typecheck, lint, tests, and build then passed.
- Avoid next time: handle undefined query data before reading response fields.

### 2026-11-10 — P1-F3 validation

- What went wrong: `npm ci` stopped with `EPERM` while unlinking the Rolldown native binary; its cleanup left local dependencies incomplete.
- Cause: a Node process or antivirus scanning held the native binary open, preventing Windows from replacing it.
- Fix: the owner stopped Node processes, removed `node_modules`, added the project folder to the antivirus exclusion, then reran `npm ci` successfully.
- Avoid next time: stop project Node processes before reinstalling; if Windows still locks the native file, use the approved project antivirus exclusion before retrying.

### 2026-11-10 — P1-F4 validation

- What went wrong: lint flagged mixed component/helper exports; initial component queries failed; the first production-bundle scan crashed on a URL passed to a path function.
- Cause: Fast Refresh requires component-only exports, accessible names differed from visual spacing, and Node path joins require filesystem strings.
- Fix: split helpers/hooks into companion modules, adjusted accessible names and tests, and converted the bundle URL with `fileURLToPath`; all checks passed.
- Avoid next time: keep component exports separate from utilities and convert file URLs before using Node path APIs.

### 2026-11-10 — P1-10b verification

- What went wrong: the first focused test command used a backend-local Python path that does not exist, and import-linter was invoked as a Python module.
- Cause: the project uses one root `.venv` and exposes import-linter through its `lint-imports.exe` entry point.
- Fix: ran pytest with `..\.venv\Scripts\python.exe` from `backend` and ran `..\.venv\Scripts\lint-imports.exe`; both checks passed.
- Avoid next time: use the documented root virtual environment path and its installed CLI entry points.

### 2026-11-10 — P1-12b backend checks

- What went wrong: strict mypy rejected passing the ORM's string evidence kind to the typed response schema.
- Cause: the database stores the enum value as text while the response model uses the domain enum.
- Fix: convert the stored value to `EvidenceKind` at the response boundary; strict mypy then passed.
- Avoid next time: convert persisted enum strings explicitly when constructing typed API responses.

### 2026-11-10 — P1-F5 evidence follow-up checks

- What went wrong: the first typecheck found an unused test import, and parallel frontend checks timed out the existing ESLint source-guard test.
- Cause: the import was unnecessary, and concurrent checks made that guard exceed its 15-second test timeout.
- Fix: removed the import and reran checks sequentially; typecheck passed and all 101 tests passed.
- Avoid next time: keep test imports used and run the frontend suite sequentially if parallel checks trigger a timeout.

### 2026-11-10 — P1-F5 validation

- What went wrong: initial component lint/tests exposed mixed helper exports, async state assumptions and repeated-submit timing.
- Cause: utilities were colocated with React components and tests did not model delayed requests or mutation timing.
- Fix: split utilities into a helper module, use accessible queries and explicit delayed/mutation fixtures; final lint, typecheck, 99 tests and build passed.
- Avoid next time: keep utilities separate from component modules and test loading/submission states with controlled async fixtures.

### 2026-11-11 — P2-0 script checks

- What went wrong: the first Ruff and mypy runs found formatting and type issues in the new standalone script.
- Cause: initial code formatting and dynamic settings/tool-name types needed explicit handling.
- Fix: wrapped long expressions, guarded the parsed tool name and documented the dynamic `Settings()` construction; Ruff and strict mypy then passed.
- Avoid next time: run targeted lint and type checks immediately after drafting a script.

### 2026-11-11 — P2-0 documentation inspection

- What went wrong: a command looked for `docs/system-failures.md` relative to `backend` and another expected a `.github` directory.
- Cause: the log is at the repository root and this project has no `.github` directory.
- Fix: reran log inspection from the project root; confirmed the script is outside the configured pytest `tests` path.
- Avoid next time: use repository-root paths for docs and check whether optional directories exist before scanning them.

### 2026-11-11 — P2-0 candidate update checks

- What went wrong: the first candidate-loop Ruff and mypy runs found a long report line and a variable with conflicting inferred types.
- Cause: the multi-model refactor reused a classification variable for tool-call results.
- Fix: split the per-stage variables and wrapped the formatter line; final checks are being rerun.
- Avoid next time: give each provider stage a distinct result variable when adding candidate loops.

### 2026-11-11 — P2-0 model candidate selection

- What went wrong: an initial generated report said no models were configured and did not run provider checks.
- Cause: the first harness version relied on model-name settings instead of the approved candidate list.
- Fix: the revised harness tests the owner's explicit model IDs and continues after per-model access failures.
- Avoid next time: use owner-approved fixed candidate IDs for a provider comparison spike.

### 2026-11-11 — P2-0 candidate validation resolution

- What went wrong: initial multi-model static checks found a report formatting issue and variable type reuse.
- Cause: provider stages shared a variable and one report line exceeded the configured limit.
- Fix: separated stage values and wrapped the line; Ruff, strict mypy, compilation, import-linter, and diff-check passed.
- Avoid next time: run targeted static checks after changing provider result structures.

### 2026-11-11 — P2-0 sanitized provider diagnosis

- What went wrong: the owner-run summary labeled four failed candidates but omitted their HTTP statuses and provider error identifiers, so the root causes could not be established.
- Cause: the harness reduced failed responses to coarse status labels and discarded safe error metadata.
- Fix: updated the harness to retain only HTTP status, allowlisted provider type/code, and a generic redacted message; no provider retries were made.
- Avoid next time: preserve a sanitized diagnostic at the point each provider request fails.

### 2026-11-11 — P2-0 layered probe static checks

- What went wrong: Ruff and strict mypy found long expressions and reused one local name for classification and tool results.
- Cause: the new staged probe loop combined two result shapes.
- Fix: split the typed variables, wrapped expressions, and reran Ruff, mypy, compilation, import-linter and diff-check successfully.
- Avoid next time: keep stage results separately typed and run static checks after refactoring probe loops.

### 2026-11-11 — P2-0 paced probe static checks

- What went wrong: the first check found unsorted imports, then strict mypy rejected mixed numeric types in the rate-limit summary.
- Cause: new CLI imports and optional integer/float header values needed sorting and narrowing.
- Fix: sorted imports, narrowed values to numeric types, and reran lint/type checks successfully.
- Avoid next time: run static checks after adding CLI and response-header parsing code.

### 2026-11-11 — P2-0 report secret scan path

- What went wrong: the final report scan could not open its target file.
- Cause: I used a repository-root relative path while the shell was in `backend`.
- Fix: reran it using the parent-relative report path.
- Avoid next time: use paths relative to the active shell directory for report scans.

### 2026-11-12 — P2-0 minimal probe lint

- What went wrong: Ruff found an unused local and one overlong diagnostic request line.
- Cause: the probe refactor retained an obsolete sample index and packed a request inline.
- Fix: removed the unused value, named the synthetic messages, and reran Ruff successfully.
- Avoid next time: run targeted lint immediately after changing the probe stages.

### 2026-11-13 — P2-12 focused migration test

- What went wrong: the first migration test run could not import the custom PostgreSQL vector type.
- Cause: `UserDefinedType` was imported from SQLAlchemy's package root instead of `sqlalchemy.types`.
- Fix: corrected the import; the focused migration tests are being rerun.
- Avoid next time: check SQLAlchemy extension types against the installed package API before running database tests.

### 2026-11-13 — P2-12 vector round-trip assertion

- What went wrong: the vector round-trip test expected exact decimal equality and failed on one of 2,048 values.
- Cause: pgvector stores single-precision values, so some decimal values return with small rounding differences.
- Fix: compare every returned component with a tight `1e-7` absolute tolerance.
- Avoid next time: account for the database type's documented numeric precision in round-trip assertions.

### 2026-11-13 — P2-12 static-check command path

- What went wrong: Ruff and mypy did not start because PowerShell could not find the virtual-environment Python executable.
- Cause: I used a project-root-relative executable path while the shell was in `backend`.
- Fix: rerun with the parent-relative `.venv` path.
- Avoid next time: check the active directory before forming virtual-environment command paths.

### 2026-11-13 — P2-12 static checks

- What went wrong: Ruff found one overlong SQL line and strict mypy found an untyped SQL result returned as UUID.
- Cause: the test query was not wrapped and `scalar_one()` was inferred as `Any`.
- Fix: wrapped the statement and cast the returned identifier to UUID.
- Avoid next time: run Ruff and strict mypy after adding integration test helpers.

### 2026-11-13 — P2-12 Git staging

- What went wrong: Git could not create `.git/index.lock` while staging the approved files.
- Cause: the workspace process lacks write access to the repository's Git metadata directory.
- Fix: retry the authorized staging operation through the approved Git write path.
- Avoid next time: verify repository metadata write access before the commit step.

### 2026-11-13 — P2-1 policy text search

- What went wrong: the first integration-test keyword phrase did not match the policy passages, and an `rg` glob was not accepted by PowerShell.
- Cause: the synthetic test query was assumed instead of checked against source text, and the search used a Unix-style wildcard path.
- Fix: inspect policy files through the directory path and use matching synthetic terms in the tests.
- Avoid next time: confirm search terms in the source corpus and use PowerShell-compatible paths.

### 2026-11-13 — P2-1 ranking fixture

- What went wrong: the first reciprocal-rank test expected the shared passage to rank first, but a keyword leader narrowly won.
- Cause: all three synthetic rows appeared in both ranked lists, producing a near tie under the chosen RRF ranks.
- Fix: make the keyword-leading passage lack an embedding, creating a deterministic combined-rank winner.
- Avoid next time: calculate fixture ranks through both search paths before asserting fused order.

### 2026-11-13 — P2-1 initial static checks

- What went wrong: Ruff found long lines and import ordering; strict mypy found overly broad row and client types.
- Cause: new repository rows and injected provider stubs did not yet share precise annotations.
- Fix: use SQLAlchemy's row type and a shared embedding protocol, and format the affected code.
- Avoid next time: run Ruff and strict mypy after introducing new client/repository boundaries.

### 2026-11-13 — P2-1 full-suite walkthrough failure

- What went wrong: the P1-17 guarded walkthrough failed once during the full backend run.
- Cause: not established; the same test passed on an immediate isolated rerun.
- Fix: rerun the full suite to check whether the failure recurs.
- Avoid next time: preserve the complete failure output and compare suite-order state when a guarded walkthrough fails once.

### 2026-11-13 — P2-1 pytest output capture

- What went wrong: a full-suite retry reported 52 temporary-directory cleanup errors.
- Cause: its redirected log file was inside `--basetemp`, which pytest removes during cleanup.
- Fix: remove that exact log and rerun without placing output inside the base-temp folder.
- Avoid next time: keep command output outside pytest's temporary directory.
### 2026-11-13 — P2-2 import boundary conflict

- What went wrong: import-linter rejects the requested Groq client's `httpx` import in `app/agents`.
- Cause: the task requires HTTP in `agents/llm_client.py`, while the existing generic contract bans it there.
- Fix: paused before changing the contract; awaiting the owner’s choice on a narrow exception or revised boundary.
- Avoid next time: reconcile the agent-client placement with the HTTP import contract before implementation.

### 2026-11-13 — P2-2 test and static-check fixes

- What went wrong: initial stub tests and static checks reported fixture, formatting, and typing errors.
- Cause: a mock response used an unsupported copy method, one response exceeded its requested output limit, and a pacing test timeout was shorter than its expected wait.
- Fix: correct the stub responses and timeout; resolve the reported formatting and typing issues.
- Avoid next time: validate stub usage against request limits and make test deadlines cover deliberate pacing waits.

### 2026-11-13 — P2-2 settings guard

- What went wrong: the first full-suite attempt had many guarded-test setup errors.
- Cause: the new settings validator rejected a configured model-call limit above 8 before the per-run hard cap could clamp it.
- Fix: allow the setting to load and enforce the absolute 8-call ceiling in `PerRunBudget` before any request is sent.
- Avoid next time: enforce runtime ceilings at the budget boundary without making application settings reject older overrides.

### 2026-11-13 — P2-2 import exception approved

- What changed: the owner approved the exact `app.agents.llm_client -> httpx` exception.
- Fix: keep `app.agents` under the HTTP ban with only that exact import ignored, and add a test proving another agent import breaks lint.
- Avoid next time: keep any exception module-specific and test the forbidden neighboring case.

### 2026-11-13 — P2-2 full-suite log assertion

- What went wrong: one full-suite run failed while capturing the client usage log, although the focused test passed.
- Cause: another test's logging setup affected pytest's capture state across the longer run.
- Fix: stub the logger method directly and assert the exact token-only log string.
- Avoid next time: test secret-safe logging through an isolated logger spy rather than shared capture state.

### 2026-11-13 — P2-3 seeded conversation assumption

- What went wrong: the first PostgreSQL tool test expected seeded messages.
- Cause: seed data creates tickets without conversation rows.
- Fix: test the empty conversation, then verify a posted agent message.
- Avoid next time: assert only seed guarantees; create test rows for other cases.

### 2026-11-13 — P2-3 pytest command path

- What went wrong: the first root-level full-suite command could not find Python.
- Cause: it used the parent-folder virtual-environment path from the project root.
- Fix: rerun with `\.venv\Scripts\python.exe`.
- Avoid next time: match the venv path to the command's working directory.

### 2026-11-13 — P2-4 schema test assumptions

- What went wrong: an early repair test expected an unqualified error name, and schema tests passed Python dicts that strict JSON parsing correctly rejects.
- Cause: tests did not initially mirror the wire-format error summary and JSON payload.
- Fix: assert the sanitized field/type summary and validate JSON strings through Pydantic; corrected Ruff import/type syntax findings.
- Avoid next time: test model contracts using actual JSON request/response shapes and run targeted checks before the full suite.

### 2026-11-13 — P2-6 mock subprocess startup deadline

- What went wrong: the full suite's mock subprocess test timed out waiting for Uvicorn readiness.
- Cause: importing the mock app took 8.9 seconds, exceeding the test's 8-second deadline on this Windows run.
- Fix: raised the test-only startup deadline to 30 seconds; isolated subprocess test passed (1 passed in 41.1 seconds).
- Avoid next time: allow for cold Windows imports when setting subprocess readiness deadlines.

### 2026-11-14 — P2-7 dependency resolution

- Symptom: the initial package-resolution command failed with `WinError 10013`.
- Cause: sandbox network access was denied; the exact dependency set resolved without pin changes.
- Fix: install only from the owner-approved `requirements.lock` after access was available.
- Verification: locked installation completed; the final backend suite passed (885 tests).

### 2026-11-14 — P2-7 strict test typing

- Symptom: strict mypy rejected Starlette test responses passed to helpers typed only as `httpx.Response`.
- Cause: the approved dependency tree adds `httpx2`, which Starlette selects for its test client.
- Fix: type the helpers by the response interface they actually use; runtime test behavior is unchanged.
- Verification: `mypy app tests` passed with no issues.

### 2026-11-14 — P2-7 workflow stub assertions

- Symptom: an early graph assertion expected trace entries from no-write stub functions, and the finish node initially omitted a completed status.
- Cause: stub handlers intentionally emit no trace; the default finish behavior was not explicit for injected handlers.
- Fix: assert the traced nodes only and set `completed` only when no Phase 3 stub status exists.
- Verification: focused workflow tests passed (16 tests), then the full backend suite passed (885 tests).

### 2026-11-15 — P2-8 test command path

- What went wrong: a focused pytest command could not find the Python executable.
- Cause: I used a backend-local venv path while running from the backend folder.
- Fix: ran tests from the project root with `\.venv\Scripts\python.exe`.
- Avoid next time: match the venv path to the command's working directory.

### 2026-11-15 — P2-8 run metrics assertion

- What went wrong: the first new failure-path test expected only the failure code.
- Cause: safe run metrics also include non-sensitive step and model-call counters.
- Fix: asserted those zero counters with the failure reason; runner behavior was unchanged.
- Avoid next time: include documented safe counters when asserting the metrics object.

### 2026-11-15 — P2-8 OpenAPI operation count

- What went wrong: the snapshot contract test still expected 14 operations after adding run polling.
- Cause: its explicit count was not updated with the approved additive `GET /runs/{run_id}` route.
- Fix: updated the count to 15 and regenerated the snapshot from the app factory.
- Avoid next time: update the hard-coded operation set and count together for additive routes.

### 2026-11-15 — P2-8 full-suite walkthrough temp cleanup

- What went wrong: the walkthrough passed all eight steps, then failed while cleaning its temporary directory.
- Cause: its temporary files were placed outside the project-local pytest temp folder.
- Fix: place only the walkthrough's temporary subdirectory under `backend/.pytest-tmp`.
- Avoid next time: keep subprocess and file-test scratch data under the approved local temp root.

### 2026-11-15 — P2-8 ticket status boundary scan

- What went wrong: the full suite flagged assignments to `WorkflowRun.status` as ticket status writes.
- Cause: the AST scan treated all objects with a `.status` field as tickets.
- Fix: the scan now excludes typed workflow-run fields and view-only `self.status` assignments.
- Avoid next time: make static write-boundary checks model-aware as new status-bearing tables are added.

### 2026-11-15 — P2-9 card validation checks

- What went wrong: a focused test first rejected JSON enum strings, then a test used an expired ORM object after its session closed.
- Cause: strict model-instance validation did not match JSON payload representation; SQLAlchemy expires rows when the session ends.
- Fix: validate serialized JSON against the closed Pydantic schema and capture the message id inside the session.
- Avoid next time: validate at the JSON boundary and save scalar ids before closing database sessions.

### 2026-11-15 — P2-9 full-suite command path

- What went wrong: the first full-suite command used a backend-relative venv path from the project root.
- Cause: the command path was relative to the wrong working directory.
- Fix: reran with the root `.venv` executable and the approved project-local basetemp.
- Avoid next time: use the root venv path for project-root pytest commands.

### 2026-11-15 — P2-9b focused validation

- What went wrong: a database-guard test supplied SQLite to `Settings` and failed before reaching its intended assertion.
- Cause: the test bypassed the settings layer's PostgreSQL-only URL validation.
- Fix: build valid synthetic settings, then change the in-memory test value to exercise the workflow builder guard.
- Avoid next time: construct valid settings first when testing a later composition-layer rejection.

### 2026-11-15 — P2-9b backend tool path

- What went wrong: the first focused quality command looked for Python under `backend/.venv`.
- Cause: the virtual environment is at the project root, not inside `backend`.
- Fix: reran using `..\\.venv\\Scripts\\python.exe` from `backend`.
- Avoid next time: confirm the working directory before choosing a relative venv path.

### 2026-11-15 — P2-9b full-suite walkthrough cleanup

- What went wrong: one full-suite run passed all walkthrough steps but reported `PermissionError` while cleaning its temporary directory.
- Cause: the cleanup error did not reproduce when the walkthrough test ran alone; the exact Windows file lock was not identified.
- Fix: reran the isolated walkthrough successfully and started another full suite.
- Avoid next time: check the standalone test before changing walkthrough behavior when only temporary cleanup fails.

### 2026-11-15 — P2-9b import boundary

- What went wrong: import-linter rejected `httpx` imported by the workflow composer.
- Cause: transport construction was placed outside the single approved HTTP module.
- Fix: moved transport creation into `app.agents.llm_client`; all four contracts then passed.
- Avoid next time: keep provider transport construction inside the layer allowed to own HTTP.

### 2026-11-15 — P2-9b status-detail typing

- What went wrong: strict mypy rejected a nullable reason passed to the fixed status-detail map.
- Cause: the `None` fallback needed an explicit branch before dictionary lookup.
- Fix: handle the missing reason separately, then use the typed lookup.
- Avoid next time: keep optional keys outside typed dictionary lookups.
# 2026-11-15 — P2-9b staging
- `git add` could not create `.git/index.lock` (Permission denied); no stale lock file existed.
- Cause: the current sandbox grants the repository metadata directory read-only access.
- Fix: retry the already-approved staging operation with the required repository write access.
- Avoidance: confirm Git metadata write access before staging or committing.
# 2026-11-16 — P2-10 test fixture
- What went wrong: focused failure-scenario tests stopped during collection with invalid base64 padding.
- Cause: the copied synthetic PNG fixture string was truncated.
- Fix: replace it with the already-tested 1x1 PNG fixture used by the evidence integration tests.
- Avoidance: reuse known test fixtures instead of retyping encoded binary data.

### 2026-11-16 — P2-13 test collection

- What went wrong: the full suite stopped during collection before running tests.
- Cause: pytest no longer accepts nested `pytest_plugins`, and moving it to the root double-registered the integration conftest.
- Fix: import the guarded `migration_control` fixture directly into the failure-scenario conftest.
- Avoid next time: reuse fixtures by importing their definitions instead of registering a conftest as a plugin.

### 2026-11-16 — P2-13 full-suite evidence test

- What went wrong: the full run had one evidence test return 401 instead of 404; 924 other tests passed.
- Cause: not confirmed. Two later full runs passed, including one with P2-10 tests, and the failing test passed alone.
- Fix: no product change; the failure could not be reproduced.
- Avoid next time: compare full, isolated and test-excluded runs before attributing an intermittent failure.
- Hypothesis: JWT expiry or clock timing near a boundary; unconfirmed.

### 2026-11-16 — P2-13 eligible draft regression

- What went wrong: an eligible refund workflow failed before tool gathering.
- Cause: the workflow passed a stored category string to code that expected a `ComplaintCategory` enum.
- Fix: convert the stored value at the workflow-to-agent boundary; the regression now reaches tool gathering.
- Avoid next time: preserve typed domain values at boundaries between persistence and workflow code.

### 2026-11-18 — P2-14 resolved order-status response

- What went wrong: after the workflow began resolving answered order-status tickets, ticket creation returned 500.
- Cause: the response tried to create resolved wording without the verified details required by the status template.
- Fix: return the status text from the already-saved verified order card through the ticket service.
- Avoid next time: check create, list, and detail response formatting when adding a terminal ticket status.

### 2026-11-18 — P2-11 eligible workflow citations

- What went wrong: the guarded Phase 2 matrix found TKT-102's eligible draft had no policy references.
- Cause: not confirmed; the test stopped at the first failed citation assertion.
- Fix: none yet; stopped without changing application code or weakening the assertion.
- Avoid next time: verify policy retrieval references before validating an eligible draft.

### 2026-11-19 — P2-15 full-suite validation

- What went wrong: the backend suite had two failures, and strict mypy reported eight errors in the uncommitted P2-11 integration test.
- Cause: TKT-102's P2-11 setup supplied no policy citations, so the new guard stopped the draft; another P2-11 assertion expected logout 200 while the endpoint returns 204. The mypy errors are in the same P2-11 test file.
- Fix: the P2-15 unit regression passes; P2-11 tests were left untouched pending approval.
- Avoid next time: seed policy chunks in the guarded integration setup and assert the endpoint's documented logout status.

### 2026-11-19 — P2-11 test fixture follow-up

- What went wrong: P2-11's integration matrix had no retrieved citations, its logout assertion expected the wrong status, and its checkpoint JSON caused strict mypy errors.
- Cause: the fixture stored policy documents without chunks/embeddings; the assertion expected 200 instead of the endpoint's 204; decoded checkpoint values were not narrowed before use.
- Fix: the guarded fixture now ingests synthetic chunks with a stub embedding, asserts citations before drafting, expects 204, and narrows JSON values; all 3 tests pass.
- Avoid next time: create retrieval-ready fixtures and type-check JSON boundaries when adding integration tests.

### 2026-11-20 — P2-16 full backend verification

- What went wrong: the full backend suite had four failures after enforcing the no-passage policy gate.
- Cause: three prompt-injection test scenarios and the eligible-run regression had no retrieved policy citations but expected model investigation to continue.
- Fix: the gate correctly escalates these cases; their test fixtures need applicable policy citations to continue testing model behavior.
- Avoid next time: seed policy chunks with stubbed embeddings in every integration fixture that expects an eligible agent run.

### 2026-11-20 — P2-16 fixture follow-up

- What went wrong: four older workflow tests stopped before the model behavior they were meant to exercise.
- Cause: their guarded test databases had policy text but no retrieved citations, so the new fail-closed gate correctly escalated.
- Fix: a shared test-only helper ingests synthetic policy chunks and deterministic embeddings for those fixtures; the full suite then passed.
- Avoid next time: make retrieval citations explicit in any fixture that expects an eligible agent run.

### 2026-11-20 — P3-1 proposal integration check

- What went wrong: the proposal service rejected workflow output restored from the checkpoint.
- Cause: the checkpoint stores strict Pydantic output as JSON strings and lists, while the service parsed it as typed Python enum and tuple values.
- Fix: validate the serialized value with Pydantic's JSON validator; the focused PostgreSQL tests pass.
- Avoid next time: validate checkpoint data using the same JSON representation that the workflow persists.

### 2026-11-20 — P3-1 full-suite fixture follow-up

- What went wrong: the eligible-draft regression failed after proposal saving became active.
- Cause: its fake model returned no policy citation even though saved proposals require verified citations.
- Fix: the test stub now takes one citation from the code-built verified run data; the test passes.
- Avoid next time: have successful proposal stubs cite verified evidence and policy data.

### 2026-11-20 — P3-2 ticket-status boundary scan

- **Date:** 2026-11-20.
- **Symptom:** the first full backend run failed `test_only_ticket_service_functions_write_ticket_status`.
- **Cause:** its AST scan treated `Approval.status` as `Ticket.status` after approval decision writes were added.
- **Fix:** scope the scan to ticket status writes and exclude typed approval, proposal and workflow-run status fields.
- **Verification:** final guarded backend suite: 961 passed; Ruff, strict mypy, all four import-linter contracts, and diff-check passed.

### 2026-11-21 — P3-3 walkthrough temporary-log cleanup

- **What went wrong:** the full backend suite failed the Phase 1 walkthrough after all eight steps passed, while removing its temporary directory.
- **Cause:** Windows returned `WinError 32` for the temporary `mock-uvicorn.log`; no Python subprocess remained.
- **Fix:** cleanup retries only that sharing violation a bounded number of times; focused retry tests and the full suite then passed.
- **Avoid next time:** close subprocess resources before cleanup and retry only transient sharing violations, leaving other permission errors visible.

### 2026-11-21 — P3-3b reviewer download query

- **What went wrong:** the first focused reviewer-download run raised a SQLAlchemy attribute error.
- **Cause:** the new visibility query used misspelled `in__`/`notin__` operators.
- **Fix:** use SQLAlchemy's `in_` and `notin_`; all three focused authorization tests then passed.
- **Avoid next time:** run the focused guarded endpoint tests immediately after adding a query predicate.

### 2026-11-21 — P3-3b Git staging permission

- **What went wrong:** Git could not create `.git/index.lock` during staging.
- **Cause:** the workspace sandbox did not grant write access to Git metadata.
- **Fix:** retry the exact authorized staging operation with elevated workspace permission.
- **Avoid next time:** identify sandbox metadata permissions before staging; do not remove a lock unless one exists and no Git process is active.
### 2026-11-21 — P3-4 verification follow-ups

- What went wrong: the first full backend run flagged the status-write boundary scan, and Ruff then scanned a pytest temporary fixture under `backend`.
- Cause: the scanner mistook `RefundOperation.status` for `Ticket.status`; the temporary fixture directory was inside Ruff's source tree.
- Fix: the scanner now distinguishes refund-operation status, preserving its negative test; the exact temporary folder was removed before rerunning Ruff.
- Avoid next time: keep AST boundary checks model-aware and place temporary test output outside directories scanned by lint tools.

### 2026-11-21 — P3-4 Git staging permission

- What went wrong: `git add` could not create `.git/index.lock`.
- Cause: the workspace sandbox denied writes to Git metadata; no stale lock file existed.
- Fix: retried the authorized staging operation with elevated workspace permission.
- Avoid next time: check Git metadata permissions before staging; never remove an index lock unless one exists and no Git process is active.

### 2026-11-21 — P3-5 guarded integration and static checks

- What went wrong: early checks found a migration bind-parameter parse error, a fixture ID collision, a missing ticket transition, and lint/type errors in test doubles; two full runs also hit PostgreSQL deadlocks during concurrent reconciliation.
- Cause: a JSON literal contained SQLAlchemy's `:name` bind syntax; a test reused a display ID; the state machine lacked `being_checked -> escalated`; payment stubs did not implement the lookup protocol; concurrent lock acquisition could raise SQLSTATE `40P01`.
- Fix: build the JSON value with `jsonb_build_object`, use a unique ID, add the approved transition, complete and type the stubs, refresh locked rows, and retry only deadlock-victim lock acquisition twice. The final full suite passed.
- Avoid next time: test migration SQL against PostgreSQL, give test records unique identifiers, update strict stubs with protocol changes, and include concurrent recovery in full-suite verification.

### 2026-11-21 — P3-6 focused verification

- What went wrong: early focused attempts hit a missing repository type import, incorrect test setup for a second active refund, and one pytest command without its test-file path.
- Cause: the reviewer-note query used `datetime` before importing it; the partial unique index correctly forbids two active operations for one return; the test invocation was incomplete.
- Fix: add the import, give the second synthetic case its own order and return, and rerun the full node id. The focused and full suites pass.
- Avoid next time: use a distinct return/order for each active refund fixture and verify the complete pytest path before running.
### 2026-11-21 - P3-6 commit permission issue

- What went wrong: Git could not create `.git/index.lock` on the first commit attempt.
- Cause: the workspace process lacked write permission for the repository metadata.
- Fix: confirmed no lock file was left behind, then retried the authorized commit with repository write access.
- Avoid next time: check repository metadata permissions before starting the commit.
### 2026-11-21 - P3-6b full-suite reconciliation deadlock

- What went wrong: the full backend run failed in `test_two_simultaneous_recoveries_record_one_refund_transition`; 1004 tests passed and one failed.
- Cause: concurrent reconciliation transactions deadlocked at audit-event flush while the foreign key checked the shared `workflow_runs` row. The isolated test passed; the full-suite failure recurred.
- Fix: no fix applied; this P3-5 recovery-path change needs owner approval as a separate task.
- Avoid next time: include the concurrent-recovery test in full-suite runs and review lock order for audit inserts.

### 2026-11-21 - P3-5b reconciliation audit deadlock resolved

- What went wrong: concurrent reconciliation transactions deadlocked while writing refund audit events.
- Cause: one path locked the refund operation before the audit event's foreign key touched its workflow run; other paths lock parent rows first.
- Fix: both audit-writing refund paths now lock Order, Ticket, Run, Proposal, then RefundOperation before the insert; retries remain a fallback. The focused test passed 20/20 and the full backend suite passed twice.
- Avoid next time: acquire parent locks in the shared order before any audit insert with those foreign keys.

### 2026-11-22 - P3-5b deterministic lock-order test setup

- What went wrong: the first new test attempt reused one return for several active refund scenarios and hit the intended partial unique index; a later strict-mypy run also found a test-spy return annotation mismatch.
- Cause: the scenarios shared database state, and the spy annotation described a different helper result type.
- Fix: the test clears only its own refund-operation rows between independent scenarios and uses the helper's actual tuple type. The refund-service module, strict mypy and static checks pass.
- Avoid next time: isolate refund scenarios by return and keep test-double annotations aligned with the function being wrapped.

### 2026-11-22 - P3-5c deterministic lock-order test first run

- What went wrong: the first deterministic lock-order test failed before checking locks because two scenarios tried to create active operations for the same return.
- Cause: the partial unique index correctly allows only one active refund operation per return.
- Fix: the test removes its own operation row between independent scenario setup, then the focused and full suites passed.
- Avoid next time: isolate integration scenarios around the active-refund-per-return constraint.

### 2026-11-22 - P3-7 parallel guarded database test runs

- What went wrong: focused integration test processes overlapped and one process saw the test schema during another process's reset.
- Cause: both processes used the same guarded test database while their module fixtures migrated it.
- Fix: reran the database-backed test modules sequentially; the full guarded suite then passed.
- Avoid next time: never run PostgreSQL integration suites in parallel against the shared guarded database.

### 2026-11-22 - P3-7 workflow integration timing assumption

- What went wrong: the order-status workflow test expected the POST response to contain a completed run and resolved ticket immediately.
- Cause: the API may return the current `running` status when its configured wait limit expires; ticket creation does not wait without a limit.
- Fix: the test now polls the run endpoint within a bounded deadline and checks final ticket detail; application behavior is unchanged.
- Avoid next time: assert the durable final state separately from the immediate response when the runner is allowed to return early.

### 2026-11-22 - P3-9 initial test harness failures

- What went wrong: the first focused run had failures before asserting refund behavior.
- Cause: TestClient defaulted to a non-loopback identity rejected by the mock admin guard; two helpers passed the fixture wrapper instead of its engine and returned detached ORM rows.
- Fix: configured the mock test client as loopback, passed the guarded engine, and returned plain status values.
- Avoid next time: honor mock route guards in in-process tests and keep database helper outputs detached-safe.

### 2026-11-22 - P3-9 command working-directory mismatch

- What went wrong: a root-folder verification command could not find the Python executable.
- Cause: it used the backend-relative `..\.venv` path while already at the project root.
- Fix: reran with the root-relative `.\.venv\Scripts\python.exe`; the full suite passed.
- Avoid next time: choose the virtual-environment path from the command's working directory.

### 2026-11-22 - P3-9 mock import path assumption

- What went wrong: importing the mock package from the backend working directory failed.
- Cause: the project root was not on `sys.path` in that test context.
- Fix: the test-only fixture adds the resolved project root before importing the mock app.
- Avoid next time: resolve test-only sibling packages from `__file__`, not the current directory.

### 2026-11-22 - P3-9 staging permission

- What went wrong: Git could not create `.git/index.lock` while staging the test file.
- Cause: the initial workspace process lacked write permission for repository metadata.
- Fix: confirmed no lock file remained, then staged the authorized file with repository write access.
- Avoid next time: check repository metadata permissions before staging or committing.

### 2026-11-22 - P3-10 Git staging permission

- What went wrong: Git could not create `.git/index.lock` on the first staging attempt.
- Cause: the workspace process lacked write permission for repository metadata.
- Fix: confirmed no lock file remained, then staged only the authorized test files with repository write access.
- Avoid next time: verify repository metadata permissions before staging.

### 2026-11-23 - P3-11 exit checks

- What went wrong: the focused Demo A check found that pre-confirmation wording says “approved”; Demo C ended with a failed run after the refund entered reconciliation.
- Cause: the P3-11 wording requirement conflicts with PRD 11.5, and the workflow reported `WORKFLOW_STATUS_MISSING_OR_INVALID` for the reconciliation result.
- Fix: not applied; application changes require owner approval.
- Avoid next time: resolve the wording contract and workflow status mapping before claiming the exit checks pass.

### 2026-11-23 - P3-11 restart test health probe

- What went wrong: the test called `/health` using the app's default dependency checker, which loads runtime settings and probes configured services.
- Cause: the test app had not replaced the health checker with a synthetic result.
- Fix: the P3-11 test app now injects a synthetic health checker; the probe performed no writes, and its database target was not verified.
- Avoid next time: inject the health checker in every test app that exposes `/health`.

### 2026-11-23 - P3-12 Git staging

- What went wrong: Git could not create `.git/index.lock` while staging the authorized P3-12 files.
- Cause: the workspace process lacks write permission for repository metadata.
- Fix: not resolved yet; no files were staged.
- Avoid next time: verify repository metadata write access before staging.

### 2026-11-23 - P3-11 Git staging

- What went wrong: Git again could not create `.git/index.lock` for the P3-11 test-only stage.
- Cause: the same repository metadata permission boundary prevented the normal stage.
- Fix: no P3-11 files were staged in the failed attempt; use the approved repository write access.
- Avoid next time: check `.git` write access before starting a multi-commit task.

### 2026-11-23 - P3-11 docs staging

- What went wrong: staging the three approved documentation files hit the same `.git/index.lock` permission denial.
- Cause: normal workspace write access cannot update the repository index.
- Fix: docs were not staged by the failed command; retry with the approved repository write access.
- Avoid next time: use repository write access for staging in this workspace.

### 2026-11-23 - P3-13 focused test command

- What went wrong: the first focused pytest command could not start because it pointed to `backend/.venv`.
- Cause: the project virtual environment is at the repository root.
- Fix: reran with `..\\.venv\\Scripts\\python.exe` from `backend`; 11 focused tests passed.
- Avoid next time: confirm the interpreter path from the selected working directory before running tests.

### 2026-11-23 - P3-13 Ruff check

- What went wrong: the first Ruff check found unsorted imports in the test files updated to use the helper.
- Cause: adding the shared helper imports left some import blocks out of order.
- Fix: Ruff sorted those imports; focused tests and the full suite passed afterward.
- Avoid next time: run Ruff after routing tests through a shared helper.

### 2026-11-23 - P4-1 LLM timeout status review

- What went wrong: an LLM timeout fails the workflow run but leaves the ticket `investigating`.
- Cause: the timeout propagates from classification; the runner records the failed run without changing the ticket.
- Fix: no behavior change yet; recorded as a pending product decision in `memory.md`.
- Avoid next time: keep an explicit case for timeout status and verify the chosen customer-visible behavior before changing it.

### 2026-11-23 - P4-1 dataset validation test

- What went wrong: a focused validation test failed while unpacking its raw case helper result.
- Cause: the helper returns two values, but the new assertion initially expected three.
- Fix: corrected the test unpacking; no product code changed.
- Avoid next time: check helper return shapes when extending validation tests.

### 2026-11-23 - P4-1 strict mypy

- What went wrong: strict mypy rejected an unnecessary type-ignore in the new test.
- Cause: the Pydantic frozen-field assignment already type-checks; only the runtime assertion needs to catch the validation error.
- Fix: removed the unused ignore; no product code changed.
- Avoid next time: run strict mypy on each new test file before adding type suppressions.

### 2026-11-23 - P4-1 AA-07 dataset correction

- What went wrong: the first dataset-update command could not launch Python.
- Cause: it used a backend-relative virtual-environment path from the repository root.
- Fix: reran with the root-relative interpreter; case and manifest updated successfully.
- Avoid next time: choose the interpreter path from the command's working directory.

### 2026-11-23 - P4-1 focused validation rerun

- What went wrong: the first rerun command could not find Python.
- Cause: it used the repository-root interpreter path while the shell was in `backend`.
- Fix: reran with `..\\.venv\\Scripts\\python.exe`; all 10 dataset tests passed.
- Avoid next time: select the virtual-environment path for the current working directory.

### 2026-11-23 - P4-2 Step 1 static checks

- What went wrong: the first Ruff and strict-mypy runs found formatting and SQLAlchemy typing issues; one source inspection also used an outdated model-file path.
- Cause: initial reset code used long expressions and metadata APIs whose static types differ from runtime behavior.
- Fix: split expressions, checked table schema types explicitly, and corrected the model path; unit tests, Ruff, mypy and import-linter then passed.
- Avoid next time: inspect the current package tree and run targeted static checks before the final Step 1 review.

### 2026-11-23 - P4-2 reset against an unmigrated test database

- What went wrong: reset tests could not truncate app tables because the guarded database had no app schema.
- Cause: the integration fixture assumed migrations had already been applied.
- Fix: the fixture now runs Alembic upgrade head with the validated TEST_DATABASE_URL before reset; it never drops a schema.
- Avoid next time: let the guarded fixture verify and upgrade the test schema before any reset.

### 2026-11-23 - P4-2 guarded integration rerun environment

- What went wrong: the Codex-shell rerun stopped because TEST_DATABASE_URL was not present.
- Cause: the guarded URL was set only in the owner PowerShell session, not this shell.
- Fix: rerun the integration command in that same PowerShell session; no database connection was attempted.
- Avoid next time: run database tests in the shell where the guarded variable is set.

### 2026-11-23 - P4-2 source line lookup

- What went wrong: the first source line lookup returned a regex parse error.
- Cause: the search pattern had an unmatched parenthesis.
- Fix: used PowerShell literal pattern matching; no files were changed by the failed lookup.
- Avoid next time: use literal search patterns for simple symbol lookups.

### 2026-11-24 - P4-2 Step 2 checks

- What went wrong: the first focused test and initial Ruff and mypy checks failed.
- Cause: a SQLAlchemy `IN` parameter is stored as a list; formatting and strict typing issues were also found.
- Fix: corrected the assertion, formatting and type annotations; final checks are rerun after these fixes.
- Avoid next time: inspect SQLAlchemy compiled parameters and run strict checks on new eval helpers before staging.

### 2026-11-24 - P4-2 Step 3 static checks

- What went wrong: initial Ruff, strict mypy and unit-test collection checks reported import, typing and indentation issues in the new pilot harness.
- Cause: test scaffolding used narrower inferred types, and the final guarded-runtime settings line was indented outside its `try` block.
- Fix: corrected import order and annotations, fixed the indentation, and reran the focused unit tests and checks.
- Avoid next time: run syntax, unit and strict typing checks after each harness edit.

### 2026-11-24 - P4-2 Git global-ignore warning

- What went wrong: Git status and diff checks warned that the per-user ignore file could not be read.
- Cause: this workspace shell lacks read access to `C:\Users\Gayathri\.config\git\ignore`.
- Fix: workspace Git checks completed; I left the external file and permissions unchanged.
- Avoid next time: treat the warning as environmental and verify required ignores in the project `.gitignore`.

### 2026-11-24 - P4-2 six-case pilot first run

- What went wrong: the guarded pilot had two failing cases; API-05 never entered payment, and ER-01 stopped in the reviewer path.
- Cause: the runner simulated reviewer approval only for ER-01, not the API-05 restart case; ER-01's exception class was hidden by the result-only report.
- Fix: both eligible cases now use `approval_service`; the console records only the failed case ID and exception class for safe diagnosis.
- Avoid next time: verify reviewer-action setup for every human-assisted eligible case and keep safe diagnostics separate from JSONL results.

### 2026-11-24 - P4-2 pilot approval diagnostic correction

- What went wrong: the second guarded pilot still failed in both eligible cases after the reviewer-service path was added.
- Cause: that change did not fix the approval-path exception; the pytest failure summary did not show the safe diagnostic.
- Fix: the integration assertion now includes only failed case IDs, fixed assertion codes and the harness's exception-class-only log record.
- Avoid next time: include bounded, secret-safe failure diagnostics in eval assertions so a guarded rerun identifies the cause.

### 2026-11-24 - P4-2 guarded eval schema drift

- What went wrong: eval reset hit `UndefinedTable` for `app.action_proposals` in the guarded test database.
- Cause: the eval fixture trusted an Alembic upgrade to repair an existing app schema even when its recorded revision and physical tables could be out of sync.
- Fix: after rechecking the guarded database, the fixture now rebuilds only the test database's `app` schema before upgrading; it does not touch application code or the development database.
- Avoid next time: rebuild the guarded app schema before module-level eval migrations, then verify the physical app table list against metadata.

### 2026-11-24 - P4-2 pilot schema preparation

- What went wrong: a pilot reset reached `TRUNCATE` while `app.action_proposals` was missing.
- Cause: the pilot upgrade path also trusted the schema's stored Alembic revision without verifying its physical tables.
- Fix: the pilot now uses the same guarded `app`-schema rebuild before migrating.
- Avoid next time: run the reset integration tests before the pilot, in one process, and check the physical table list after migration.

### 2026-11-24 - P4-2 eligible pilot detached ORM row

- What went wrong: both eligible pilot cases raised SQLAlchemy `DetachedInstanceError` during reviewer setup.
- Cause: the harness read a customer ORM object's user ID after `runner.start()` rolled back its session and expired the row.
- Fix: the harness now copies customer and user IDs to UUID values before starting the run and uses those scalars afterward.
- Avoid next time: do not retain ORM rows across workflow calls that may rollback or close their session.
### 2026-11-24 — P4-2 Step 4 focused test import

- What went wrong: the focused eval unit suite initially failed with `NameError: User is not defined` after a cleanup removed an import still needed by the test app helper.
- Cause: the new endpoint-level expired-approval check loads the reviewer model for dependency injection.
- Fix: restored the `User` import and reran the focused eval unit suite successfully (36 passed).
- Avoid next time: run the focused tests after import cleanup before running the static checks.

### 2026-11-24 — P4-2 staging permission

- What went wrong: Git could not create `.git/index.lock` while staging the requested files.
- Cause: the workspace process lacked permission to write the repository index; no stale lock file existed.
- Fix: staged only the approved code and documentation paths through the authorized Git operation.
- Avoid next time: check for a stale lock first, then request the approved staging permission instead of changing repository ACLs.

### 2026-11-24 — P4-2 guarded full evaluation assertions

- What went wrong: the 60-case runner completed but exited nonzero: 38 passed and 22 cases failed assertions (33/48 tuning, 5/12 held-out).
- Cause: the supplied report contains fixed assertion codes; nine cases show `unexpected_exception`, but no exception type or trace was included, so their underlying causes are unconfirmed.
- Fix: recorded the failed IDs and codes in the ignored evaluation report; no production behavior, held-out stubs, or case definitions were changed to force passes.
- Avoid next time: capture the runner's safe case-id/exception-type diagnostics when executing the guarded evaluation, then investigate each failing case before changing anything.

### 2026-11-24 — P4-2 diagnostic import check

- What went wrong: Ruff rejected the new diagnostic enum imports as unsorted.
- Cause: adding the enum changed the required import order in two files.
- Fix: reordered those imports; the focused tests and quality checks then passed.
- Avoid next time: run Ruff immediately after adding imports.

### 2026-11-24 — P4-2 observed-state diagnostic Ruff check

- What went wrong: Ruff flagged a missing `Literal` import and unsorted test imports.
- Cause: the new enum-only result annotations referenced `Literal` without importing it, and the test import block was not in Ruff's order.
- Fix: added the typing import and sorted the test imports.
- Avoid next time: run Ruff directly after adding typed diagnostic fields.

### 2026-11-24 — P4-2 eval result validation masked case assertions

- What went wrong: many eval rows were reported with `result_validation_failed` instead of their case assertion codes.
- Cause: normal rows carried an assertion phase without an exception class, violating the result schema; a second schema failure could replace the original assertions.
- Fix: normal rows now omit exception metadata, and result construction preserves original codes while recording only allowlisted field and error categories.
- Avoid next time: validate result-schema changes with both valid and invalid row tests before running the guarded evaluation.

### 2026-11-24 — P4-2 EV-API-08 failed run status

- What went wrong: a definitive provider failure left EV-API-08's run in `awaiting_reconciliation` even though the refund and ticket were failed.
- Cause: the reconciliation path does not apply the PRD 11.5 failed-refund mapping to the run.
- Fix: recorded as a known defect and proposed separate fail-first task; no production change made in P4-2.
- Avoid next time: add a guarded regression for provider failure across refund, ticket and run states before changing the state transition.

### 2026-11-24 — P4-2 focused fixture tests

- What went wrong: the first focused fixture run had two test-only `NameError` failures.
- Cause: the new tests omitted local test helper and type imports.
- Fix: added the missing imports and a local SQL recording fake; the focused fixture suite then passed.
- Avoid next time: run the single touched test file immediately after adding fixture tests.

### 2026-11-25 — P4-2 unit suite stale policy assertion

- What went wrong: the full unit suite had one failure after the default eval policy corpus began including v2.
- Cause: an older harness test still asserted that the default corpus omitted v2.
- Fix: updated the assertion to require the default corpus to include v2; case-specific historical and no-policy fixtures remain explicit.
- Avoid next time: update every corpus-selection test when changing the harness default.

### 2026-11-25 — P4-2 focused harness checks

- What went wrong: the first focused test command used a missing backend-local interpreter, and the new race test used a nonexistent run-status enum member.
- Cause: the project virtual environment is at the repository root, and the test must use the actual `waiting_for_approval` value.
- Fix: reran with the root virtual environment and corrected the test value; focused tests and checks passed.
- Avoid next time: confirm the interpreter path and enum members before running the focused suite.

### 2026-11-26 — P4-2 API-06 crash-recovery resume finding

- What went wrong: the crash-recovery eval raised `UnboundLocalError` during workflow invocation (`app/workflows/graph.py:164`); the observed run failed with a reserved refund and no provider call.
- Evidence: the safe diagnostic identifies the workflow invocation frame. The variable name was not present in the supplied output; no exception message was recorded.
- Proposed task: add a failing test for crash-recovery resume, then fix the unbound local in the smallest app change.

### 2026-11-26 — P4-2 MI-06 resumed category finding

- What went wrong: resumed MI-06 reached policy retrieval with a category that has no enum `.value` attribute (`app/policies/retrieval.py:65`).
- Evidence: the harness starts from the domain enum and resumes the saved checkpoint; the production retrieval node reads the checkpoint category as an enum (`app/workflows/production.py:413, 418-423`).
- Proposed task: add a failing resumed-workflow test, then normalize the checkpoint category at the workflow boundary.

### 2026-11-26 — P4-2 ER-06 expired-approval resume finding

- What went wrong: after expiry creates a replacement approval, resume sends its ID while the saved checkpoint still contains the old ID (`app/workflows/runner.py:255-264, 435`; rejected at `app/workflows/nodes/wait_for_approval.py:25`).
- Evidence: the eval uses the real approval decision and runner resume path; it fails with `InvalidApprovalResume` before refund execution.
- Proposed task: add a failing guarded test for approving a reissued approval, then update the saved workflow state and resume atomically/safely.

### 2026-11-26 — P4-2 API-08 failed-refund run status finding

- What went wrong: a definite provider failure leaves the workflow run `awaiting_reconciliation` although the refund is failed (`app/services/refund_service.py:664`).
- Evidence: the owner-confirmed eval finding conflicts with the PRD mapping for a failed refund.
- Proposed task: add a failing guarded regression for the run status after definite provider failure, then apply the PRD state mapping through run service.

### 2026-11-26 — P4-2 final baseline and finding classification

- **Baseline:** owner accepted 54/60 cases (43/48 tuning, 11/12 held-out).
- **API-08:** confirmed defect at `app/services/refund_service.py:664`; definite provider failure leaves the run awaiting reconciliation. Proposed task: failing guarded test first, then smallest status fix.
- **API-06:** candidate, unproven by a dedicated failing test; eval reports `UnboundLocalError` at `app/workflows/graph.py:164`. Variable name was not supplied. Proposed task: reproduce with a fail-first crash-recovery test.
- **MI-06:** candidate, unproven by a dedicated failing test; eval reports a non-enum category at `app/policies/retrieval.py:65`. Proposed task: fail-first checkpoint-resume test.
- **ER-06:** candidate, unproven by a dedicated failing test; replacement approval resume is at `app/workflows/runner.py:255, 435`, with validation at `app/workflows/nodes/wait_for_approval.py:25`. Proposed task: fail-first reissued-approval resume test.
- **Labels:** MI-03 is `expectation_conflict` (owner decides). EV-API-09 is a held-out `harness_setup_mismatch`; it remains untouched. No production, case, manifest, or payment-mock changes were made.

### 2026-12-03 — EV-API-06 confirmed checkpoint-resume defect fixed

- **Root cause:** after a crash immediately after refund reservation commits, the checkpoint is at `execute_refund`. Recovery used an empty `Command()` instead of continuing the saved thread. With the pinned LangGraph 1.2.21 behavior, that resume path raises `UnboundLocalError` because `resume_is_map` is read before assignment.
- **Fix:** `WorkflowRunner` now resumes recovery with `None` and the same thread ID; production restores the saved per-run model-call budget from the checkpoint. A RUNNING run without a checkpoint transitions to FAILED with a safe reason and a redacted `workflow_checkpoint_missing` audit event; the ticket is unchanged.
- **Evidence:** guarded regression `test_api06_workflow_recovery_replays_reserved_refund_once` asserts checkpoint `next == execute_refund`, saved model-call count and run ID survive resume, and exactly one operation/key/provider record completes. `test_running_run_without_checkpoint_fails_with_audit_event` covers the explicit missing-checkpoint path. Commit: `a7170c6`.
- **Verification:** `test_refund_restart.py` 11 passed; `test_workflow_runner.py` 14 passed; `test_workflow_checkpointer.py` 2 passed; `test_workflow_graph.py` 7 passed; Ruff, strict mypy (195 files), and all 4 import-linter contracts passed. No eval case, manifest, payment mock, dependency, or spec changed.

### 2026-11-26 — P4-3 initial metrics test validation

- What went wrong: the first report tests could not parse a saved result row, then Ruff flagged new formatting issues.
- Cause: the full result model requires an internal elapsed field omitted from JSONL; the initial report code also had long lines and an unused local.
- Fix: validate a strict projection of saved fields, correct formatting, and rerun the tests and checks successfully.
- Avoid next time: test the serializer's actual persisted shape and run Ruff on new files before the broader checks.

### 2026-11-26 — P4-3 report discovered duplicate-count case

- What went wrong: the accepted full-60 results contain EV-IR-08 with two refund operations and two provider refunds.
- Cause: saved per-case counters exceed one for that case; this is a report finding, not a newly diagnosed root cause.
- Fix: list EV-IR-08 and both observed counts in the metrics report; no application, case, or manifest change.
- Avoid next time: compute duplicate-count metrics from persisted case counts and surface nonzero cases explicitly.

### 2026-11-26 — P4-3 duplicate status not available from aggregate counts

- What went wrong: the first metrics report treated EV-IR-08's two operations and two provider records as a duplicate.
- Cause: the saved row has only aggregate counts and one aggregate refund state, not each operation's state or provider confirmation state.
- Fix: report EV-IR-08 as not determinable from saved counts and exclude it from confirmed duplicate totals.
- Avoid next time: classify duplicates only when per-operation active states or confirmed provider records are saved.

### 2026-11-26 — P4-3 duplicate metric fixture failures

- What went wrong: two metrics tests failed while covering duplicate and failed-case evidence reporting.
- Cause: the duplicate fixture still passed while expecting a failure label, and the evidence fixture duplicated EV-API-09.
- Fix: make the duplicate fixture's outcome consistent and update the existing held-out case fixture instead of adding a duplicate ID.
- Avoid next time: check fixture IDs and expected pass state when extending report scenarios.

### 2026-11-27 — P4-5 result validation and formatting checks

- What went wrong: an initial result-writer test accepted a negative per-return confirmed count; Ruff also flagged formatting in the new runner test.
- Cause: the nested count field lacked a non-negative constraint, and the test needed formatting cleanup.
- Fix: constrain each count to zero or greater, format the test, and align empty return groups so DB and provider status arrays retain the same positions.
- Avoid next time: test nested count constraints and cross-source group alignment before running the broader checks.

### 2026-11-27 — P4-5 aligned-group test fixtures

- What went wrong: metrics tests failed after adding alignment validation; one fixture omitted the empty provider group and a new test called a nonexistent helper.
- Cause: fixtures did not represent the same return set on both sides, and the test helper name was assumed rather than checked.
- Fix: encode empty groups explicitly and write the one-row JSONL fixtures directly.
- Avoid next time: make fixtures follow the serialized group contract and confirm test helpers exist before using them.
