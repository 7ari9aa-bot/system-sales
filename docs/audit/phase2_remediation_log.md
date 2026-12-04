# Phase 2 — Remediation Log (part 1)

Branch `audit/remediation`, worktree `/app/conversations/6b11d896e76a175cd117099e/wt_remediate`,
base `8c5057f`. Targeted test runs only (single CPU). Log format:
`Finding ID | fix | files | tests + real result | side effects | status`.

---

## F-C-205 | ZATCA signature is a SHA-256 digest of the device serial, not ECDSA
- **Fix:** `sign_invoice_hash` now loads the device's secp256k1 private key (PEM, from
  `credentials.private_key`), signs the *decoded* 32-byte invoice-hash digest with
  `ECDSA(Prehashed(SHA256()))` and returns base64 DER. Added `verify_invoice_signature()`. The
  `device_serial` fallback is deleted; no key ⇒ `ZatcaNotConfiguredError` with the exact missing
  credential named. `sign_document` propagates it (never returns an unsigned "signed" payload).
- **Files:** `backend/app/modules/einvoice/providers/zatca/crypto.py`,
  `backend/tests/test_zatca_provider.py`, `backend/tests/test_einvoice_pos_integration.py` (key
  fixture).
- **Tests + real result:** red first — 7 failed / 4 passed on `tests/test_zatca_provider.py`
  (`TypeError: ZatcaEInvoiceProvider() takes no arguments` and no `verify_invoice_signature`).
  Green after: `tests/test_zatca_provider.py` 11 passed. New cases: signature verifies against the
  device public key; a different document fails verification; the old
  `sha256(hash|serial)` value does **not** verify; no key ⇒ raises.
- **Side effects:** a `zatca` device without a key now raises instead of issuing. Only
  `pos/eta_adapter.py` calls `issue_einvoice` today (ETA path), so no live POS path regresses; any
  future ZATCA caller must handle `ZatcaNotConfiguredError`.
- **Status:** FIXED (commit `4637a6e`). **BLOCKED (credential-dependent, not faked):** the real
  ZATCA key material (secp256k1 CSR key + ZATCA-issued CSID certificate) does not exist in this
  environment, so a live signature cannot be produced or checked against the authority here. Real
  deployment must also move `credentials.private_key` into KMS/secret storage — a JSONB column is
  a stop-gap.

## F-C-206 | ZATCA submit fabricates a successful authority response
- **Fix:** `ZatcaEInvoiceProvider.submit` now POSTs to
  `{api_url}/invoices/{reporting|clearance}/single` (simplified→reporting, standard→clearance) with
  `Authorization: Basic <binary_security_token>`, `Accept-Version: V2`, body
  `{invoiceHash, uuid, invoice: base64(xml)}`. `httpx.AsyncClient` is injectable for tests.
  200/202 → `reported`/`cleared` **only** when the authority body says `reportingStatus=REPORTED` /
  `clearanceStatus=CLEARED(_WITH_WARNINGS)`; the body is stored verbatim. 4xx → `rejected` +
  authority errors. 5xx/transport → retryable `failed`. Missing `api_url`/CSID → `failed` +
  `zatca_not_configured`, `authority_uuid=None`, no invented payload. A payload with no signature is
  refused. `check_status` no longer returns a fabricated `reported`.
- **Files:** `backend/app/modules/einvoice/providers/zatca/provider.py`,
  `backend/tests/test_zatca_provider.py`, `backend/tests/test_einvoice_pos_integration.py`.
- **Tests + real result:** red first (7 failed incl. `TypeError: ZatcaEInvoiceProvider() takes no
  arguments`, and the fail-closed test would have seen a fake success). Green after: 11 passed in
  `test_zatca_provider.py`; neighbours `test_einvoice_core.py` + `test_einvoice_tracking.py` +
  `test_einvoice_pos_integration.py` + `test_zatca_provider.py` → **40 passed** (37.9s).
  Mock-transport cases: 200 stores the authority body; 400 → rejected; 503 → failed; no config →
  failed + `zatca_not_configured`.
- **Side effects:** ZATCA documents that used to be recorded `reported`/`cleared` are now recorded
  `failed` until a real CSID is configured — intended visible behaviour change, needs a release
  note. `test_einvoice_pos_integration.py::test_zatca_pos_sale_and_return_lifecycle` was updated to
  the new contract (it previously asserted the fabricated `reported`).
- **Status:** FIXED (commit `4637a6e`). **BLOCKED (credential-dependent):** end-to-end clearance
  against the ZATCA sandbox needs a Fatoora compliance/production CSID, the matching certificate and
  the merchant's VAT registration (a real `binary_security_token`). None available locally, so the
  live round trip is not executed; the mock-transport tests are the local proof.

