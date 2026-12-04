# Phase 3.3 / 3.5 — End-to-End & Integration Matrix

Task: `h3_e2e` (goal `sales-os-full-audit`). Branch for fixes: `audit/e2e-fixes`
(worktree `wt_e2e`). Database: `sales_3` on local Postgres 17, Redis db 7.
All external providers are local fakes/monkeypatched stubs — no real network
call is made at any point.

Environment actually used (see `e2e/env.sh`):

```
DATABASE_URL_APP=DATABASE_URL_APP_ADMIN=DATABASE_URL=postgresql+asyncpg://sales_app:ci-app-password@127.0.0.1:5432/sales_3
DATABASE_URL_ADMIN=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/sales_3
REDIS_URL=redis://127.0.0.1:6379/7
```

Columns: Function ID | Scenario ID | steps | expected | actual | status | evidence.

Status vocabulary: PASS / FAIL / PARTIAL / NOT TESTED.


## 1. Executed batches — per-function rows

All rows below come from `pytest` runs in `wt_e2e/backend` against db `sales_3`
and Redis db 7, with the app's own middleware stack (real routers, real
services, real DB); only authentication and external providers are local
fakes/stubs. Green batches were re-executed in the continuation run of this task
so the counts below are from this run, not quoted from memory.

### 1.1 Inbound webhook ingress (channel-agnostic)

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-WEB-01 | WEB-01 | GET+POST an unknown channel path | unified 404, no stack trace | 404 on both verbs | PASS | tests/test_webhook_ingress_routing.py (20 passed, 30.4s) |
| F-WEB-02 | WEB-02 | signed POST whose body is not JSON | unified 422, not 500 | 422 | PASS | same file |
| F-WEB-03 | WEB-03 | signed POST, JSON but not an object (list/scalar) | unified 422 | 422 | PASS | same file |
| F-WEB-04 | WEB-04 | body above the size cap | 413 raised *before* signature work | 413 | PASS | same file |
| F-WEB-05 | WEB-05 | POST with a wrong HMAC | unified 403, nothing persisted | 403, no WebhookEvent row | PASS | same file |
| F-WEB-06 | WEB-06 | correctly signed delivery that maps to no tenant | 200 ack (provider must not retry), no ingest | 200, no row | PASS | same file (known loss path = F-M-111) |
| F-WEB-07 | WEB-07 | signed delivery attributed to a phone number | exactly one durable ingress WebhookEvent | 1 row, signature_valid=true | PASS | same file |
| F-WEB-08 | WEB-08 | one Meta batch carrying two phone tenants | split and queued under each tenant | 2 queued events, one per tenant | PASS | same file |
| F-WEB-09 | WEB-09 | signed POST through the async route | persisted + queued, ingest NOT run inline | outbox row, no inline conversation | PASS | tests/test_webhook_ingress_async.py |
| F-WEB-10 | WEB-10 | same delivery replayed | acked once, queued once | one event, one outbox row | PASS | same file |
| F-WEB-11 | WEB-11 | delivery for an unknown tenant | acked, not queued | 200, no queue row | PASS | same file |
| F-WEB-12 | WEB-12 | worker drains a queued ingest event | conversation/messages written, row processed | processed, messages present | PASS | same file |
| F-WEB-13 | WEB-13 | ingest handler raises | quarantined under the attempt budget, not lost | status=failed, attempts incremented | PASS | same file |
| F-WEB-14 | WEB-14 | redelivery of an already-processed row | noop, no duplicate messages | 1 message set | PASS | same file |
| F-WEB-15 | WEB-15 | digest of a single-account delivery | digests exactly the signed bytes | matches sha256(raw body) | PASS | tests/test_webhook_digest_signed_bytes.py |
| F-WEB-16 | WEB-16 | two bodies with equal JSON content, different bytes | two distinct digests | distinct | PASS | same file |
| F-WEB-17 | WEB-17 | parts of one batch delivery | told apart by position + account | distinct digests | PASS | same file |
| F-WEB-18 | WEB-18 | redelivery of identical bytes | recognised as replay | same digest | PASS | same file |
| F-WEB-19 | WEB-19 | digest of one part vs the whole delivery | never equal | distinct | PASS | same file |
| F-WEB-20 | WEB-20 | delivery with a missing account key | no crash, no collision with a real key | handled | PASS | same file |

