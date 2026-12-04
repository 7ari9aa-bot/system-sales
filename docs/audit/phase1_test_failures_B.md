# Phase 1 — Backend test triage, part B (shard_3.txt + shard_4.txt)

Method: shard file lists recomputed exactly as `runshard.sh` does
(`find tests -name "test_*.py" | sort`, then `NR%4 == n%4`), so shard 3 = 260 files, shard 4 = 260 files.
Each shard re-run in full with `-v --tb=line -rfEs --timeout=180 -p no:cacheprovider` against
`sales_3` / `sales_4` respectively, then every failing file re-run individually with
`-x -q --tb=short` to confirm and locate the defect. No repo files modified.

Status: IN PROGRESS (findings appended as they are understood).


## Findings (append-only; F-B-001..003 already recorded in phase1_findings_driver_notes.md)

### F-B-004 — Budget-exhausted refusal self-deadlocks on the advisory lock and is re-raised as a generic retryable 429
- Severity: **P1** (correctness + user-visible latency on every cap-exhausted AI turn)
- File:line: `backend/app/modules/ai/budget.py:443-452` (`reserve_budget` except-branch), `:495-506`
  (lock wait/timeout), `:408` (`_on_budget_exceeded` raise)
- Evidence (individual re-runs, `-x -q --tb=short`, sales_4 / redis db 6):
  - `tests/assistant/test_chat_scenarios.py::test_chat_22_an_exhausted_budget_refuses_before_any_provider_call`
    → `AIBudgetExhaustedError: monthly AI budget exceeded` raised at `budget.py:408`, then
    `RateLimitExceededError: AI budget reservation timed out waiting for another run of this tenant
    to release the budget lock` at `budget.py:506`; log line `ai.budget_lock_contended_retry`.
  - `tests/test_ai_budget_lock_contention.py::test_the_monthly_cap_still_refuses_a_turn_that_would_cross_it`
    → identical trace (`budget.py:450 → 470 → 506`), different tenant.
- Root cause: `AIBudgetExhaustedError` **subclasses** `RateLimitExceededError`
  (`budget.py:396`). `_reserve_in_session` takes `pg_try_advisory_xact_lock(tenant)` and then, when
  spend crosses the cap, raises `AIBudgetExhaustedError` **while still holding that transaction-scoped
  lock**. The broad `except RateLimitExceededError` in `reserve_budget` cannot tell "could not get the
  lock" from "got the lock and then refused on budget", so it retries on a *fresh* session — which
  blocks on the lock still held by the caller's own open transaction, polls for
  `BUDGET_LOCK_WAIT_SECONDS = 5.0` (`budget.py:63`) and then converts the refusal into a generic
  `rate_limit_exceeded` / HTTP 429. The retry only ever helps when the lock was never acquired.
- Consequences: (a) every budget-exhausted turn pays a 5 s stall; (b) the error type/code is lost, so
  `ai_budget_exhausted` (`retryable=False`) is reported to clients as a retryable 429 — clients retry
  into the same wall; (c) any caller that holds a reservation inside a long transaction deadlocks
  itself.
- Proposed fix: catch only the lock-acquisition timeout, not the domain refusal. Either give the
  lock-timeout its own exception type (`BudgetLockTimeoutError(RateLimitExceededError)`) and catch
  that in `reserve_budget`, or re-raise immediately when the error is `AIBudgetExhaustedError` /
  `AIBudgetFallbackRequested`:
  `except AIBudgetExhaustedError: raise` before `except RateLimitExceededError:`. Add a regression
  test that asserts the refusal is still `AIBudgetExhaustedError` and returns in well under
  `BUDGET_LOCK_WAIT_SECONDS`.
- Classification: **product bug**.

### F-B-005 — Account-closure tests call `AccountClosureService.open()` without the new required `password`
- Severity: P3 (test-only; no runtime impact)
- File:line: `backend/tests/test_account_settings_profile.py:145`, `:159`, `:167`
- Evidence: `TypeError: AccountClosureService.open() missing 1 required keyword-only argument:
  'password'` at `tests/test_account_settings_profile.py:145`. Signature is
  `open(session, user_id, *, mode, reason, password)` (`app/modules/identity/services/account_closure.py:143-145`);
  the HTTP route already passes `password=body.password` (`app/modules/identity/routers/users.py:183-185`).
- Root cause: re-authentication before account closure was added to the service (password verified
  with `verify_password_async` at `account_closure.py:152`, and checked **before** the sole-owner
  blocker), and the three call sites in this test file were not updated. `open()` is called directly,
  bypassing the router.
- Proposed fix: pass the fixture user's plaintext password in all three calls
  (`password=<fixture password>`), keeping the assertions unchanged — the sole-owner test still gets
  `ValidationError` once the password verifies. Add one negative case asserting
  `CurrentPasswordIncorrectError` for a wrong password so the new gate is covered at service level.
- Classification: **stale test**.

### F-B-006 — `provision.py` never re-grants EXECUTE on 5 maintenance functions, so the app role gets `permission denied for function` in the CI/deploy order
- Severity: **P1** (breaks invitation delivery and security-notice draining in any environment where the DB role is created after alembic runs — which is the CI and production order)
- File:line: `backend/tests/test_app_role_function_grants.py:150-157` (the rule);
  `backend/scripts/provision.py:406-417` (`FUNCTION_EXECUTE_GRANTS`, the convergence list);
  offending migrations `backend/migrations/versions/fe2026120304_invitation_delivery_claim.py:149-153`
  and `backend/migrations/versions/fe2026120308_security_notice_queue.py:215-227`
- Evidence: `AssertionError: provision.py never grants the app role EXECUTE on
  ['public.claim_invitation_delivery()', 'public.claim_security_notice()',
  'public.enqueue_security_notice(uuid,uuid,text,text,text,text)',
  'public.finish_invitation_delivery(\nuuid,boolean,text,integer\n)',
  'public.finish_security_notice(uuid,boolean,text,integer)']` at
  `tests/test_app_role_function_grants.py:155`.
- Root cause: those five functions are created and granted **only** inside
  `DO $$ ... IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='sales_app') ...`, and the role does not
  exist yet when alembic runs (CI creates it afterwards), so the guarded GRANT silently does nothing.
  `provision.py` already carries the documented remedy for exactly this drift
  (`FUNCTION_EXECUTE_GRANTS`, with the comment "the migrations that create them cannot grant them to
  a role that is missing") but the list was not extended when the two new migrations landed. Note the
  sibling guard `test_a_migration_grant_never_ships_unguarded` still passes, so the suite's only
  detection is this convergence test — i.e. the hole is real, not a test artefact.
- Impact: `app/modules/identity/email_delivery.py` calls the claim/finish functions at runtime;
  with the role lacking EXECUTE every invitation send and security-notice drain fails at the DB with
  `permission denied for function`, not at the test layer.
- Proposed fix: append the five signatures to `FUNCTION_EXECUTE_GRANTS` in `provision.py`
  (and keep `tests/test_app_role_function_grants.py` as the gate). No migration edit is needed.
- Classification: **product bug** (deployment/provisioning defect).