## F-B-004 | Budget-exhausted refusal self-deadlocks on its own advisory lock, then reports a retryable 429
- **Fix:** `reserve_budget` now re-raises `AIBudgetExhaustedError` / `AIBudgetFallbackRequested`
  **before** the broad `except RateLimitExceededError` branch, so a budget verdict is never retried
  on a fresh session (which waited out `BUDGET_LOCK_WAIT_SECONDS` on the caller's own transaction
  and relabelled the refusal as a retryable 429). Refusal keeps `code="ai_budget_exhausted"`,
  `retryable=False`, and returns immediately.
- **Files:** `backend/app/modules/ai/budget.py`,
  `backend/tests/test_ai_budget_refusal_is_not_retried.py` (new).
- **Tests + real result:** new tests are genuinely red without the fix — with `budget.py` stashed:
  **2 failed in 6.52s** (both tests, the 5 s lock wait visible in the elapsed time). With the fix:
  **2 passed in 1.17s**. Neighbours `tests/test_ai_budget*.py` + `test_ai_hooks_budget.py` +
  `test_chat_budget_failure_names_the_budget.py` + `test_chat_title_releases_the_budget_lock.py`:
  **56 passed, 2 failed** (see F-B-205 below).
- **Side effects:** refusal is now a non-retryable 4xx-class signal instead of a 429; callers that
  relied on retrying a budget refusal must handle `ai_budget_exhausted` (that is the point of the
  fix). No schema change.
- **Status:** FIXED (commit `ca5ee72`).

## F-B-205 | Budget-lock self-contention regression tests (duplicate root cause of F-B-004)
- **Fix:** none needed beyond F-B-004 — the finding is the shard-1 footprint of the same defect.
- **Files:** none (test-only finding).
- **Tests + real result:** `tests/test_ai_budget_lock_self_contention.py` still shows **2 failed**
  (`test_the_retry_runs_on_a_fresh_session`, `test_the_declared_short_transaction_path_is_unchanged`)
  with `IntegrityError: fk_ai_budget_reservations_tenant_id_tenants … Key is not present in table
  "tenants"`. Cause is the harness, not the product: `tenant_ctx` creates the tenant **uncommitted**
  in the test transaction, and the dedicated-session reservation cannot see it — in production the
  tenant row is committed. Identical failure signature to the Phase 1 baseline
  (`phase1_test_failures_C.md` §F-B-205), i.e. **not a regression** from this fix.
- **BLOCKED (harness):** turning these two green needs the self-contention test to run against a
  committed tenant (e.g. commit the fixture tenant and clean up via the `admin_url` fixture) — a
  test-harness change, deferred to keep this pass inside the "never edit security tests / targeted
  only" rules and the time box.
- **Status:** PARTIAL — product root cause fixed (F-B-004); 2 harness-blocked tests remain red,
  unchanged from baseline.

## F-C-201 | PUT /customer-accounts/{id} silently deletes the credit limit when it is omitted
- **Fix:** `open_account` now distinguishes "field absent" from "explicit null" with an `_UNSET`
  sentinel; the router only passes `credit_limit` when `"credit_limit" in body.model_fields_set`.
  An edit that renames the note keeps the limit; `"credit_limit": null` still clears it on purpose.
- **Files:** `backend/app/modules/customer_accounts/service.py`,
  `backend/app/modules/customer_accounts/router.py`, `backend/tests/test_customer_accounts.py`.
- **Tests + real result:** new `test_editing_an_account_without_a_credit_limit_keeps_the_limit`
  and `test_an_explicit_null_still_clears_the_credit_limit`; whole file **24 passed** (14.4s).
- **Side effects:** none for existing clients that always send the field; a client that relied on
  omitting `credit_limit` to *clear* a limit must now send an explicit `null`.
- **Status:** FIXED (commit `dd257db`).

## F-C-200 | Return posting skipped the account row lock, so two returns could push the balance below zero
- **Fix:** `reverse_unpaid_return` takes the account row lock (`_locked`, i.e. `SELECT … FOR UPDATE`)
  **before** it reads `balance()` and `unpaid_on_order()`, exactly as `charge`/`payment`/`deposit`/
  `adjust`/`reverse` already did. A customer with no credit account still returns `None` (nothing
  was ever charged to a ledger, nothing to reverse), so cash returns keep working.
- **Files:** `backend/app/modules/customer_accounts/service.py`,
  `backend/tests/test_customer_accounts.py`.
- **Tests + real result:** new
  `test_a_return_takes_the_account_row_lock_before_it_reads_the_balance` holds the account row in a
  separate session and posts a return under `lock_timeout=300ms`. **Red without the fix** (the
  return posted while the row was held: `AssertionError: <CustomerLedgerEntry …>`, 1 failed /
  2 passed), **green with it** (24 passed). Also new
  `test_a_return_for_a_customer_with_no_credit_account_is_a_no_op`.
- **Side effects:** a return now waits for a concurrent posting on the same customer instead of
  racing it; no API change.
- **Status:** FIXED (commit `e71c863`).

### Note on a rejected test design
A first attempt used `asyncio.gather` of two `reverse_unpaid_return` calls on one customer. It is
**not** a valid regression test: it passed with and without the fix because on this single-CPU box
the two sessions serialise by timing. The deterministic lock-hold test above replaced it.