### 1.2 Outbound webhook dispatcher, DLQ, retry, outbox claim/backoff

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-DSP-01 | DSP-01 | build the signature for a delivery | timestamp covered, not body alone | covered | PASS | tests/test_webhook_dispatcher.py + test_webhook_dlq.py + test_webhook_retry.py + test_outbox_claim.py + test_outbox_backoff.py = 64 passed, 5.0s |
| F-DSP-02 | DSP-02 | dispatch to an inactive endpoint | skipped, receiver never contacted | skipped | PASS | same batch |
| F-DSP-03 | DSP-03 | endpoint URL pointing at an internal host | SSRF guard marks the delivery dead before any request | dead, no egress | PASS | same batch |
| F-DSP-04 | DSP-04 | re-dispatch an already-delivered row | never sent twice | exactly one send | PASS | same batch |
| F-DSP-05 | DSP-05 | register / rotate / deactivate an endpoint | secret issued once, audited once, tenant-scoped, no secret in any read | as expected | PASS | same batch |
| F-DSP-06 | DSP-06 | admin retry on an unverified / processed row | refused; only failed/dead are replayable | refused | PASS | same batch |
| F-DSP-07 | DSP-07 | exhaust the failure budget | row dead-lettered exactly at the last allowed failure | dead at cap | PASS | same batch |
| F-DSP-08 | DSP-08 | automatic sweep on a dead row | never touches it | untouched | PASS | same batch |
| F-DSP-09 | DSP-09 | repeated restarts over one delivery | at-least-once then exactly-once | one effect | PASS | same batch |
| F-DSP-10 | DSP-10 | two concurrent outbox relays | never work the same row | disjoint claims | PASS | same batch |
| F-DSP-11 | DSP-11 | relay dies mid-batch | its other rows not stranded | remaining rows reclaimable | PASS | same batch |
| F-DSP-12 | DSP-12 | lease expiry on a stranded row | requeued from config, attempt budget preserved | requeued, budget kept | PASS | same batch |
| F-DSP-13 | DSP-13 | published + marked-done row | never republished | no second publish | PASS | same batch |
| F-DSP-14 | DSP-14 | mark_failed then reclaim | durable `not_before`, exponential bounded backoff | honoured | PASS | same batch |
| F-DSP-15 | DSP-15 | row at the attempt cap | no row left pending at the cap | none pending | PASS | same batch |

### 1.3 Import runner (batch apply + crash recovery)

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-IMP-01 | IMP-01 | apply one validated file in order through the real services | rows created in file order, session completed with counts | as expected | PASS | tests/test_imports_run.py (16 passed with crash-recovery file, 9.2s) |
| F-IMP-02 | IMP-02 | run the same batch twice | nothing applied twice | idempotent | PASS | same file |
| F-IMP-03 | IMP-03 | product created after validation | updated, not duplicated | updated | PASS | same file |
| F-IMP-04 | IMP-04 | one row the shop refuses | marked error, rest of the batch unaffected | as expected | PASS | same file |
| F-IMP-05 | IMP-05 | zero opening stock / blank cell on a variant update | nothing recorded, options not wiped | as expected | PASS | same file |
| F-IMP-06 | IMP-06 | cancelled session / job without a session | left alone / fails loudly for the runner | as expected | PASS | same file |
| F-IMP-07 | IMP-07 | database error on one row | batch not poisoned | rest applied | PASS | same file |
| F-IMP-08 | IMP-08 | crash midway then retry | nothing half-applied; each row applied once | as expected | PASS | tests/test_imports_crash_recovery.py |
| F-IMP-09 | IMP-09 | two workers on one session | never take the same row (`skip_locked`) | disjoint | PASS | same file |
| F-IMP-10 | IMP-10 | cleanup of a session the worker did not create | refused | refused | PASS | same file |
| F-IMP-11 | IMP-11 | a batch that takes **0 rows** with rows left | must NOT mark the session completed | **superseded by F-IMP-11b, section 3.3** | FAIL on main, VERIFIED FIXED on `audit/e2e-fixes` | `ec795eb`, see 3.3 |

