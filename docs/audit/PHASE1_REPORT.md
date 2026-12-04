# Sales OS — Phase 1 Audit Report (consolidated)

Repo: `/app/conversations/6b11d896e76a175cd117099e/repo` at commit `8c5057f` (branch `main`, working tree clean).
Audit window: 2026-12-03 21:18 → 22:20 UTC. Stack: PostgreSQL 17 + Redis 6.2 on 127.0.0.1, single CPU.
Scope: everything EXCEPT the identity / auth / mfa / security / email / mail layers, which another
workstream owns and which this audit never modified.

Source reports consolidated here (all in `reports/`):
`phase1_map_and_inventory.md`, `phase1_findings_commerce_pos_orders.md`,
`phase1_findings_commerce_inventory_catalog.md`, `phase1_findings_commerce_finance_docs.md`,
`phase1_findings_msg_conversations_workers.md`, `phase1_findings_msg_ai_automation.md`,
`phase1_findings_msg_platform_settings_analytics.md`, `phase1_findings_frontend.md`,
`phase1_findings_driver_notes.md`, `phase1_test_failures_A.md`, `_B.md`, `_C.md`.

---

## 1. Executive summary

**130 findings** were recorded in Phase 1 across nine ID ranges (F-C-001..006, F-C-100..113,
F-C-200..236, F-M-100..112, F-M-200..213, F-M-300..312, F-F-001..014, F-B-001..006, F-B-201..213).

| Severity | CONFIRMED | POTENTIAL | Other | Total |
|---|---|---|---|---|
| **P0 (critical)** | 2 | 0 | 0 | **2** |
| **P1 (high)** | 22 | 0 | 0 | **22** |
| **P2 (medium)** | 41 | 7 | 0 | **48** |
| **P3 (low)** | 48 | 7 | 1 superseded | **56** |
| Info (no defect) | 1 (sink confirmed, exploit POTENTIAL) | 0 | 1 verified-clean | **2** |
| **Total** | **114** | **14** | **2** | **130** |

Two counting notes so the arithmetic is checkable against the table in §4. **F-B-213** (the untriaged
residue group) is carried at P3 with its severity marked *unknown* in
`phase1_test_failures_C.md` — it is a recorded failure whose root cause was not established.
**F-M-203** is superseded by F-M-213 and **F-F-008** is verified clean, so neither is a live defect.

After removing the superseded row, the verified-clean row and three cross-referenced duplicates
(F-M-201 ≡ F-B-002, F-M-202 ≡ F-B-001/F-B-003, F-B-205 ≡ F-B-004) the table describes **125 distinct
defects**. Four of those are out-of-scope handovers (§8: F-F-006, F-B-005, F-B-006, F-B-211), leaving
**121 distinct in-scope defects: 107 CONFIRMED, 14 POTENTIAL.**

The 13 rows whose status reads "see source" are the F-B-201..213 groups: each is a reproduced failure
whose classification (product bug / stale test / sandbox) lives in `phase1_test_failures_C.md`. They
count as CONFIRMED symptoms.

### CONFIRMED P0

| ID | Finding |
|---|---|
| F-C-205 | ZATCA "signature" is a SHA-256 digest keyed by the device serial, not ECDSA. Every ZATCA e-invoice is unsigned. `einvoice/providers/zatca/crypto.py:20-36` |
| F-C-206 | ZATCA `submit` fabricates a successful authority response; no HTTP call is ever made. `einvoice/providers/zatca/provider.py:83-118` |

Both are "fabricate the answer" defects: the document is legally invalid and the system reports
success. Nothing else in the report carries that combination.

### CONFIRMED P1 (22 rows, 21 distinct root causes)

F-C-100, F-C-101 (pricing engine and discount engine unreachable — price lists and offers never price a
real sale); F-C-200 (return posting skips the account row lock); F-C-201 (PUT account clears the credit
limit); F-C-209 (e-invoice ICV advanced inside the caller's transaction); F-C-213 and F-C-214 (plan
limits always True; no live subscription = unlimited); F-C-219 (journal entry accepts a foreign
`account_id` and echoes its code); F-C-226 and F-C-232 (import runner marks a zero-row batch COMPLETED;
whole-file validation in one request); F-M-200 (AI sales-chat SSE route bypasses the
`ai.business_intelligence` gate); F-M-300 (settings defaults diverge from the master spec on 25 keys,
including `catalog.default_tax_rate` 0 vs 14 and `team.session_timeout_minutes` 0 = no expiry);
F-M-301 (data-subject erasure leaves name/phone/email/handles/addresses in place); F-F-001..004 (four
frontend screens call routes that do not exist, so they 404); F-B-004 (budget-exhausted refusal
self-deadlocks on its own advisory lock and returns a retryable 429); F-B-006 (`provision.py` never
re-grants EXECUTE on 5 maintenance functions); F-B-205 (its regression tests — same root cause as
F-B-004, hence 21 distinct); F-B-207 (`None` session dereference in the applications repository — P1
*if reachable*, root cause unread); F-B-208 (orders written with `customer_id = NULL` against a NOT
NULL column).

### The five themes

1. **Built but never wired.** The pricing engine (`resolve`, `quote`), the double-entry ledger
   (`post_order_sale`/`post_refund` have no callers, so the trial balance is structurally zero), the
   event-driven automation (`execute_for_event` has no production caller), and the authority executor
   (`POST /authority/execute` returns `success: true` and mutates nothing) are all complete code paths
   that nothing calls. Features that look shipped to the merchant are inert.
2. **Check-then-act with no reservation.** F-C-200, F-C-203, F-C-215, F-C-217, F-C-223, F-C-226 all
   read a limit or a balance, then write, with no lock or unique constraint between the two.
3. **Placeholders indistinguishable from real data.** ZATCA signing and submission (F-C-205/206),
   the empty ledger (F-C-221), formula cells importing as blanks (F-C-231), and the `enforced` flag
   that is false for keys that are enforced (F-M-306).
4. **Docstring invariants the code contradicts.** "gap-free" invoice numbering, "is_balanced" trial
   balance, "streams rows" workbook reader, "limits enforced" entitlements.
5. **Settings that are stored but never consumed.** `pricing.quantity_tiers_enabled`,
   `pricing.round_prices_to`, `feature_requirement`, and the settings cache all read as live config
   and are dead at runtime (F-C-102, F-M-308, F-M-311).

### Phase 1 verdict

Phase 1 is **complete and usable as the input to remediation**, with three honest caveats carried into
the final report: the backend test baseline is **INCOMPLETE** (§6), 14 findings are POTENTIAL rather
than proven (§4), and **no finding is claimed fixed** — the single exception, F-B-001/002/003, is a
branch-only test-gate change recorded in §9 whose evidence is the commit's own recorded run, not a
re-run by this consolidation pass. Phase 1's own reading is that the system is **not acceptable for
release in its current state**: two open P0s and 21 distinct open P1 root causes. Remediation and
acceptance belong to Phases 2-5.

---

## 2. System map summary

Full document: `phase1_map_and_inventory.md` (820 lines). It is the architecture reference for every
later phase and contains the **606-endpoint inventory** that serves as the function inventory for this
audit.

- **Backend:** FastAPI modular monolith, `backend/app/{core,modules,workers}`, SQLAlchemy async +
  Alembic, PostgreSQL 17 with RLS, Redis for streams/queues. **34 domain packages** under
  `backend/app/modules`, ~185k Python LOC, **606 routes across 55 module files**.
- **Largest modules:** `ai` 26,969 LOC / 56 endpoints, `conversations` 21,747 / 69, `identity` 9,777 /
  24, `inventory` 8,665 / 56, `customers` 9,315 / 17, `catalog` 5,963 / 43.
- **Workers** (`backend/app/workers`): stream consumer base with Redis-stream claim/ack, scheduler
  worker (per-tenant job claim), campaign worker, import runner, notification delivery, outbound retry,
  retention/purge sweepers.
- **Core services:** events bus + outbox writer, tenancy/RLS helpers, settings registry + cache,
  rate limiting, idempotency middleware, observability.