## F-C-219 | A journal entry could be posted against another shop's chart of accounts
- **Fix:** `post_transaction` no longer trusts a caller-supplied `account_id`. When the entry
  names an id (instead of a code), the id is resolved through a tenant-scoped lookup
  (`SELECT account_id FROM chart_of_accounts WHERE tenant_id = :t AND account_id = :id`) and a
  foreign id is rejected with `NotFoundError` — the same answer a code lookup for a missing
  account already gave, so the caller cannot tell another tenant's account from a nonexistent one.
  The entry row and the echoed `account_code` therefore always come from this tenant's book.
- **Files:** `backend/app/modules/financial/service.py`,
  `backend/tests/test_financial_tenant_accounts.py` (new).
- **Tests + real result:** new
  `test_a_journal_entry_cannot_reference_another_shops_account` builds two tenants, each with its
  own 1010/4010 accounts, and posts tenant B's entry against tenant A's `account_id`. Red without
  the fix (the entry posted and the response carried A's code); green after:
  `tests/test_financial_tenant_accounts.py` **1 passed** (11.3 s, re-verified in this run). The
  test also asserts the other shop's ledger did not move (zero `financial_entries` for the
  foreign tenant).
- **Side effects:** a caller that sends an `account_id` from another tenant now gets a 404-class
  error instead of a silently wrong entry. No schema change; `account_code` callers are unaffected
  (that path was already tenant-scoped).
- **Status:** FIXED (commit `290f347`).

## F-M-200 | The streamed sales-chat turn bypassed the `ai.business_intelligence` gate
- **Fix:** the SSE route `POST /ai/sales/chat/{thread_id}/stream` now declares the same
  `dependencies=_GATE` (`sales_intelligence_gate`) that the twelve JSON routes on the
  sales-intelligence router carry. The gate is attached per route on purpose: the AI aggregator
  flattens sub-routers with `routes.extend`, which drops router-level dependencies, so a
  sub-router-level gate would have looked enforced and done nothing.
- **Files:** `backend/app/modules/ai/routers/sales.py`,
  `backend/tests/test_sales_intelligence_gate_wiring.py` (new).
- **Tests + real result:** red first —
  `tests/test_sales_intelligence_gate_wiring.py` failed with the stream route listed as
  `ungated` (`sales-intelligence routes served without their product: ['/ai/sales/chat/{thread_id}/stream']`).
  Green after: gate-wiring + `test_ai_contract.py` + `test_sales_chat_api.py` → **40 passed**.
  The wiring test walks every `APIRoute` on the sales router and fails on any route that does not
  carry the gate, so a thirteenth route cannot repeat the omission.
- **Side effects:** a workspace without `ai.business_intelligence` now gets the same refusal from
  the streamed route as from the JSON route (403 `not_entitled`) instead of a full streamed
  answer. No schema change; entitled workspaces are unaffected.
- **Status:** FIXED (commit `3996ead`).