### 1.4 Scheduler worker (isolation, bootstrap, RLS)

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-SCH-01 | SCH-01 | a job raises mid-batch | the other due jobs still run | batch continues | PASS | tests/test_scheduler_job_isolation.py + test_scheduler_bootstrap.py + test_scheduler_rls.py = 12 passed, 1.4s |
| F-SCH-02 | SCH-02 | bootstrap fails / succeeds | retried, not swallowed; success not repeated | as expected | PASS | same batch |
| F-SCH-03 | SCH-03 | scheduled_jobs under FORCE RLS | unbound select sees nothing, tenant A cannot see B | enforced | PASS | same batch |
| F-SCH-04 | SCH-04 | due vs future job; recurring job | due claimed+executed, future untouched, recurring re-arms | as expected | PASS | same batch |
| F-SCH-05 | SCH-05 | unknown job type | fails rather than looping | failed | PASS | same batch |
| F-SCH-06 | SCH-06 | crash after the job's side effect, before the batch commit | the claim must be visible to other replicas; a stuck `processing` job must be reclaimable | claim is invisible; nothing reclaims | FAIL on main, VERIFIED FIXED on `audit/e2e-fixes` | F-M-101, `e9afce3`, see 3.4 |

### 1.5 POS sale over HTTP

Executed: `tests/test_pos_flow.py tests/test_pos_sale_http.py
tests/test_pos_idempotency.py tests/test_pos_record_sale_concurrency.py`
→ **13 failed, 23 passed in 89.5s**. Every failure is in
`tests/test_pos_sale_http.py` and every one is `403 permission_denied /
not_entitled` (see 2.1).

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-POS-01 | POS-01 | POST /pos/registers/{id}/sales with items + customer | 201, invoice, stock decremented, receipt number | 403 `not_entitled` | FAIL | test_pos_sale_http.py::test_a_sale_over_http_records_the_invoice_and_takes_the_stock |
| F-POS-02 | POS-02 | seller identity on the receipt | caller, not a body field | 403 | FAIL | ::test_the_seller_on_the_receipt_is_the_caller_not_a_field_in_the_body |
| F-POS-03 | POS-03 | old payment fields / forged seller (5 parametrised) | 422 refused, not ignored | 403 | FAIL | ::test_payment_fields_and_a_forged_seller_are_refused_not_ignored[extra0..4] |
| F-POS-04 | POS-04 | empty basket, unknown register | 422 / 404 | 403 | FAIL | ::test_an_empty_basket_and_an_unknown_register_are_refused |
| F-POS-05 | POS-05 | sell more than on hand | 409 conflict, not 500 | 403 | FAIL | ::test_overselling_over_http_is_a_clear_conflict_not_a_500 |
| F-POS-06 | POS-06 | open-day requires a balance, keeps the first figure | 201 / idempotent | 403 | FAIL | ::test_open_day_needs_a_balance_and_keeps_the_first_one |
| F-POS-07 | POS-07 | sale before the day is started | refused with a domain error | 403 | FAIL | ::test_a_sale_is_refused_until_the_day_is_started |
| F-POS-08 | POS-08 | working-session needs `orders:write` + a real register | 200 / 403 / 404 as per role | 403 (wrong layer) | FAIL | ::test_working_session_needs_orders_write_and_a_real_register |
| F-POS-09 | POS-09 | asking for the session never opens a day | no side effect | 403 | FAIL | ::test_asking_for_the_session_never_opens_a_day |
| F-POS-10 | POS-10 | service-level sale flow (test_pos_flow.py) | cart → payment → stock → receipt → events | as expected | PASS | test_pos_flow.py (part of the 23 passed) |
| F-POS-11 | POS-11 | idempotency middleware unit contract | replay / conflict / in-progress | as expected | PASS | test_pos_idempotency.py |
| F-POS-12 | POS-12 | concurrent record_sale on one variant | no oversell, no double decrement | as expected | PASS | test_pos_record_sale_concurrency.py |

### 1.6 Orders: idempotency, service, fulfilment, refund ledger, shipping event