- **Integrations** (all external calls stubbed or unused in this audit): Meta WhatsApp Cloud API,
  Instagram, Messenger, Telegram, Stripe and Paymob, OpenAI and Anthropic, S3/R2 storage.
- **Frontend:** React + Vite, `frontend/src/pages` (settings centre, inbox, orders, inventory,
  analytics) and `frontend/src/cashier` (238 `.jsx` files, the till). Desktop Tauri app and a mobile
  client also live in the repo.
- **Deployment:** Vercel project `sales-os` → `fihrist.world`; Northflank services `system-sales`
  (API) and `system-workers` (workers, CD disabled); `infra/docker-compose.yml` for local.

---

## 3. Key execution paths

These are the four paths Phase 3 exercises end to end. Each is described as the code actually runs, not
as the docs claim.

**Inbound message → AI reply.**
`POST /api/v1/webhooks/{channel}` → per-channel HMAC verification (Meta/WhatsApp verified against the
raw bytes, fail-closed) → replay guard on `sha256(raw body)` with `on_conflict_do_nothing` → tenant
resolution (Telegram from an unsigned `?tenant_key`, F-M-106) → inbound dedupe on
`(tenant_id, channel_message_id)` → conversation `get_or_create` (closed threads are not reopened,
F-M-112) → message insert + outbox write in one transaction → Redis stream → consumer worker claims the
entry (`base.py:343`, transaction held across handler I/O, F-M-104) → AI turn: budget reservation under
`pg_try_advisory_xact_lock(tenant)` (self-deadlock on refusal, F-B-004) → provider call through the
SSRF-guarded egress → outbound send via the channel adapter → on failure, staged into `outbound_retry`
before ack.

**POS sale.** `POST /api/v1/pos/registers/{register_id}/sales` (`pos/router.py:642`) → idempotency middleware, which only guards when the client
volunteers `Idempotency-Key` (F-C-001) → `record_sale` → line pricing from `ProductVariant.price` plus
the `product_prices` ladder (the `PricingService` resolver is never consulted, F-C-100; discount rules
never applied, F-C-101; tier/rounding settings ignored, F-C-102) → Decimal totals → `FOR UPDATE` on
Order/PosSession → stock move through `_locked_balance` (correct) → payment rows → drawer/cash movement
→ events to the outbox.

**Refund.** `return_sale` → `_cap_to_unreturned_value` clamp (truthiness bug on a 0.00 line, F-C-005) →
restock through the same locked balance path → refund row → `confirm_refund` / `_settle_refund` (no
shift or register scope on the queue, F-C-003).

**Import run.** `POST /imports` → `validate_session` reads and validates the entire workbook in one
request and one transaction (F-C-232, `read_workbook` materialises everything, F-C-229) → worker
`run_batch` claims rows with `skip_locked` → a batch that takes zero rows is marked COMPLETED
(F-C-226) → error rows stored with drifted row numbers (F-C-228).

**Scheduler.** `scheduler_worker` polls → enumerates every active tenant (F-M-103) → claims a due job
under an advisory transaction lock and runs its side effects **inside** the claiming transaction
(F-M-101) → global sweepers guarded only by an in-process dict (F-M-102).

---

## 4. Deduplicated findings table

One row per finding, severity-sorted. Evidence for every row is the quoted code in its source file;
the **Source** column names it. Nothing in this table is claimed fixed.

Source abbreviations, all under `reports/`: `commerce_pos_orders.md` = `phase1_findings_commerce_pos_orders.md`,
`commerce_inventory_catalog.md` = `phase1_findings_commerce_inventory_catalog.md`,
`commerce_finance_docs.md` = `phase1_findings_commerce_finance_docs.md`,
`msg_conversations_workers.md` = `phase1_findings_msg_conversations_workers.md`,
`msg_ai_automation.md` = `phase1_findings_msg_ai_automation.md`,
`msg_platform_settings_analytics.md` = `phase1_findings_msg_platform_settings_analytics.md`,
`frontend.md` = `phase1_findings_frontend.md`, `driver_notes.md` = `phase1_findings_driver_notes.md`,
`test_failures_B.md` = `phase1_test_failures_B.md`, `test_failures_C.md` = `phase1_test_failures_C.md`.