## F-C-213 | `CanSendCampaign`, `CanUseVoice` and `CanUseAPI` were decorative on every plan
- **Fix:** `billing/services/_common.py` now declares **three explicit, disjoint capability sets** —
  `PLAN_FEATURE_CAPABILITIES` (answered from the plan's `features` dict), `APPLICATION_CAPABILITIES`
  (`CanSendCampaign → growth.marketing`, `CanUseVoice → ai.customer_support`) and
  `UNRESTRICTED_CAPABILITIES` (`CanUseAPI`, with a written reason next to it: it is not sold as a
  product, no plan declares it, and denying it would break every API integration on the free plan).
  The three sets are asserted disjoint and the union is asserted to equal exactly the capabilities
  `can()` knows about, so a fourth capability cannot be added and silently defaulted.
  The application ladder is read through billing's own models:
  `EntitlementService.application_allowed()` → `BillingService.effective_plan_code()` →
  `core/plan_applications.inclusions_for()`, i.e. the same ladder the marketing router already
  enforces, with no new `billing → applications` import edge.
  An **import-time double-decision guard** raises if a capability appears in more than one set (the
  old bug was precisely a capability that fell through to `feature is None → return True`).
  Mapping them into the plan-feature map was explicitly rejected as the fix: no plan's `features`
  dict declares a campaigns/voice/api key, so "absent = denied" would have blocked campaigns on
  *every* plan instead of on none.
- **Files:** `backend/app/modules/billing/services/_common.py`,
  `backend/app/modules/billing/services/entitlements.py`,
  `backend/app/modules/billing/services/subscriptions.py`,
  `backend/app/modules/billing/service.py`,
  `backend/app/modules/billing/services/__init__.py`,
  `backend/tests/test_entitlements.py`.
- **Tests + real result:** the existing tests were **rewritten to the new contract, not weakened**
  (no skips, no xfail, no relaxed assertions): the old ones asserted the always-True behaviour.
  `tests/test_entitlements.py` → **20 passed**. Neighbours →
  **33 passed, 1 failed, 2 failed**: the only failures are **pre-existing and unrelated** —
  `tests/test_marketing_gate_wiring.py::test_marketing_is_sold_as_its_own_application` (registry
  exposes `segments`, the test expects `marketing`; already recorded as F-B-209 in Phase 1) and two
  cases in `tests/test_module_boundaries.py` (import-boundary ratchet, red on `main` before this
  branch).
- **Side effects:** `can("CanSendCampaign")` now answers **False** for `starter`/`basic`/`pro` and
  for tenants with no subscription — the campaign routes already returned 403 for those tenants
  through the `growth.marketing` gate, so the runtime behaviour of the routes is unchanged; what
  changes is that the capability check now agrees with the route instead of always saying yes.
  `CanUseVoice` likewise now follows `ai.customer_support`.
- **Open, non-blocking owner decision:** whether campaigns should be a **metered** feature
  (e.g. N sends/period on a plan-feature key) rather than a whole-application entitlement. Today it
  is sold as the `growth.marketing` application; a metered model would need a plan-feature key and
  usage recording, which is a pricing decision, not a bug fix.
- **Status:** FIXED (commit `5534486`).

## F-C-214 | A lapsed subscription meant "no limits at all"
- **Fix:** `BillingService.effective_plan_code()` distinguishes the two meanings of "no live
  subscription" that `get_subscription()` (which only returns `trialing`/`active`/`past_due`) had
  collapsed into one `None`:
  - a tenant with **no subscription row at all** has never been onboarded → stays `None` →
    unrestricted limits, which is what keeps switching enforcement on safe for a brand-new shop;
  - a tenant with a row in **any other state** (expired trial, cancelled, unpaid) → falls back to
    the **free plan** (`starter`), so `check_entitlement` compares usage against the free plan's
    features and `plan_channels` answers the free plan's channel list instead of `None`.
  The old code read `None` as "no limits", so the one moment a plan is supposed to bite — trial
  expiry or cancellation — was the moment seats, AI agents and channels became unlimited for a shop
  that is not paying.
- **Files:** `backend/app/modules/billing/services/entitlements.py`,
  `backend/app/modules/billing/services/subscriptions.py`,
  `backend/tests/test_entitlements.py`.
- **Tests + real result:** **red first** — the new cases failed on the pre-fix code (a lapsed
  subscription still reported unlimited seats/channels), **green after**:
  `tests/test_entitlements.py` → **22 passed**. Neighbours → **48 passed**.
- **Side effects:** a shop whose trial has expired is now held to the free plan's seats/agents/
  channels on the next check; a shop with no subscription row is unaffected. No schema change, no
  data migration.
- **Status:** FIXED (commit `ad15d9c`).

## F-C-209 | The authority was called from inside a transaction that could still roll back
- **Fix:** `issue_einvoice` gained `defer_transmission` and the one production caller
  (`pos/eta_adapter.issue_for_receipt`, which runs inside the sale's own transaction and its
  savepoint) passes `defer_transmission=True`. With it, the receipt is signed and stored in state
  `signed` **as part of the caller's transaction**, so the ICV advance, the `last_pih` chain and the
  document row commit or roll back as **one unit**, and **nothing is POSTed to the authority**.
  Delivery was already durable and already retries exactly that state:
  `einvoice.eta_deliver` (scheduler worker, every 1 minute, `scheduler_worker.py:103`) →
  `deliver_device`, whose open set is `_OPEN_STORED = ("signed", "failed", "rejected")`.
  So a rolled-back sale now means the authority never saw the number at all — no duplicate at the
  authority and no gap in the local chain — while a committed sale is transmitted within a minute
  even if the process dies in between. The default stays inline (`False`) for providers with no
  delivery path, so no existing status contract changes.
  Rejected alternative (recorded): a separate autonomous/outbox transaction. It is the fuller
  pattern the finding recommends, but it requires an injectable session factory and rewrites the
  mocked-session unit tests; deferral reaches the same guarantee at the only production call site
  with no session-topology change. If a second provider ever gets a real `submit` *and* no delivery
  worker, that autonomous-transaction variant is the next step.
- **Files:** `backend/app/modules/einvoice/service.py`,
  `backend/app/modules/pos/eta_adapter.py`,
  `backend/tests/test_einvoice_deferred_transmission.py` (new).
- **Tests + real result:** red first — `TypeError: EInvoiceService.issue_einvoice() got an
  unexpected keyword argument 'defer_transmission'` (verified by stashing the service change and
  re-running). Green after: the new file **2 passed**.
  `test_a_rolled_back_sale_never_reaches_the_authority` issues inside `db.begin_nested()` with a
  counting ETA provider, asserts `spy.submits == 0` while the savepoint is open, rolls the
  savepoint back, asserts no document row and `device.icv_counter == 0`, then issues again and gets
  **ICV 1** (not a duplicate) with exactly one submit.
  `test_a_deferred_receipt_is_stored_in_a_state_the_delivery_worker_retries` asserts both deferred
  documents land in `_OPEN_STORED`, chain (`second.pih == first.invoice_hash`), ICVs `(1, 2)` and
  `device.icv_counter == 2`.
  Neighbours: `test_einvoice_core`, `test_einvoice_pos_integration`, `test_einvoice_tracking`,
  `test_eta_db_layer`, `test_eta_pos_adapter`, `test_eta_cashier_wiring` → **117 passed** (58 s).
  `ruff check` + `ruff format --check` clean on all three files.
- **Side effects:** an ETA e-receipt is no longer reported as `reported`/`cleared` at the instant of
  the sale — it is `signed` until the delivery job runs (≤1 minute), which is the honest state and
  the same state a receipt without credentials already had. `HookResult(True)` now means "issued
  and queued". Anything reading the document synchronously right after a sale must accept
  `signed`; the delivery worker is the only consumer and it already does.
- **Status:** FIXED (commit `9cdc9e7`). Residual (not fixed, out of this finding's scope): the
  device row lock is still held across the caller's transaction (F-C-210) — deferring the POST
  removes the 30 s HTTP wait from the critical section but not the lock itself.

## F-F-001..004 | Four settings screens called API paths no router registers
- **Fix:** the automation screen now calls `/workflows` (router prefix), apparel calls
  `/apparel/options` (mounted there, not under `/catalog`), categories calls `/categories`, and team
  access lists branches through `/hierarchy/workspaces/{id}/locations` instead of a flat
  `/hierarchy/locations` that has no route. Each of the four 404'd the whole panel.
- **Files:** `frontend/src/components/settings/AutomationPanels.jsx`,
  `frontend/src/components/settings/ApparelOptionsPanel.jsx`,
  `frontend/src/components/settings/CategoriesPanel.jsx`,
  `frontend/src/pages/settings/SettingsSection.jsx`,
  `frontend/src/pages/settings/team/TeamAccessSection.jsx`,
  `frontend/src/lib/backendApiPaths.guard.test.js` (new).
- **Tests + real result:** the new guard test reads each panel's source and pins the correct string
  (and forbids the old one): `npx vitest run src/lib/backendApiPaths.guard.test.js` → **6 passed**.
  Neighbours: `src/pages/settings/SettingsSection.test.jsx` + all of `src/components/settings` →
  **22 files, 188 passed**.
- **Side effects:** none; string and URL-shape changes only. The team screen now needs the workspace
  list before it can list branches, which is one extra request on that tab.
- **Status:** FIXED (commit `e4eaf31`, branch `audit/frontend-fixes`).

## F-F-010 | A failed settings load spun forever (error branch unreachable)
- **Fix:** `ShopPolicySettings` tested `isLoading || !draft` before `loadError`, and a failed query
  never sets a draft, so the error branch could never run. The failure is now tested first, matching
  the order `TaxSettings` already had.
- **Files:** `frontend/src/cashier/components/settings/ShopPolicySettings.jsx`.
- **Tests + real result:** guard test case "a failed settings load is an error, not a spinner" →
  passed (part of the 6). Settings component suite → 188 passed.
- **Side effects:** none.
- **Status:** FIXED (commit `7fffce7`).

## F-F-012 | Void-expense was gated on the wrong permission
- **Fix:** the cashier gated both posting and voiding an expense on `orders:write`, but
  `expenses/router.py` requires `inventory:write` for void. Void now reads `INVENTORY_WRITE`, so the
  dialog opens for staff who can actually void and is hidden from staff the server would refuse.
- **Files:** `frontend/src/cashier/routes/_authed/expenses.jsx`.
- **Tests + real result:** lint-level change covered by the settings suite run above (188 passed);
  no cashier-specific unit test exists for this button (noted as a test gap).
- **Side effects:** a staff member with `inventory:write` but not `orders:write` can now void an
  expense from the cashier, which is what the server already allowed.
- **Status:** FIXED (commit `7fffce7`).

## F-C-3xx (authz) | Neighbour verification of the two product fixes
- **What this closes:** the `audit/authz-fixes` branch was left with its product fixes committed but
  never regression-tested against neighbours.
- **Tests + real result (executed on `sales_2`):** `tests/test_customer_accounts.py` →
  **20 passed**; `tests/test_pricing_engine.py` + `tests/test_customer_accounts_gate_wiring.py` →
  **20 passed**. Both fixes hold and break nothing around them.
- **Still open on this task:** the full `tests/test_authz_tenant_isolation_api.py` file did not
  finish inside a 300 s slice on this single-CPU box; the per-group runs that did finish are in
  `phase3_roles_tenancy.md`. Routers still without an executed isolation row: catalog, orders, pos,
  customers, conversations, settings, financial, analytics beyond retention.

## F-B-208 | Orders were "written with customer_id NULL" — the writer and the schema never moved, the fixture did
- **Which side moved (from git log + DDL):** neither. The repository's history starts at `5a22786`
  (one squashed import, 61 commits, so there is no earlier state to compare against), and that
  import's first schema migration `0b79f7470c1a_stage1_full_schema_63_tables` already declares
  `sa.Column("customer_id", sa.UUID(), nullable=False)` on `orders`. The model agrees
  (`orders/models.py:41`, `Mapped[uuid.UUID]`, no `nullable=True`). Both writers honour it:
  `OrderService.create_order(session, tenant_id, customer_id: UUID, …)` takes the id as a required
  positional and refuses an unknown customer via `CustomerService.get` (it is the only insert path —
  `_insert_order` is its private helper), and the POS never reaches it without a customer:
  `PosService._resolve_customer` (pos/service.py:1737) returns the caller's id, the till/profile
  default, or the tenant's shared walk-in customer «زبون نقدي», creating that row if absent.
  So the finding's second hypothesis ("the column was made NOT NULL without a default → make it
  nullable again") is wrong and was **not** implemented.
- **Root cause (two defects in the fixture, which is why the error looked like a product bug):**
  1. `tests/assistant/test_empty_window_reports_the_record.py` built a bare `Order(…)` with no
     `customer_id` — a row no production path can produce;
  2. it imported only `app.modules.orders.models`, so the `customers` table was never registered in
     the metadata and the FK could not resolve at all. The recorded symptom was the *second* error
     (`NoReferencedTableError: … could not find table 'customers'`); the `NotNullViolationError` in
     the Phase 1 baseline appears as soon as the customers models are imported (both reproduced,
     see below).
- **Fix:** a `_walk_in()` helper resolves a real walk-in customer through
  `CustomerService.get_or_create_by_identity(db, tid, "walkin", …)` — the same service the POS and
  the channel gateway use — and every order in the file carries it. New test
  `test_the_orders_table_refuses_an_order_with_no_customer` pins the invariant (a `customer_id=None`
  insert must raise `IntegrityError` matching `customer_id`) so the column cannot be made nullable
  to "fix" a fixture, and its docstring records why.
- **Files:** `backend/tests/assistant/test_empty_window_reports_the_record.py` (only).
- **Tests + real result:** **red first**, twice, on the unmodified file: (a) `3 failed, 1 passed`
  with `NoReferencedTableError … could not find table 'customers'`; (b) with only the customers
  import added (NULL still passed in) `3 failed, 1 passed` with
  `asyncpg.exceptions.NotNullViolationError: null value in column "customer_id" of relation
  "orders"`. **Green after:** the file → **5 passed** (1.38s). Neighbours:
  `tests/assistant/test_shop_branches_view.py` → **3 passed**; `test_empty_window_note.py` +
  `test_shop_drawer_view.py` + `test_shop_season_read.py` → **15 passed** (12.45s).
- **Side effects:** none on product code — no schema change, no migration, no writer change. The
  test now depends on the customers module being importable from `tests/assistant`, which it is.
- **Status:** FIXED (commit `c3d10b2`). Classified as a **stale/broken test fixture**, not a product
  bug: the finding's severity (P1 "lost sale") does not hold, because no production writer can omit
  the customer.

## F-M-301 | Data-subject erasure left the name, phone, email, handle and addresses in place
- **Fix:** step 1 of `propagate_customer_deletion` no longer only tombstones the row. It overwrites
  the direct identifiers (`name='[deleted]'`, `phone=NULL`, `email=NULL`, `extra={}`) and deletes the
  child rows that describe the subject — `customer_identities` (the WhatsApp/Instagram handle),
  `addresses`, `notes` — plus the `orders.shipping_address` copies. Each store reports its own
  row count in `report["steps"]` so the audited answer to the merchant names what was destroyed.
  `id` and the tombstone columns survive for referential history; nothing that names the subject
  does. `customers.search_ts` is a GENERATED column over name/email/phone, so it is rewritten by the
  same UPDATE.
- **Files:** `backend/app/modules/privacy/service.py`, `backend/tests/test_privacy_erasure.py`,
  `backend/tests/test_erasure_media_release.py` (its statement whitelist gained the new statements —
  the fake is a fail-on-unexpected guard, so the chain legitimately grew).
- **Tests + real result:** **red first** — new test seeds name/phone/email/handle/address/note and
  fails on `assert 'Nour Hassan' == '[deleted]'` (1 failed, 2 passed). **Green after:** the file →
  3 passed. Neighbours: `test_erasure_media_release.py` + `test_event_aggregate_version.py` +
  `test_privacy_erasure.py` → 11 passed; `test_customers_service.py` + `test_customer_identity_resolution.py`
  + `test_privacy_erasure.py` → 38 passed; `test_module_routers.py` → 14 passed.
- **Side effects:** a deleted customer's name becomes `[deleted]` in every historical order/receipt
  view (intended: that is the identifier). `notes` rows are removed, not redacted — they are
  free-text written about the person. Deleting `customer_identities` means a later inbound message
  from the same handle creates a NEW customer row rather than resurrecting the erased one (the
  behaviour the PII map's "cascade on customer delete" already promised).
- **Status:** FIXED (commit `d80c550`). Not covered here: `customer_events` payloads and marketing
  recipient rows (finding F-M-305, P2, still open).

## F-B-207 | "repository.py has no attribute execute" was a session-less tenant context
- **Root cause (from the commit and the re-run):** not a repository bug. A DB-free test built a
  tenant context with `session=None`; the `retail.core` product gate's `gather_facts` dereferenced it
  on its first query, so the AttributeError surfaced inside `applications/repository.py` and Phase 1
  filed it there twice.
- **Fix:** `workspace_gate` raises a named `RuntimeError` naming the missing session before
  `gather_facts`. `tests/test_orders_gate_wiring.py` (new) pins the gate's shape so the idempotency
  suite's dependency override cannot hide a route that lost its gate.
- **Files:** `backend/app/modules/applications/dependencies.py`, `backend/tests/test_order_idempotency.py`,
  `backend/tests/test_orders_gate_wiring.py`.
- **Tests + real result (executed this session):** `tests/test_order_idempotency.py` +
  `tests/test_orders_gate_wiring.py` → 39 passed together with F-B-202/F-B-006's files.
- **Side effects:** none in production — `get_tenant_ctx` always passes the request session; this is
  fail-fast on broken wiring.
- **Status:** FIXED (commit `7c0acdd`). Severity downgraded: the P1 "orders cannot be created" did
  not hold.

## F-B-202 | The assistant scope guard's test pinned dialect copy the product no longer uses
- **Root cause:** the assistant was deliberately moved to MSA (`8c5057f`); a stale copy of the scope
  guard test still asserted the Egyptian phrases `مش من شغلي` / `مش بقدر`. The refusal behaviour was
  correct in all 12 cases; only the wording moved.
- **Fix:** the test asserts the promise the reply makes (`أرقام متجرك`) and that it ends in a
  question, so copy can change without the behaviour check failing for the wrong reason.
- **Files:** `backend/tests/assistant/test_scope_guard.py`.
- **Tests + real result (executed this session):** `tests/assistant/test_scope_guard.py` → part of
  39 passed (with F-B-207's and F-B-006's files).
- **Side effects:** none — test-only.
- **Status:** FIXED (commit `d96c294`). Classified stale test, not a product regression.

## F-B-006 | Invitation and security-notice queue functions were never granted to the app role
- **Root cause:** the invitation-claim and security-notice migrations create and grant their
  maintenance functions only inside `IF EXISTS (pg_roles 'sales_app')`, which is false in the real
  order (alembic upgrade head, then provision.py creates the role). `provision.py`'s
  `FUNCTION_EXECUTE_GRANTS` is the documented convergence list and was not extended, so every
  invitation send and security-notice drain would fail at runtime with "permission denied for
  function".
- **Fix:** the five delivery-queue functions added to `FUNCTION_EXECUTE_GRANTS`; the guard test's
  signature matcher normalises all whitespace (one migration wraps a long signature across lines).
- **Files:** `backend/scripts/provision.py`, `backend/tests/test_app_role_function_grants.py`.
- **Tests + real result (executed this session):** `tests/test_app_role_function_grants.py` → part of
  39 passed.
- **Side effects:** provision.py is idempotent; re-running it on an existing environment only adds
  the missing grants.
- **Status:** FIXED (commit `1d2534b`). Touches grants on delivery-queue functions only; no auth,
  security or email code changed.

## F-C-213 / F-C-214 | Rows verified present (written earlier this phase)
- Both already have full rows above (`## F-C-213`, `## F-C-214`); re-checked against `git log`:
  `5534486` (F-C-213) and `ad15d9c` (F-C-214) are the commits those rows describe. No change.

## F-C-209 (residual) | The inline-submit path is now pinned shut for production callers
- **What was still open after `9cdc9e7`:** the transaction defect was fixed by moving the authority
  POST behind `defer_transmission=True`, and the only production caller
  (`pos/eta_adapter.py:501-508`) passes it. But the keyword still defaults to `False` (nine test
  modules exercise the inline submit directly), so a future caller that forgets it restores the
  exact duplicate-ICV/gap defect: authority accepted ICV 41, caller rolls back, next sale re-derives
  ICV 41.
- **Fix:** a caller pin. `tests/test_einvoice_deferred_transmission.py::test_every_production_caller_defers_transmission`
  walks `app/` with `ast`, finds every `issue_einvoice` call and fails naming the `file:line` of any
  that does not pass `defer_transmission=True` (and asserts the pin is not vacuous).
- **Files:** `backend/tests/test_einvoice_deferred_transmission.py`.
- **Tests + real result:** **red first** — deleting the keyword from `eta_adapter.py` makes the test
  fail with `['app/modules/pos/eta_adapter.py:501']` (1 failed, 2 passed); restored → file 3 passed.
- **Side effects:** none at runtime. A future caller that genuinely wants inline submit in tests is
  unaffected (only `app/` is scanned).
- **Status:** FIXED for the reachable risk (commit `03bedd4`). **BLOCKED (product decision):** making
  the *safe* path the default (`defer_transmission: bool = True`) requires rewriting nine test
  modules that assert the inline submit and deciding whether inline submit should exist at all; that
  is an API-contract choice, not a local fix. Current state: no production path contacts the
  authority inside a rollback-able transaction, and the pin keeps it that way.

## F-C-232 | Import validation runs the whole file in one request and one transaction — BLOCKED on owner decision
- **Why not fixed here:** every safe fix changes the public contract of
  `POST /imports/sessions/{id}/validate` (sync 200 with counters → 202 + job), and the product has
  to say which contract it promises and what file size it supports. A "bounded" local patch that
  silently truncates validation would mark a partially-validated file `validated` — a worse defect
  than the timeout. Not attempted.
- **Options and cost:**
  1. **Queue it (recommended).** Move validation into a job like `import.run` (BATCH_LIMIT rows per
     run, commit per batch, progress in `stats`), endpoint becomes "queue validation" → 202. Needs:
     new worker task + state `validating`, idempotent re-queue, frontend polling change. ~1 day.
     Removes the 504 and the duplicate-validation-on-retry; keeps memory bounded.
  2. **Chunk with a cursor.** Keep the endpoint sync but validate N rows per call, return
     `{validated: n, remaining: m}`, caller loops. Smaller backend change, but every client must
     loop and a partial loop leaves rows unvalidated.
  3. **Cap the input.** Reject validation of files above a stated row limit (e.g. 5 000) with a
     clear 422. Cheapest and honest, but caps the feature and needs the limit published in the UI.
- **Impact if left:** a 100k-row import holds one transaction for minutes behind a proxy timeout;
  the client sees 504 while the server keeps working, a retry starts a second identical validation
  because the first never committed, and memory is O(rows).
- **Status:** BLOCKED (owner decision on contract + supported file size). Finding stays P1.

## F-C-100 / F-C-101 | Price lists and discount rules never reach a sale — BLOCKED on owner decision (money)
- **What is broken:** `PricingService.resolve()` (price lists) and `PricingService.quote()`
  (discount rules, offers, promo codes, `pricing.max_order_discount_pct`) have no caller. The till
  and `POST /orders` price from `ProductVariant.price` + `product_prices` tiers
  (`pos/service.py:859`, `orders/service.py:622`) and apply only the cashier's typed discount clamped
  by `profile.max_discount_pct`. So a merchant configures a wholesale/seasonal list or an auto-apply
  offer, sees it saved, and every invoice charges the base price. `price_lists`,
  `price_list_items`, `discount_rules` and the `pricing.*` settings are dead weight (F-M-300b: the 7
  `pricing.*` keys persist and authorize but never reach a total).
- **Why this is an owner decision, not a local fix:** wiring it changes what customers are CHARGED
  on every sale. It also drags in two coupled defects that must be fixed in the same change or the
  wiring makes things worse: **F-C-103** (`_best_item` ignores `PriceList.currency`, so a USD list
  could price an EGP sale — 2 orders of magnitude) and **F-C-102** (the live path ignores
  `pricing.quantity_tiers_enabled` and `pricing.round_prices_to`). And it changes the meaning of
  `profile.max_discount_pct`: two discount ceilings that can disagree would become three.
- **Options and money impact** (illustrative, for a shop doing EGP 100 000/month):
  1. **Wire price lists first, offers second.** Route POS + order line pricing through a batched
     `resolve()` with the currency predicate, then apply `quote()` once per basket with the profile
     ceiling as an additional clamp. Correct end state; ~2-3 days incl. regression. Money effect of
     NOT doing it today: a 15 %-cheaper wholesale list on 20 % of revenue undercharges
     EGP 3 000/month (EGP 36 000/year); a 10 % offer on 20 % of revenue overcharges customers
     EGP 2 000/month and is a consumer-protection exposure where the promo is advertised.
  2. **Remove the feature instead.** Delete the price-list/offer screens, routes and settings so the
     UI stops promising what the till ignores. Cheapest honest option (~0.5 day), no money risk, but
     loses a feature merchants may already have configured (their saved lists become unreadable).
  3. **Ship behind a setting, default off.** Wire `resolve()` only when
     `pricing.price_lists_enabled` is on and a list matches; keeps today's behaviour for everyone
     else. Lowest blast radius, but leaves two pricing paths to keep in sync.
- **Recommendation:** option 2 if no live tenant uses price lists (check `price_list_items` count per
  tenant before deciding); otherwise option 1 phased, with F-C-103 and F-C-102 in the first commit.
- **Status:** BLOCKED (owner decision; no code changed — instructed not to code this).

## F-F-001..004 (item 5) | Already committed on `audit/frontend-fixes`; branch state re-verified
- Re-checked `wt_frontend` at this run: `e4eaf31` ("four screens call the paths the routers actually
  register") and `7fffce7` (F-F-010/F-F-012) are on `audit/frontend-fixes`, and the executed vitest
  evidence is in the row above (`backendApiPaths.guard.test.js` 6 passed; settings neighbours 188
  passed across 22 files). Nothing left to code for the four route mismatches; no new vitest run was
  needed this session (no file touched).