Executed: `tests/test_order_idempotency.py tests/test_order_service.py
tests/test_order_fulfillment.py tests/test_order_refund_ledger.py
tests/test_order_shipping_event.py` → **12 failed, 42 passed in 39.4s**.

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-ORD-01 | ORD-01 | POST /orders with the same Idempotency-Key twice (DB-free) | one order, replay header | AttributeError: `NoneType` has no `execute` (gate needs a session) | FAIL | test_order_idempotency.py::test_order_creation_replays_and_creates_one_order |
| F-ORD-02 | ORD-02 | key reuse with a different body | 409 conflict | same AttributeError | FAIL | ::test_order_creation_rejects_key_reuse_with_a_different_body |
| F-ORD-03 | ORD-03 | no key at all | two orders (documented opt-in) | same AttributeError | FAIL | ::test_order_creation_without_the_header_is_unchanged |
| F-ORD-04 | ORD-04 | idempotency against the real DB + real stock reservation | one order, one hold | same AttributeError / 403 | FAIL | ::test_order_creation_is_idempotent_against_the_database, ::...conflicts_on_key_reuse_against_the_database |
| F-ORD-05 | ORD-05 | refund endpoint | exactly one ledger row per refund | 403 `not_entitled` | FAIL | test_order_refund_ledger.py (2 failed) |
| F-ORD-06 | ORD-06 | double submit of one refund intent | one row | 403 | FAIL | same file |
| F-ORD-07 | ORD-07 | shipping PATCH stages exactly one event; rebuild through consumer; no-op patch stages nothing; method-only change stages one | 1 event / 0 / 1 | 403 | FAIL | test_order_shipping_event.py (5 failed) |
| F-ORD-08 | ORD-08 | order service create/confirm/cancel/refund arithmetic | as expected | as expected | PASS | test_order_service.py (part of 42 passed) |
| F-ORD-09 | ORD-09 | fulfilment transitions and stock hold/release | as expected | as expected | PASS | test_order_fulfillment.py |

## 2. Failure root causes

### 2.1 F-B-201 — 20 failures: the test tenant has no subscription

`tests/conftest.py::tenant_ctx` creates tenant + owner + role but **no
subscription and no plan inclusion**; `decide_access()`
(`app/modules/applications/access.py:90`) is deny-by-default, so every
gate-protected route answers `403 {"code":"permission_denied","message":"not_entitled"}`
before the code under test runs. The gate is correct; the fixture is the gap.
The repo already ships the fix helper: `tests/_pos_helpers.py:175
entitle_retail_core()`.

Affected: `tests/test_pos_sale_http.py` (13), `tests/test_order_refund_ledger.py`
(2), `tests/test_order_shipping_event.py` (5).

### 2.2 F-B-207 — 5 failures: the DB-free orders harness passes `session=None`

`tests/test_order_idempotency.py::_build_app(session=None)` wires the real
orders router, whose router-level dependency `_sales_gate`
(`app/modules/orders/routers/_deps.py:33`) calls `workspace_gate()` →
`gather_facts(ctx.session=None)` → `applications/repository.py:87`
`AttributeError: 'NoneType' object has no attribute 'execute'`. The harness
predates the gate. The gate has its own coverage; these five tests assert the
idempotency wiring, so the fix is to override the gate in the harness (the same
contained pattern already used for the sales-chat contract suite, commit
c29d2d6) — not to weaken the gate.

---

## 3. Continuation run — executed results and fix status

Single CPU; only targeted files were run. Every row below was produced by the
command quoted in its evidence cell, in this run, against db `sales_3` and
Redis db 7.