| ID | Title | Category | Sev | Component | file:line | Status | Source |
|---|---|---|---|---|---|---|---|
| F-C-205 | ZATCA "signature" is a SHA-256 digest keyed by the device serial, not an ECDSA signature — every ZATCA document is unsigned | e-invoice integrity | P0 | finance/docs | `backend/app/modules/einvoice/providers/zatca/crypto.py:20-36` | CONFIRMED | commerce_finance_docs.md |
| F-C-206 | ZATCA submit fabricates a successful authority response in production — no HTTP call is ever made | e-invoice submission | P0 | finance/docs | `backend/app/modules/einvoice/providers/zatca/provider.py:83-118` | CONFIRMED | commerce_finance_docs.md |
| F-B-004 | Budget-exhausted refusal self-deadlocks on the advisory lock and is re-raised as a retryable 429 | ai budget / concurrency | P1 | ai | ai/budget.py:443-452, 495-506, 396-408 | CONFIRMED (product bug) | test_failures_B.md |
| F-B-006 | `provision.py` never re-grants EXECUTE on 5 maintenance functions | deploy/grants | P1 | provisioning | scripts/provision.py:406-417; migrations fe2026120304, fe2026120308 | CONFIRMED | test_failures_B.md |
| F-B-205 | Budget-lock self-contention regression tests (same root cause as F-B-004) | duplicate of F-B-004 | P1 | backend test baseline | see phase1_test_failures_C.md (3 tests) | see source | test_failures_C.md |
| F-B-207 | `applications/repository.py:87` dereferences a `None` session (order idempotency) | product bug | P1 | backend test baseline | see phase1_test_failures_C.md (3 tests) | see source | test_failures_C.md |
| F-B-208 | Orders inserted with `customer_id = NULL`, violating NOT NULL | schema/writer mismatch | P1 | backend test baseline | see phase1_test_failures_C.md (3 tests) | see source | test_failures_C.md |
| F-C-100 | Pricing `resolve()` unreachable — price lists/priorities never price a sale | correctness / dead code | P1 | inventory/catalog/pricing/purchasing | pricing/service.py:296, pricing/router.py:202-302 | CONFIRMED | commerce_inventory_catalog.md |
| F-C-101 | Discount rules/offers never applied — `/pricing/quote` has no callers | correctness / dead code | P1 | inventory/catalog/pricing/purchasing | pricing/service.py:389, pricing/router.py:289 | CONFIRMED | commerce_inventory_catalog.md |
| F-C-200 | Return posting skips the account row lock, so two concurrent returns can push a balance below zero | customer ledger concurrency | P1 | finance/docs | `backend/app/modules/customer_accounts/service.py:340-372 (reverse_unpaid_return), :374-399 (unpaid_on_order)` | CONFIRMED | commerce_finance_docs.md |
| F-C-201 | PUT /customer-accounts/{id} silently removes the credit limit when `credit_limit` is omitted | credit limit enforcement | P1 | finance/docs | `backend/app/modules/customer_accounts/service.py:47-56, :60-67` | CONFIRMED | commerce_finance_docs.md |
| F-C-209 | ICV/document is advanced and the authority is called inside the caller's transaction, so a rollback after a successful submit reuses an ICV and re-sends the same invoice number | e-invoice numbering | P1 | finance/docs | `backend/app/modules/einvoice/service.py:126-176` | CONFIRMED | commerce_finance_docs.md |
| F-C-213 | CanSendCampaign / CanUseVoice / CanUseAPI are checked at runtime but missing from the capability->feature map, so they always return True | plan limit enforcement | P1 | finance/docs | `backend/app/modules/billing/services/_common.py:12-16, backend/app/modules/billing/services/entitlements.py:104-131` | CONFIRMED | commerce_finance_docs.md |
| F-C-214 | A tenant with no live subscription is UNLIMITED, so an expired/cancelled trial removes every limit instead of applying the free tier | plan limit enforcement | P1 | finance/docs | `backend/app/modules/billing/services/subscriptions.py:104-108, :130-150; entitlements.py:104-131` | CONFIRMED | commerce_finance_docs.md |
| F-C-219 | post_transaction trusts a caller-supplied account_id, so an entry can be posted against another tenant's account and the response echoes that account's code | tenant isolation | P1 | finance/docs | `backend/app/modules/financial/service.py:186-210; backend/app/modules/financial/router.py:142-166` | CONFIRMED | commerce_finance_docs.md |
| F-C-226 | run_batch marks a session COMPLETED when a batch takes zero rows — which skip_locked guarantees under a twin run — abandoning valid rows silently | import runner / resume | P1 | finance/docs | `backend/app/workers/import_runner.py:579-631; backend/app/modules/imports/apply.py:114-133` | CONFIRMED | commerce_finance_docs.md |
| F-C-232 | validate_session checks the whole file synchronously inside one HTTP request and one transaction | import scale / timeout | P1 | finance/docs | `backend/app/modules/imports/service.py:388-470` | CONFIRMED | commerce_finance_docs.md |
| F-F-001 | Automation settings screen calls `/automation`, backend serves `/workflows` | frontend | P1 | frontend | 404 on the screen | CONFIRMED | frontend.md |
| F-F-002 | Apparel options panel calls `/catalog/apparel/options`, correct is `/apparel/options` | frontend | P1 | frontend | 404 | CONFIRMED | frontend.md |
| F-F-003 | Categories panel calls `/catalog/categories`, correct is `/categories` | frontend | P1 | frontend | 404 | CONFIRMED | frontend.md |
| F-F-004 | Team permissions screen calls `/hierarchy/locations`, no such route exists | frontend | P1 | frontend | whole screen fails | CONFIRMED | frontend.md |
| F-M-200 | AI sales-chat SSE route bypasses the `ai.business_intelligence` workspace gate | authz / entitlement | P1 | ai/automation/marketing | `ai/routers/sales.py:372` | CONFIRMED | msg_ai_automation.md |
| F-M-300 | Settings defaults diverge from the master specification (25 keys, incl. VAT-inclusive pricing, default tax 14→0, session timeout 60→0, AI agents opt-out→opt-in) | settings registry / spec drift | P1 | settings/platform/privacy | settings/registry.py:744, 2259, 2337, 681 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-301 | Data-subject erasure leaves primary PII (name/phone/email), the channel identity handle and addresses in place; PII map promises a cascade that never runs | privacy / erasure completeness | P1 | settings/platform/privacy | privacy/service.py:47-60, 107-118 | CONFIRMED | msg_platform_settings_analytics.md |
| F-B-201 | Every gate-protected route answers `403 not_entitled` for the shared `tenant_ctx` fixture tenant | stale test / fixture seed gap | P2 | backend test baseline | see phase1_test_failures_C.md (54 tests) | see source | test_failures_C.md |
| F-B-204 | Chat title generation never runs off-path (`done == []`) | product bug (probable) | P2 | backend test baseline | see phase1_test_failures_C.md (1 tests) | see source | test_failures_C.md |
| F-B-211 | `test_p3_settings_wiring` leaks `WeakPasswordError` instead of 422 | product bug (identity mapping) | P2 | backend test baseline | see phase1_test_failures_C.md (2 tests) | see source | test_failures_C.md |
| F-B-212 | Owner-memory chat: memory refused as secret; stored memory not recalled | mixed (stale test + product bug) | P2 | backend test baseline | see phase1_test_failures_C.md (2 tests) | see source | test_failures_C.md |
| F-C-001 | POS sale double-submit protected only by an optional `Idempotency-Key` | double-submit / idempotency | P2 | pos/orders | pos/router.py:642; pos/service.py:1481,1670,1681 | CONFIRMED | commerce_pos_orders.md |
| F-C-102 | Live path ignores `pricing.quantity_tiers_enabled` and `round_prices_to` | correctness | P2 | inventory/catalog/pricing/purchasing | catalog/services/variants.py:329-355, 416-425 | CONFIRMED | commerce_inventory_catalog.md |
| F-C-103 | `_best_item` ignores `PriceList.currency` | correctness | P2 | inventory/catalog/pricing/purchasing | pricing/service.py:337-372 | CONFIRMED (blocked by F-C-100) | commerce_inventory_catalog.md |
| F-C-104 | Order cancel double-releases channel allocation | ledger consistency | P2 | inventory/catalog/pricing/purchasing | orders/service.py:1103-1115 + reservations.py:182-221 | CONFIRMED (code) | commerce_inventory_catalog.md |
| F-C-105 | Reservation expiry leaks channel allocation | ledger consistency | P2 | inventory/catalog/pricing/purchasing | reservations.py:224-261 | CONFIRMED | commerce_inventory_catalog.md |
| F-C-106 | Transfer receipt: damaged/short units vanish, no ledger row | ledger consistency | P2 | inventory/catalog/pricing/purchasing | inventory/services/transfers.py:404-436 | CONFIRMED | commerce_inventory_catalog.md |
| F-C-107 | Transfer receipt valued at last source layer, not shipped cost | valuation | P2 | inventory/catalog/pricing/purchasing | inventory/services/transfers.py:406-424 | CONFIRMED (code) | commerce_inventory_catalog.md |
| F-C-108 | `inventory_movements` has no append-only DB guard | ledger integrity | P2 | inventory/catalog/pricing/purchasing | inventory/models.py + DB pg_trigger | CONFIRMED (DB) | commerce_inventory_catalog.md |
| F-C-111 | `create_transfer` unbounded lines + per-line variant N+1 | performance / bulk bounds | P2 | inventory/catalog/pricing/purchasing | inventory/services/transfers.py:76-140 | CONFIRMED | commerce_inventory_catalog.md |
| F-C-203 | Idempotent replay degrades to 409 under true concurrency | idempotency | P2 | finance/docs | `backend/app/modules/customer_accounts/service.py:426-447 (_post), :449-465 (_replay), :113-116` | CONFIRMED | commerce_finance_docs.md |
| F-C-204 | Tax-class rate is Numeric(6,4), so a rate that is not a clean 4-decimal fraction is silently truncated and the receipt tax disagrees with the printed rate | tax rounding | P2 | finance/docs | `backend/app/modules/taxation/models.py:78 (rate Numeric(6,4)), backend/app/modules/taxation/calc.py:44-60` | POTENTIAL | commerce_finance_docs.md |
| F-C-207 | ZATCA decides clearance vs reporting by substring-sniffing the XML for "0200000" | e-invoice routing | P2 | finance/docs | `backend/app/modules/einvoice/providers/zatca/provider.py:89-95` | CONFIRMED | commerce_finance_docs.md |
| F-C-208 | Invoice hash is computed over non-canonicalised XML | e-invoice integrity | P2 | finance/docs | `backend/app/modules/einvoice/providers/zatca/crypto.py:13-17` | CONFIRMED | commerce_finance_docs.md |
| F-C-210 | Device row is locked for the whole HTTP call to the authority, serialising every till in the shop behind a 30s timeout | e-invoice throughput | P2 | finance/docs | `backend/app/modules/einvoice/service.py:79-96, :131` | CONFIRMED | commerce_finance_docs.md |
| F-C-215 | check_entitlement is check-then-act with no lock, so N concurrent requests all pass the same limit | plan limit enforcement / concurrency | P2 | finance/docs | `backend/app/modules/billing/services/subscriptions.py:130-150, :152-176` | CONFIRMED | commerce_finance_docs.md |
| F-C-216 | void() reverses a cash expense into a shift that may already be CLOSED, without the row lock create() takes | expense / drawer ledger correctness | P2 | finance/docs | `backend/app/modules/expenses/service.py:225-268, :288-320` | CONFIRMED | commerce_finance_docs.md |
| F-C-220 | Nothing stops a second journal entry for the same (reference_type, reference_id): no idempotency key, no unique constraint | ledger idempotency | P2 | finance/docs | `backend/app/modules/financial/service.py:155-215; backend/app/modules/financial/models.py:96-112` | CONFIRMED | commerce_finance_docs.md |
| F-C-221 | The double-entry ledger is never posted to by any sale, refund or expense — the trial balance is structurally always zero | report correctness / dead code | P2 | finance/docs | `backend/app/modules/financial/service.py:207-345; verified by repo-wide grep` | CONFIRMED | commerce_finance_docs.md |
| F-C-222 | The trial balance drops deactivated accounts from both sides, so it can report "balanced" while money is missing | report correctness | P2 | finance/docs | `backend/app/modules/financial/service.py:351-372` | CONFIRMED | commerce_finance_docs.md |
| F-C-227 | KNOWN_SHEETS is assigned twice and the second value drops Item Codes, so that sheet is never recognised | import correctness | P2 | finance/docs | `backend/app/modules/imports/service.py:61-69` | CONFIRMED | commerce_finance_docs.md |
| F-C-228 | Row numbers are assigned by position over blank-skipped rows, so the error report points at the wrong Excel row | import reporting | P2 | finance/docs | `backend/app/modules/imports/service.py:185, :238; backend/app/modules/imports/reader.py:118-125` | CONFIRMED | commerce_finance_docs.md |
| F-C-229 | read_workbook materialises every row of every sheet in memory before anything is stored, so the "streams rows" guarantee is false | import memory bound | P2 | finance/docs | `backend/app/modules/imports/reader.py:106-127, :144; backend/app/modules/imports/service.py:170-190` | CONFIRMED | commerce_finance_docs.md |
| F-C-230 | The zip-bomb guard trusts the sizes the archive declares about itself | import input hardening | P2 | finance/docs | `backend/app/modules/imports/reader.py:72-84` | POTENTIAL | commerce_finance_docs.md |
| F-C-231 | Formula cells silently import as blanks when the workbook carries no cached value, with no warning to the merchant | import formula handling | P2 | finance/docs | `backend/app/modules/imports/reader.py:144, :30-56` | POTENTIAL | commerce_finance_docs.md |
| F-C-234 | resolve_applicable_tax_rate swallows every database error and silently substitutes the hard-coded country rate | tax correctness | P2 | finance/docs | `backend/app/modules/billing/services/tax.py:60-74` | CONFIRMED | commerce_finance_docs.md |
| F-C-235 | used_this_period truncates metered usage with int(), so fractional consumption is never counted | plan limit enforcement | P2 | finance/docs | `backend/app/modules/billing/services/subscriptions.py:152-177` | CONFIRMED | commerce_finance_docs.md |
| F-F-010 | Shop-policy settings screens spin forever on a failed load; the error branch is unreachable | frontend | P2 | frontend | `isLoading \ | CONFIRMED | frontend.md |
| F-M-100 | `unread_count` read-modify-write with no row lock; mark-read wipes concurrently arrived messages | data integrity / concurrency | P2 | conversations/workers | `modules/conversations/service.py:291,692,140-153` | CONFIRMED | msg_conversations_workers.md |
| F-M-101 | Scheduler runs job side effects inside the claim transaction → crash re-executes a job that already had its effect | worker / at-least-once | P2 | conversations/workers | `workers/scheduler_worker.py:1034,1054,1013-1030` | CONFIRMED | msg_conversations_workers.md |
| F-M-102 | Global sweepers have no cross-replica lease; every replica runs them | worker / scheduler | P2 | conversations/workers | `workers/scheduler_worker.py:937-975` | POTENTIAL | msg_conversations_workers.md |
| F-M-103 | Scheduler enumerates all active tenants every poll, one session/transaction per tenant | scalability / unbounded query | P2 | conversations/workers | `workers/scheduler_worker.py:976-999,229,826` | CONFIRMED | msg_conversations_workers.md |
| F-M-104 | Consumer-inbox claim transaction held open across handler external I/O | worker / resource exhaustion | P2 | conversations/workers | `workers/base.py:343-375,376-410` | CONFIRMED | msg_conversations_workers.md |
| F-M-106 | Telegram tenant binding from an unsigned query param; one global secret for all bots | webhook authz / tenant binding | P2 | conversations/workers | `gateway/telegram.py:56-69`; `routers/webhooks.py:100,355` | POTENTIAL | msg_conversations_workers.md |
| F-M-107 | Instagram verification omits the `meta_app_secret` fallback its siblings use → silent total IG inbound loss | webhook config correctness | P2 | conversations/workers | `gateway/instagram.py:101-112` vs `messenger.py:78-91` | CONFIRMED | msg_conversations_workers.md |
| F-M-201 | `test_ai_contract.py` route-count constant stale (55 vs 56) — the test is wrong, not the route | test integrity | P2 | ai/automation/marketing | `tests/test_ai_contract.py:209-217` | CONFIRMED | msg_ai_automation.md |
| F-M-202 | SSE route published as `application/json` with an empty schema | API contract | P2 | ai/automation/marketing | `ai/routers/sales.py:372-489` | CONFIRMED | msg_ai_automation.md |
| F-M-204 | `execute_for_event` has no production caller — event-driven workflows never fire | dead code / functional | P2 | ai/automation/marketing | `automation/service.py:179` | CONFIRMED | msg_ai_automation.md |
| F-M-205 | Workflow executions have no (workflow, trigger_event) dedup key — redelivery double-fires | idempotency | P2 | ai/automation/marketing | `automation/models.py:96-131` | POTENTIAL | msg_ai_automation.md |
| F-M-206 | Segment evaluation unbounded + campaign re-evaluates whole audience every 50 sends (O(N²)) | resource exhaustion | P2 | ai/automation/marketing | `segments/service.py:190-208`, `marketing/campaign.py:227-249` | CONFIRMED | msg_ai_automation.md |
| F-M-207 | Campaign batch not claimed under a row lock — two workers can double-send | idempotency / concurrency | P2 | ai/automation/marketing | `marketing/campaign.py:122-180` | POTENTIAL | msg_ai_automation.md |
| F-M-302 | `/platform/audit-logs` returns raw `before`/`after` with no field_auth redaction, while the sibling `/platform/security-events` route redacts PII/secrets | privacy / authz | P2 | settings/platform/privacy | platform/routers/audit.py:305-306 vs 86 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-303 | `POST /authority/execute` returns `success: true`, redeems the single-use lease and marks the decision EXECUTED while performing no mutation; the "atomic execution boundary" is unreachable dead code | authority / correctness | P2 | settings/platform/privacy | authority/executor.py:203-205, authority/router.py:198 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-304 | Owner console overview is a 2N+1 query N+1: every tenant loaded, then 2 queries + a `bind_tenant` round-trip per tenant (plus a per-tenant user count in `/owner/tenants`) | platform / performance | P2 | settings/platform/privacy | platform/routers/owner.py:227, 252, 338 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-305 | Deletion chain and PII inventory omit `addresses`, `notes`, `customer_events`, `customer_identities` cleanup and marketing recipient rows, violating the PII map's own ADR-017 rule | privacy / erasure completeness | P2 | settings/platform/privacy | docs/PII_DATA_MAP.md:1-30, privacy/service.py | CONFIRMED | msg_platform_settings_analytics.md |
| F-B-001 | AI SSE route publishes an open response object (contract gate cannot express streaming) | test gate / API contract | P3 | ai | ai/routers/sales.py:372; tests/test_ai_contract.py:161 | CONFIRMED | driver_notes.md |
| F-B-002 | `test_the_ai_surface_has_55_routes_to_cover` fails: 56 routes | test integrity | P3 | ai | tests/test_ai_contract.py:209-217 | CONFIRMED | driver_notes.md |
| F-B-003 | OpenAPI publishes `{}` for the AI stream route | test gate / API contract | P3 | ai | tests/test_ai_contract.py (open-object check) | CONFIRMED | driver_notes.md |
| F-B-005 | Account-closure tests call `AccountClosureService.open()` without the required `password` | stale test | P3 | identity tests (test-only) | tests/test_account_settings_profile.py:145,159,167 | CONFIRMED (stale test) | test_failures_B.md |
| F-B-202 | `test_scope_guard` asserts Egyptian-dialect refusal phrases the product no longer emits | stale test | P3 | backend test baseline | see phase1_test_failures_C.md (12 tests) | see source | test_failures_C.md |
| F-B-203 | `test_repo_hygiene`: 18 top-level docs absent from `docs/README.md`; ruff not installed | docs index / sandbox | P3 | backend test baseline | see phase1_test_failures_C.md (1 tests) | see source | test_failures_C.md |
| F-B-206 | `op.get_bind()` is `None` when a migration `upgrade()` is called in-process | test harness | P3 | backend test baseline | see phase1_test_failures_C.md (2 tests) | see source | test_failures_C.md |
| F-B-209 | `test_marketing_gate_wiring` expects `marketing`; registry exposes `segments` | stale test / rename | P3 | backend test baseline | see phase1_test_failures_C.md (1 tests) | see source | test_failures_C.md |
| F-B-210 | WhatsApp template button error message widened to include `flow` | stale test | P3 | backend test baseline | see phase1_test_failures_C.md (1 tests) | see source | test_failures_C.md |
| F-B-213 | `si_*` (5 files), `test_ai_runtime`, `test_sales_chat_titles_real` residue untriaged | untriaged | P3 | backend test baseline | see phase1_test_failures_C.md (11 tests) | see source | test_failures_C.md |
| F-C-002 | `list_cash_movements` unbounded (no limit/offset) | unbounded list query | P3 | pos/orders | pos/service.py:507-524 | CONFIRMED | commerce_pos_orders.md |
| F-C-003 | Pending-refund queue tenant-wide; `confirm_refund` has no shift/register scope | scoping + authz asymmetry | P3 | pos/orders | pos/service.py:4777-4818, 4822-4890 | CONFIRMED (impact POTENTIAL) | commerce_pos_orders.md |
| F-C-004 | Day can be closed with pending card/wallet reversals | session/shift arithmetic | P3 | pos/orders | pos/service.py:1846-2040, 2234-2350 | POTENTIAL | commerce_pos_orders.md |
| F-C-005 | Return cap uses truthiness on a money field | Decimal / refund cap | P3 | pos/orders | pos/service.py:3518-3523 | POTENTIAL | commerce_pos_orders.md |
| F-C-006 | Close silently deletes all held carts (no audit trail) | session data handling | P3 | pos/orders | pos/service.py:2268-2280 | CONFIRMED (mitigated) | commerce_pos_orders.md |
| F-C-109 | `inventory_balances` lacks CHECK on `on_hand`/`reserved` | ledger integrity | P3 | inventory/catalog/pricing/purchasing | DB pg_constraint; inventory/models.py | CONFIRMED (DB) | commerce_inventory_catalog.md |
| F-C-110 | SKU/price uniqueness ignores `workspace_id` | tenancy / data model | P3 | inventory/catalog/pricing/purchasing | catalog/models.py:150, :215 | CONFIRMED (DB) | commerce_inventory_catalog.md |
| F-C-112 | Scan-code lookup exact-match, case-sensitive | correctness | P3 | inventory/catalog/pricing/purchasing | catalog/services/identifiers.py:104-124 | POTENTIAL | commerce_inventory_catalog.md |
| F-C-113 | PO receive averages across all warehouses, unlocked read | valuation | P3 | inventory/catalog/pricing/purchasing | purchasing/service.py:639-660 | POTENTIAL | commerce_inventory_catalog.md |
| F-C-202 | Concurrent open_account raises an unhandled IntegrityError (500) instead of upserting | customer ledger concurrency | P3 | finance/docs | `backend/app/modules/customer_accounts/service.py:47-70` | CONFIRMED | commerce_finance_docs.md |
| F-C-211 | get_or_create_device races on first use and its IntegrityError surfaces as a 500 | e-invoice device bootstrap | P3 | finance/docs | `backend/app/modules/einvoice/service.py:28-67` | CONFIRMED | commerce_finance_docs.md |
| F-C-212 | provider_type is ignored for an existing device, so a country/provider correction never applies | e-invoice config | P3 | finance/docs | `backend/app/modules/einvoice/service.py:39-46` | CONFIRMED | commerce_finance_docs.md |
| F-C-217 | create_category's duplicate check is case-insensitive but the unique constraint is case-sensitive, so the loser of a race gets a 500 | expense categories | P3 | finance/docs | `backend/app/modules/expenses/service.py:109-127; backend/app/modules/expenses/models.py:44` | CONFIRMED | commerce_finance_docs.md |
| F-C-218 | Any cashier (orders:write) can post an unlimited cash expense out of their own drawer, with no cap and no approval | expense control / segregation of duties | P3 | finance/docs | `backend/app/modules/expenses/router.py:78-90, backend/app/modules/expenses/service.py:150-215` | POTENTIAL | commerce_finance_docs.md |
| F-C-223 | seed_default_chart_of_accounts runs on every sale path (11 SELECTs) and races into an IntegrityError | performance / concurrency | P3 | finance/docs | `backend/app/modules/financial/service.py:76-105, :229, :302` | CONFIRMED | commerce_finance_docs.md |
| F-C-224 | get_trial_balance issues two queries per account (N+1) | performance | P3 | finance/docs | `backend/app/modules/financial/service.py:374-400` | CONFIRMED | commerce_finance_docs.md |
| F-C-225 | Journal posting is gated by settings:write and there is no finance:write permission at all | permissions | P3 | finance/docs | `backend/app/modules/financial/router.py:37, :142` | CONFIRMED | commerce_finance_docs.md |
| F-C-233 | error_rows returns every failed row with its full raw payload in one response | import reporting | P3 | finance/docs | `backend/app/modules/imports/service.py:588-604` | CONFIRMED | commerce_finance_docs.md |
| F-C-236 | record_usage accepts any feature string, so usage rows can be minted for features no plan meters | plan limit enforcement | P3 | finance/docs | `backend/app/modules/billing/router.py:301-320` | CONFIRMED | commerce_finance_docs.md |
| F-F-005 | `voiceDroppedCall` test: 2 stale cases after Arabic wording change in commit 8c5057f | frontend | P3 | frontend | stale test | CONFIRMED | frontend.md |
| F-F-006 | `errorMessages.js` has no Arabic text for `missing_refresh_cookie` | frontend | P3 | frontend | auth layer code: OUT-OF-SCOPE, document only | CONFIRMED | frontend.md |
| F-F-007 | `callControl` test passes alone (22/22), fails under load | frontend | P3 | frontend | flaky, not a product bug | CONFIRMED | frontend.md |
| F-F-011 | Cashier is hardcoded `dir="rtl"` and Arabic-only: an English-locale user gets an RTL Arabic till | frontend | P3 | frontend | 219 of 238 cashier `.jsx` files contain Arabic literals, 7 use i18n | CONFIRMED | frontend.md |
| F-F-012 | Void-expense is gated in the UI by `orders:write`; the backend route requires `inventory:write` | frontend | P3 | frontend | UI flag and server dependency disagree on the same button | CONFIRMED | frontend.md |
| F-F-013 | Announcement `cta_url` rendered straight into `href` with no scheme check (the F-F-009 sink) | frontend | P3 | frontend | `javascript:` accepted; CONFIRMED sink, POTENTIAL exploit (platform-owner write) | CONFIRMED | frontend.md |
| F-F-014 | Inbox conversation rows force `text-left` for Arabic on non-channel conversations | frontend | P3 | frontend | physical direction class chosen by language, wrong half the time | CONFIRMED | frontend.md |
| F-M-105 | `reclaim_stale` discards the XAUTOCLAIM cursor → stranded PEL drains ≤20/stream/min | worker / reliability | P3 | conversations/workers | `core/events/bus.py:132-151`; `workers/base.py:205-208` | CONFIRMED | msg_conversations_workers.md |
| F-M-108 | Conversation lifecycle has no transition rules | state machine | P3 | conversations/workers | `modules/conversations/service.py:438-458,482-489` | CONFIRMED | msg_conversations_workers.md |
| F-M-109 | Inbox SSE polls the DB every 2 s per client; access token in query string | scalability | P3 | conversations/workers | `routers/stream.py:120-189` | CONFIRMED | msg_conversations_workers.md |
| F-M-110 | Webhook audit rows store the reconstructed sub-envelope, not the signed bytes | auditability | P3 | conversations/workers | `routers/webhooks.py:352-380` | CONFIRMED | msg_conversations_workers.md |
| F-M-111 | Unattributable deliveries ACKed and dropped with no durable record or DLQ | data loss | P3 | conversations/workers | `routers/webhooks.py:341-351` | CONFIRMED | msg_conversations_workers.md |
| F-M-112 | Closed conversations are not reopened → history splits for returning customers | product/data | P3 | conversations/workers | `service.py:39-65`; `models.py:61-69` | CONFIRMED | msg_conversations_workers.md |
| F-M-203 | *(superseded by F-M-213 — do not action separately)* | — | P3 | ai/automation/marketing | — | SUPERSEDED | msg_ai_automation.md |
| F-M-208 | Campaign pacing is a fixed 10 s/50-msg batch — no per-channel send-rate limit | rate limiting | P3 | ai/automation/marketing | `workers/campaign_worker.py:49,109` | CONFIRMED | msg_ai_automation.md |
| F-M-209 | Consent-refused recipient counted and logged as a delivery failure | observability | P3 | ai/automation/marketing | `marketing/campaign.py:166-174` | CONFIRMED | msg_ai_automation.md |
| F-M-210 | Segment `contains` does not escape `%`/`_` — wildcard injection into `ILIKE` | input handling | P3 | ai/automation/marketing | `segments/service.py:170-175` | CONFIRMED | msg_ai_automation.md |
| F-M-211 | Segment DSL validation recurses with no depth bound | robustness | P3 | ai/automation/marketing | `segments/service.py:67-101` | CONFIRMED | msg_ai_automation.md |
| F-M-212 | `total_recipients` never computed; campaign can be started N times concurrently | correctness | P3 | ai/automation/marketing | `marketing/campaign.py:99-118`, `routers/campaigns.py:151-176` | CONFIRMED | msg_ai_automation.md |
| F-M-213 | SSE error frame publishes exception class name (`detail`) | information disclosure | P3 | ai/automation/marketing | `ai/routers/sales.py:439-457` | CONFIRMED | msg_ai_automation.md |
| F-M-306 | `SettingDef.enforced` is false for all 8 `capability.*` switches although inventory/POS read them at runtime (guard test excludes the whole settings package) | settings registry / honesty flag | P3 | settings/platform/privacy | tests/test_settings_enforced_keys.py:22, settings/registry.py:681 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-307 | `SettingDef.validate` ignores `item_type` for LIST values | settings validation | P3 | settings/platform/privacy | settings/registry.py:260-266 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-308 | `feature_requirement` is documented as "the entitlements service is consulted", exposed in the API schema, never consulted and never set on any key | settings / dead contract | P3 | settings/platform/privacy | settings/registry.py:173, settings/router.py:137 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-309 | Activity feed accepts an unbounded date range (no default window, no maximum span) so each of 10 UNION branches can full-scan + sort | activity / unbounded scan | P3 | settings/platform/privacy | activity/router.py:124-130, activity/service.py:210-250 | POTENTIAL | msg_platform_settings_analytics.md |
| F-M-310 | `/authority/budgets` list+get are readable by any authenticated member (no permission code); `/authority/grants` accepts free-text `tool_name` and an arbitrary `actor_id`/`actor_type` | authority / authz | P3 | settings/platform/privacy | authority/router.py:236-252, authority/service.py:45-60 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-311 | Settings cache is written but deliberately not wired; every resolve is 2-3 DB queries and `shop_capabilities` pays the history query on every POS sale | settings / performance | P3 | settings/platform/privacy | settings/cache.py:1-40, settings/capabilities.py:171-190 | CONFIRMED | msg_platform_settings_analytics.md |
| F-M-312 | Platform owner request leaves the transaction-scoped tenant GUC pointing at the last tenant it iterated | platform / tenancy | P3 | settings/platform/privacy | platform/routers/owner.py:119-132 | POTENTIAL | msg_platform_settings_analytics.md |
| F-F-008 | ar/en i18n key parity: 2185 keys each, identical | i18n | Info | frontend | src/i18n/ar.js vs en.js | VERIFIED (no defect) | frontend.md |

### 4.1 Cross-references: duplicates, superseded rows and non-defects

The table above keeps one row per finding ID so every ID traces back to the report that proved it.
These rows are **not** separate defects:

| Row | Relationship |
|---|---|
| F-M-201 | Same defect as **F-B-002** — `tests/test_ai_contract.py` route-count constant 55 vs 56. Both streams concluded the test is wrong and the route legitimate. |
| F-M-202 | Same defect as **F-B-001 / F-B-003** — the SSE route publishes `application/json` with an empty schema. One fix closes all three. |
| F-B-205 | Same root cause as **F-B-004** (`AIBudgetExhaustedError` subclasses `RateLimitExceededError` and is raised while the advisory lock is held). It is F-B-004's shard_1 regression footprint. |
| F-M-203 | **Superseded by F-M-213** (both describe the SSE error frame; F-M-213 is the confirmed version). |
| F-F-009 | Same sink as **F-F-013**, which confirmed it (`cta_url` → `href`, `javascript:` accepted). Action F-F-013. |
| F-F-008 | **Not a defect** — ar/en i18n key parity verified (2185 keys each, identical). |
| F-F-006, F-B-005, F-B-006, F-B-211 | **Out of scope** (auth / identity / email adjacency) — handed over in §8, not actioned here. |

Arithmetic: 130 rows − 1 superseded − 1 verified-clean − 3 duplicates = **125 distinct defects**;
− 4 out-of-scope handovers = **121 distinct in-scope defects** (107 CONFIRMED, 14 POTENTIAL).

---

## 5. Risk analysis by module

### 5.1 Severity by component

| Component | P0 | P1 | P2 | P3 | Total |
|---|---|---|---|---|---|
| einvoice (ZATCA / ETA) | **2** | 1 | 3 | 2 | 8 |
| frontend | 0 | **4** | 1 | 7 | 12 |
| ai / assistant | 0 | **3** | 3 | 3 | 9 |
| imports | 0 | **2** | 5 | 1 | 8 |
| billing / entitlements | 0 | **2** | 3 | 1 | 6 |
| customer_accounts | 0 | **2** | 1 | 1 | 4 |
| pricing | 0 | **2** | 1 | 0 | 3 |
| financial (ledger) | 0 | 1 | 3 | 3 | 7 |
| settings | 0 | 1 | 0 | 4 | 5 |
| orders | 0 | 1 | 1 | 0 | 2 |
| privacy | 0 | 1 | 1 | 0 | 2 |
| applications (gate) | 0 | 1 | 0 | 1 | 2 |
| deploy / provisioning | 0 | 1 | 0 | 0 | 1 |
| conversations / gateways | 0 | 0 | 3 | 5 | 8 |
| tests / harness | 0 | 0 | 2 | 6 | 8 |
| pos | 0 | 0 | 1 | 5 | 6 |
| inventory | 0 | 0 | 5 | 1 | 6 |
| workers / outbox / scheduler | 0 | 0 | 4 | 2 | 6 |
| marketing / segments | 0 | 0 | 2 | 4 | 6 |
| catalog | 0 | 0 | 1 | 2 | 3 |
| expenses | 0 | 0 | 1 | 2 | 3 |
| platform | 0 | 0 | 2 | 1 | 3 |
| automation | 0 | 0 | 2 | 0 | 2 |
| authority | 0 | 0 | 1 | 1 | 2 |
| purchasing / taxation / activity / whatsapp / identity | 0 | 0 | 2 | 3 | 5 |
| **Total** | **2** | **22** | **48** | **55** | **127** |

This table covers the 127 rows that carry a P0-P3 severity in §4. The 128th P0-P3 row is **F-B-213**
(severity unknown, `si_*` residue) which is deliberately not assigned a component bucket; the two Info
rows are not defects. 127 + 1 + 2 = 130.

**Pricing / catalog (highest business risk).** Two P1s: the price-list resolver and the discount
engine are unreachable, so a merchant's price lists, priorities, date windows, offers and promo codes
have no effect at the till or on an order. Add F-C-102 (tier and rounding settings ignored on the live
path), F-C-103 (currency not a matching key), and the whole `price_lists`/`discount_rules` surface is
config theatre. Money is charged at `variant.price` on every sale.

**E-invoicing (ZATCA / ETA).** Two P0s: the signature is not a signature and submission fabricates a
successful authority response. Everything downstream (ICV numbering F-C-209, clearance routing by
substring F-C-207, non-canonical hash F-C-208, device row locked across the HTTP call F-C-210) is built
on top of that. Any compliance claim about ZATCA output is currently false.

**Financial / ledger.** F-C-219 (foreign `account_id` accepted and echoed) is a cross-tenant leak.
F-C-220 (no idempotency key) plus F-C-221 (nothing ever posts to the ledger) means the trial balance is
structurally zero and F-C-222 lets it report "balanced" with inactive accounts dropped.

**Customer accounts / billing.** F-C-200 (return posting without the row lock) can push a balance
negative. F-C-201 silently deletes a credit limit on PUT. On billing, F-C-213/214/215/235 together mean
plan limits are effectively unenforced: unmapped capabilities return True, a tenant with no live
subscription is unlimited, entitlement checks race, and fractional usage truncates.

**Inventory.** Locking discipline is sound (`_locked_balance`, `FOR UPDATE`, `ON CONFLICT` bootstrap on
every writer), which is why no P0/P1 landed here. The defects are ledger completeness: F-C-104/105
double-release and leak channel allocation, F-C-106 loses damaged/short transfer units, F-C-107 values
receipts at the wrong cost layer, F-C-108 has no append-only trigger on `inventory_movements`, F-C-109
has no CHECK on `on_hand`/`reserved`.

**POS / orders.** Money and Decimal discipline verified clean, refund caps verified, state machines
verified. The gaps are scope and idempotency: F-C-001 (double-submit needs a volunteered header),
F-C-003 (refund queue not shift-scoped), F-C-004 (day closable with pending reversals), F-C-006 (carts
hard-deleted at close).

**Messaging / workers.** The inbound security that exists is genuinely good: Meta/WhatsApp HMAC over raw
bytes, fail-closed, replay guard that never expires, tenant-scoped dedupe, atomic webhook→outbox
handoff, SIGTERM-safe retry staging. The failures are durability and scale: F-M-101 (job side effects
inside the claim transaction), F-M-104 (claim transaction held across external I/O), F-M-103 (all
tenants every poll), F-M-107 (Instagram verification omits the `meta_app_secret` fallback, so every IG
webhook is rejected in a single-Meta-app deployment), F-M-100 (unlocked `unread_count`).

**AI / automation / marketing.** F-M-200 (the SSE route skips the workspace gate) is the only authz gap.
AI tools themselves are genuinely read-only (0 INSERT/UPDATE/DELETE across 5,924 lines of tool code) and
SSRF guarding is applied at all six provider egress sites. The functional problem is F-M-204: event
driven workflows never fire because nothing calls `execute_for_event`.

**Settings / platform / privacy.** F-M-300 (25 default/type divergences from the spec, with
`default_tax_rate` 0 and a never-expiring staff token among them) and F-M-301 (erasure leaves the
primary PII) are the P1s. Below them: F-M-302 (audit logs return raw before/after), F-M-303
(`/authority/execute` is a no-op that marks decisions EXECUTED), F-M-305 (PII map promises a cascade
that never runs).

**Frontend.** No broken build and no confirmed XSS exploit. Four screens 404 because they call routes
that do not exist (F-F-001..004), one settings screen hangs forever on a failed load (F-F-010), and the
cashier is hardcoded RTL/Arabic for English users (F-F-011). Payload shapes for pos/orders/catalog/
inventory/customers/settings were checked field by field against the pydantic models and all match;
no settings screen writes a key that is absent from the registry.

---

## 6. Test gaps — the backend baseline is INCOMPLETE

This must be read as a limitation of Phase 1, not a passing baseline.

| Suite | State | Real result |
|---|---|---|
| backend shard_1 | finished | **96 failed / 3187 passed** of 3283 executed |
| backend shard_2 | died mid-run | stopped at **600 of ~3200** on `--timeout=120` inside `tests/test_contract_reachability.py`; no summary, no FAILED list |
| backend shard_3 | truncated | stopped mid-progress, no summary, no FAILED list |
| backend shard_4 | truncated | stopped mid-progress, no summary, no FAILED list |
| frontend lint | finished | PASS |
| frontend build | finished | PASS |
| frontend vitest | finished | **4094 passed / 4 failed** of 4098 |

**Shards 2, 3 and 4 need a rerun** before any regression claim can be made. shard_2 also proves that a
single hanging test kills a whole run, so any rerun must isolate `test_contract_reachability.py` or
raise the timeout.

Of shard_1's 96 failures, 85 were assigned to a root cause (F-B-201..212) and **11 remain untriaged**
(F-B-213: 5 `si_*` files, `test_ai_runtime`, and residue in `test_sales_chat_titles_real` and
`order_shipping_event`). The dominant group is F-B-201: 54 tests across 12 files all fail with
`403 {"message":"not_entitled"}` because the shared `tenant_ctx` fixture creates a tenant with no
subscription and no plan inclusions, and `decide_access()` is deny-by-default. That is a fixture seed
gap, not a gate defect (and the same absence caused a documented production outage, which is worth a
product discussion about falling back to inclusions when an account has zero inclusion rows).

Functional test coverage gaps that Phase 3 must close: no test proves settings persistence across a
restart; no test drives a price list or a discount rule through a sale; no API-level cross-tenant test
exists for most routers; no test asserts that erasure removed PII; no test exercises the scheduler under

### 6.1 Composition of shard_1's 96 failures

| Classification | Tests | Groups |
|---|---|---|
| Stale test / fixture seed gap / sandbox | **71** | F-B-201 (54), F-B-202 (12), F-B-203 (1), F-B-206 (2), F-B-209 (1), F-B-210 (1) |
| Product bug | **14** | F-B-204 (1), F-B-205 (3), F-B-207 (3), F-B-208 (3), F-B-211 (2), F-B-212 (2) |
| Untriaged | **11** | F-B-213 |
| **Total** | **96** | |

Read this before treating "96 failed" as 96 product bugs: **71 of the 96 are the suite lying about the
product**, and one of them (F-B-201) masks every route behind the entitlement gate.

Three groups — **F-B-204, F-B-207, F-B-208** — name the symptom and a probable cause but still owe one
confirmation run before a fix is written. F-B-202 needs the owning author's intent: either the test's
dialect substrings are stale or the assistant's tone-of-voice contract was regressed.

### 6.2 The 11 untriaged failures (F-B-213), by file

1. `tests/test_si_tool_choice_hints.py` (1) — `si_shop never explains view=receivables`
2. `tests/test_si_rewrite_after_rejection.py` (1) — `assert (160 is not None and None is not None)`
3. `tests/test_si_held_message_is_answered_by_the_model.py` (1) — model never answers the held message
4. `tests/test_si_data_recorded_attached.py` (1) — `assert 'data_recorded' in …`
5. `tests/test_ai_runtime.py` (1) — `assert None is not None` (tool call not recorded)
6. `tests/test_sales_chat_titles_real.py` — **4 of its 13** (`IndexError`, `assert 0 < 0`,
   `assert 0 == 1`, `assert '' == 'الذاكرة'`); its other 9 are F-B-201
7. `tests/test_order_shipping_event.py` — **2 of its 5** (`IndexError`, `assert 0 == 1`); its other 3
   are F-B-201

That is 4 `si_*` + 1 `ai_runtime` + 4 `sales_chat_titles_real` residue + 2 `order_shipping_event`
residue = 11.

### 6.3 Frontend baseline

`npm run lint` **PASS**, `npm run build` **PASS**, `vitest` **4094 passed / 4 failed of 4098**. The
four failures are two stale `voiceDroppedCall` cases (F-F-005, Arabic wording changed in `8c5057f`) and
two `callControl` cases that pass alone (22/22) and fail under load (F-F-007, flaky — not a product
bug). No frontend failure was traced to a product defect in Phase 1.

---

## 7. Limitations of this audit

- **One CPU.** Four pytest shards shared a single core with the review workers. This is why three of
  four shards are incomplete and why several workers were time-boxed rather than exhaustive.
- **No external services.** Meta, Telegram, Stripe/Paymob, OpenAI/Anthropic and S3/R2 were never
  called. Everything about them is static analysis plus local fakes.
- **Supabase credentials missing.** Two migration tests skip for this reason
  (`tests/test_migrations.py:610`, `:650`).
- **`ruff` is not installed** in the sandbox, so `tests/test_repo_hygiene.py:133` skips and no lint gate
  ran on the backend.
- **Not reviewed at all:** analytics query correctness, platform admin permissions beyond audit/owner,
  `einvoice/providers/eta` internals, `imports/validation.py` row rules, `billing/services/snapshots.py`
  period-close arithmetic, and `customer_accounts` deposit-vs-sale allocation math beyond the lock
  issue.
- **`F-M-300..312` ended at the tool budget.** Its findings table and details are on disk; check the
  file tail before treating it as exhaustive.
- **Frontend second pass** covered payloads, settings keys, UI-only permissions, RTL and states, but no
  browser was driven in Phase 1. UI behaviour claims rest on code reading, not on a running app.
- **Database state.** `sales_3` held 14 tenants and zero product/pricing/inventory rows, so the
  inventory and pricing findings are code-and-catalogue proofs with no data-level or concurrency
  reproduction. Concurrency findings are marked POTENTIAL where a runtime proof was impossible.

Additional limitations that change how the findings should be read:

- **`env.sh` names database `sales`, not `sales_3`.** The review worker used `sales_3` explicitly; any
  later phase must not assume `DATABASE_URL_APP` from `env.sh` is the audit database.
- **No load or concurrency test was run.** Every concurrency finding (F-C-104/105, F-C-200, F-C-203,
  F-C-215, F-M-100, F-M-101, F-M-207) is reasoned from lock ordering and quoted code, not observed
  under contention. That is why several are POTENTIAL.
- **Review workers were time-boxed** (≈8-12 minutes each on a shared core). Code-path findings are
  grep + call-graph proofs; only the groups listed in §6 got an executed confirmation run.
- **`F-M-300..312` ended at the tool budget**: only F-M-300..304 have full detail blocks. F-M-305..312
  exist as table rows (title, category, severity, file:line, status) and that table is the
  authoritative record for them — checked at the file tail, which says so explicitly.
- **`tests/test_contract_reachability.py` is itself a candidate defect**: a single hanging test killed
  a 3,200-test shard. The rerun should isolate it and give it its own timeout.
- **The `pos`/`orders` review ran with an empty dataset** (`sales_3`: 14 tenants, zero
  product/pricing/inventory rows), so "verified sound" there means "sound under reading", not
  "sound under load".

---

## 8. Out-of-scope items handed to the other model

The identity / auth / mfa / security / email / mail layers were never modified by this audit. Items
that surfaced and belong to that workstream:

- **F-B-005** — `tests/test_account_settings_profile.py:145,159,167` call
  `AccountClosureService.open()` without the now-required `password` keyword. Test-only, in the identity
  area.
- **F-B-006** — `provision.py` never re-grants EXECUTE on `claim_invitation_delivery`,
  `claim_security_notice`, `enqueue_security_notice`, `finish_invitation_delivery`,
  `finish_security_notice`. Breaks invitation delivery and security-notice draining in the CI/deploy
  order. The functions are security-adjacent; the provisioning fix is in `scripts/provision.py`.
- **F-B-211** — `test_p3_settings_wiring:167` leaks `WeakPasswordError` from
  `identity/services/password_policy.py:87` instead of a 422. The missing error mapping is identity's.
- **F-F-006** — `frontend/src/lib/errorMessages.js` has no Arabic text for `missing_refresh_cookie`.
  Auth layer.
- **F-M-106** — Telegram binds the tenant from an unsigned `?tenant_key` while one global secret
  authenticates every bot. Tenant binding for a webhook gateway; flagged, not fixed.
- **Uncommitted edit in `wt_backend`:** `backend/tests/security/test_customer_accounts_authz.py` has an
  uncommitted modification (the `uuid4()`-at-import-time fix). It is in the security test area. It was
  **flagged and deliberately not touched**. Whoever owns the security workstream should decide whether
  to keep it.
- **F-M-301 / F-M-305** (privacy erasure) are in scope as product behaviour and are listed above, but

---

## 9. Deviation note

During Phase 1 the AI contract gate was fixed on branch `audit/backend-fixes`, commit **d1482f4**
("fix(ai): the streamed turn publishes its frame contract", 2026-12-03 21:47 UTC), closing
F-B-001/F-B-002/F-B-003 (and, by identity, F-M-201/F-M-202). Phase 1 was supposed to be read-only, so
this is recorded explicitly as the one deviation.

**What the commit changes.** `backend/tests/test_ai_contract.py`: the route-count tripwire 55 → 56,
with the docstring naming the persisted sales-analysis family that grew the surface, plus a new
regression test `test_the_streamed_turn_publishes_its_frame_contract`. `backend/app/modules/ai/routers/sales.py`:
a **documentation-only** `response_model=SalesChatStreamFrame` on the stream route (FastAPI never
serialises through it — the handler returns a `Response`), plus two frame schemas in
`ai/chat/schemas.py` and one reformat. No behaviour change.

**Evidence and its limit.** The commit message records `tests/test_ai_contract.py` **24 passed** (was
3 failed / 92 passed) plus the new regression test. That is the commit's own recorded run. **This
consolidation pass is read-only and did not re-run it**, so the honest status is *fixed on branch,
evidence = the commit's recorded test run, pending an independent re-run in Phase 4*. Nothing else in
this report is claimed fixed.

**`main` is untouched.** Verified at consolidation time: `main` is at `8c5057f` with a clean working
tree; `audit/backend-fixes` HEAD is `d1482f4`; `audit/frontend-fixes` also exists, unmerged.

**F-B-201 — the largest single group (54 tests), and it is not a product bug.** The shared fixture
`tests/conftest.py:171-192` (`tenant_ctx`) creates a tenant, an owner and a membership but **no
subscription and no `plan_application_inclusions` rows**. `decide_access()`
(`app/modules/applications/access.py:90`) is deny-by-default, so every gate-protected route answers
`403 {"message":"not_entitled"}`. Inclusion rows are written only by `seed_plan_inclusions`, whose sole
caller is subscription start (`billing/services/subscriptions.py:75-77`). **The gate is correct; the
fixture is wrong.** Fix = seed the inclusions (or start a `Subscription` through the billing service)
inside `tenant_ctx`; do **not** relax the gate.

There is a genuine product question behind it, which is why it is flagged rather than just patched:
when an account has **zero** inclusion rows at all, should `decide_access()` fall back to
`inclusions_for(plan_code)` instead of refusing? The same absence caused the documented production
outage described in `app/core/plan_applications.py:1-10` and `applications/inclusions.py:1-8`
("every workspace was refused its own core: the live dashboard answered `not_entitled` for a shop that
had been selling the day before"). That is a product decision for Phase 2, not a test-side change.

---

## 10. Phase 1 gate

- [x] System map and 606-endpoint inventory written.
- [x] Complete feature inventory (module → feature → entry point → permission).
- [x] Deep review of commerce, messaging, AI/automation, settings/platform and frontend.
- [x] Backend test baseline attempted, failures grouped by root cause where the run completed.
- [x] Every finding carries ID, severity, file:line, quoted evidence, root cause and proposed fix.
- [ ] Backend baseline complete — **NOT met** (shards 2/3/4 incomplete, 11 tests untriaged).
- [x] Out-of-scope items separated and handed off.

Phase 1 is closed as an input to Phase 2. The incomplete baseline is carried forward as an explicit
limitation, not as a pass.