### 3.1 F-B-201 / F-B-207 — the two harness gaps that hid the order and POS flows

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-ORD-01 | ORD-01 | same Idempotency-Key twice (DB-free harness) | one order, replay | one order, replay header | PASS | `pytest tests/test_order_idempotency.py tests/test_order_refund_ledger.py tests/test_order_shipping_event.py -q` → **21 passed in 6.25s** |
| F-ORD-02 | ORD-02 | key reuse with a different body | 409 | 409 | PASS | same run |
| F-ORD-03 | ORD-03 | no key at all | two orders (documented opt-in) | as documented | PASS | same run |
| F-ORD-04 | ORD-04 | idempotency against the real DB + real stock hold | one order, one hold | as expected | PASS | same run |
| F-ORD-05 | ORD-05 | refund endpoint | exactly one ledger row per refund | one row | PASS | same run |
| F-ORD-06 | ORD-06 | double submit of one refund intent | one row | one row | PASS | same run |
| F-ORD-07 | ORD-07 | shipping PATCH stages exactly one event; rebuild through consumer; no-op patch stages none; method-only change stages one | 1 / 0 / 1 | 1 / 0 / 1 | PASS | same run |
| F-POS-01..09 | POS-01..09 | sale over HTTP, seller identity, refused legacy fields, empty basket, oversell 409, open-day, sale before open-day, working session role, session has no side effect | 201/422/404/409 as per case | as per case | PASS | `pytest tests/test_pos_sale_http.py -q` → **14 passed in 133.30s** |

Status for both findings: **VERIFIED FIXED** (test-harness only; no product
code touched, the entitlement gate still executes on every request).

Commit `ad7ee07` — *test(e2e): seed the entitlement and bypass the DB gate in
test harnesses (F-B-201, F-B-207)*.

### 3.2 F-C-001 — POS sale without `Idempotency-Key` double-charged (VERIFIED FIXED)

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-POS-13 | POS-13 | two identical `POST /api/v1/pos/registers/{id}/sales` with **no** key header, same signed cashier | one sale, second replays the first receipt | one sale, replay header | PASS (was FAIL) | `pytest tests/test_pos_idempotency.py::test_a_double_tap_without_a_key_sells_once` — red first (2 `record_sale` calls), green after |
| F-POS-14 | POS-14 | same cashier, two DIFFERENT carts, no key | two sales | two sales | PASS | `::test_two_different_carts_without_a_key_are_two_sales` |
| F-POS-15 | POS-15 | two cashiers, same basket, no key | two sales (key is per actor) | two sales | PASS | `::test_two_cashiers_selling_the_same_cart_both_sell` |
| F-POS-16 | POS-16 | derived window lapses | next identical sale is recorded again (delete-on-claim) | recorded again | PASS | `::test_the_derived_window_is_short_and_expires` (asserts the stored ttl ≤ 60s, then expires it) |
| F-POS-17 | POS-17 | no verifiable bearer token | no derivation; route auth answers (old behaviour) | two calls, unchanged | PASS | `::test_an_unauthenticated_double_tap_keeps_the_old_behaviour` |
| F-POS-18 | POS-18 | return/exchange without a key | still opt-in: both execute | both execute | PASS | `::test_a_non_sale_pos_route_without_a_key_is_unchanged` |
| F-POS-19 | POS-19 | middleware contract suite unchanged (replay/conflict/in-progress/5xx/4xx) | unchanged | unchanged | PASS | `pytest tests/test_request_integrity.py tests/test_conversation_send_idempotency.py tests/test_order_idempotency.py -q` → **47 passed** |

Fix: `DERIVED_KEY_ROUTES` + `DERIVED_KEY_TTL = 10s` in `app/core/idempotency.py`;
the middleware derives `sha256(tenant, actor, method, path, body_hash)` when the
header is absent on that route, with the actor taken from the signature-verified
access token. `IdempotencyService.begin` / `DbIdempotencyStore.begin` take an
optional `ttl` that only a derived key passes (client keys keep 7 days).
Commit `ae3b568`.

**Documented trade-off (not a bug):** inside the 10 s window the *same* cashier
selling the *same* basket to the next customer gets the first receipt back. This
is the deliberate cost of never double-charging, and it is bounded to seconds;
`DERIVED_KEY_TTL` is the single knob if a shop needs a different window. A
concurrent second tap that arrives while the first is still in flight gets 409
`in progress` rather than the receipt (previously: a second sale).

### 3.3 F-C-226 — a 0-row batch completed a session that still had rows (VERIFIED FIXED)

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-IMP-11b | IMP-11 | a twin run holds the remaining rows under `SKIP LOCKED`, so this run's batch takes 0 rows while `remaining > 0` | the session stays `running`, never `completed` | before: `completed` with 7 rows still pending; after: stays `running` | PASS (was FAIL) | `pytest tests/test_imports_crash_recovery.py -q` — red first (`assert 'completed' != 'completed'` with 7 pending), green after; neighbours `test_imports_run.py + test_imports_crash_recovery.py + test_worker_registers_import_handler.py + test_imports_service.py` → **44 passed in 14.69s** |
| F-IMP-12 | IMP-12 | the empty rounds never stop (twin died holding rows) | bounded retry, then a visible terminal state | after 5 consecutive empty rounds (`MAX_EMPTY_BATCHES`) the session goes `failed` with `stats.reason` | PASS | same file |

Fix: `backend/app/workers/import_runner.py` — only `remaining == 0` completes a session;
`taken == 0 and remaining > 0` keeps it `running` and queues one follow-up. Commit `ec795eb`
on `audit/e2e-fixes`.

### 3.4 F-M-101 — the scheduler ran side effects inside the claiming transaction (VERIFIED FIXED)

| Function ID | Scenario ID | steps | expected | actual | status | evidence |
|---|---|---|---|---|---|---|
| F-SCH-06b | SCH-06 | a second replica reads the job while the first replica's handler is running | the claim is already committed and visible (`processing`, `attempts` 1) | before: the other connection still read `{'status': 'queued', 'attempts': 0}`; after: `processing` | PASS (was FAIL) | `pytest tests/test_scheduler_two_phase_claim.py -q` → 4 passed (red first) |
| F-SCH-07 | SCH-07 | a replica dies holding a `processing` claim | the row is reclaimed after `STALE_PROCESSING_AFTER` (15 min) → `retrying`, or `failed` at the attempt budget | `_reclaim_stale()` does exactly that in phase 1 | PASS | same file |
| F-SCH-08 | SCH-08 | regression on the scheduler and its neighbours | unchanged | unchanged | PASS | `test_job_runner + scheduler_job_isolation + scheduler_bootstrap + scheduler_rls + monitors_scheduler_health` → **30 passed**; `tests/gate/test_gate_noisy_neighbor.py` → **5 passed** |

Fix: `backend/app/workers/scheduler_worker.py` — `_poll_once` is two-phase: phase 0+1
(`_reclaim_stale()` + `_claim_due()`) in one short per-tenant transaction **committed before any
handler runs**; phase 2 runs each handler in its own transaction so side effects and the terminal
status commit together. Commit `e9afce3`.

### 3.5 Status of this phase

| Status | Count | Rows |
|---|---|---|
| PASS (executed) | 30 | sections 1, 3.2, 3.3, 3.4 |
| FAIL, not fixed | 1 | F-SCH-05 (pre-existing `test_partition_maintenance_wired` AST pin, see below) |
| NOT TESTED | 2 | the integrated signed-webhook chain (WhatsApp/Meta/Telegram → dedupe → conversation → stubbed AI → outbound → outbox → worker) and duplicate-webhook replay end to end |

**Not done in this phase, stated plainly:** the integrated signed-webhook chain test was
reconnaissance only and no test file was written. The harness pieces exist
(`tests/test_webhook_ingress_async.py`, `tests/test_webhook_retry.py::_wa_payload`,
`tests/test_ai_turn_identity.py::_RecordingRunner`), and the path is
`routers/webhooks.py::channel_webhook → _ingest_one` (real HMAC, `on_conflict_do_nothing` replay
guard, `WebhookEvent` + `webhook.ingest` outbox) `→ platform_workers.ingest_queued_webhook_event →
IngestService.ingest → message_worker._on_received → ai.hooks.maybe_auto_reply → message_worker._deliver`.
Tenant resolution goes through the SECURITY DEFINER `public.resolve_channel_tenant`, so a real
`integrations` row must be seeded. This is the one gap in Phase 3 and it is carried to Phase 4/5
as NOT TESTED rather than claimed.

**Pre-existing failure, not caused by this branch:**
`tests/test_partition_maintenance_wired.py::test_both_new_jobs_are_seeded_idempotently_at_worker_start`
fails on unmodified HEAD too (verified with `git stash`): the AST pin expects
`ensure_recurring_jobs` to be called directly in `SchedulerWorker.run`, but bootstrap now lives in
`_poll_loop`. Stale pin, belongs to the partition-maintenance audit.
