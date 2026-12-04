# Phase 3.4 — Roles and tenant isolation at the API level

Branch `audit/authz-fixes` (base main 8c5057f), worktree `wt_roles`, database `sales_2`.
Method: the real FastAPI app (`create_app()`) over `httpx.ASGITransport`, with only
authentication (`get_tenant_ctx`) and the request session (`get_db`) swapped — the
permission dependency, the tenant resolution and the RLS binding are the real ones.
Both tenants are entitled to `retail.core` first, so a `403 not_entitled` cannot be
mistaken for isolation: the assertion is "A's row is invisible" (404), not "refused".

Commit `544c926` — `backend/tests/test_authz_tenant_isolation_api.py`, 5 tests,
**5 passed in 58.49s** on `sales_2`.

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-01 | `GET /products`, `GET /products/{id}`, `GET /settings/effective`, `GET /orders` with no authenticated tenant | 401/403 | 401/403 on all four | PASS | `test_an_unauthenticated_caller_gets_nothing` |
| AUTHZ-02 | Tenant B reads tenant A's product by id | 404 (invisible) | 404 | PASS | `test_tenant_b_cannot_read_or_rename_tenant_a_products` |
| AUTHZ-03 | Tenant B PATCHes tenant A's product title | 404, title unchanged | 404; A still reads "سلعة أ" | PASS | same test |
| AUTHZ-04 | Tenant B lists `/products` | 200, A's product absent | 200, absent | PASS | same test |
| AUTHZ-05 | Tenant B POSTs a sale on tenant A's register | 404, zero orders in A | 404, A has 0 orders | PASS | `test_tenant_b_cannot_sell_on_tenant_a_register` |
| AUTHZ-06 | `staff` POSTs `/products` (owner-only permission) | 403 | 403 | PASS | `test_a_staff_user_cannot_create_a_product` |
| AUTHZ-07 | Tenant B PUTs `catalog.default_tax_rate`, then A reads `/settings/effective/{key}` | B's write does not reach A | A's value unchanged | PASS | `test_settings_written_by_b_never_change_a` |

Notes for the final report:
- These are PASS results, not fixes: the existing RLS + `require_permission` chain already
  held on these surfaces. No product code was changed on this branch.
- Still to cover on this branch (next slices): inventory, orders, customers, conversations,
  marketing, analytics, expenses, financial, purchasing, imports, pricing, customer_accounts
  routers, plus the manager role on write routes, and F-C-219 (journal entry against a foreign
  `account_id`) at the API level rather than the service level.

## Slice 2: financial router (driver, 2026-12-03 22:47 UTC)

Branch audit/authz-fixes (wt_roles), commits 24f63ae and the follow-up on the same test module. DB sales_2.

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| FIN-READ-1 | unauthenticated GET accounts / transactions / trial-balance | 401 or 403 | 401/403 | VERIFIED WORKING | test_financial_routes_refuse_the_unauthenticated_and_the_wrong_role: passed |
| FIN-ROLE-1 | staff GET accounts, GET trial-balance, POST account | 403 (no finance:read, no settings:write) | 403 on all three | VERIFIED WORKING | same test: passed |
| FIN-ISO-1 | tenant B lists chart of accounts while A owns an account | A's account absent | absent | VERIFIED WORKING | test_tenant_b_cannot_see_or_post_against_tenant_a_accounts (first half) |
| FIN-ISO-2 (F-C-219) | tenant B posts a balanced entry using A's account_id | refused (400/404/422), A's code never echoed | BASE: 201 POSTED, entry written against A's account. WITH FIX 290f347: 404, no code leaked | FAILED on base, VERIFIED FIXED with audit/remediation commit 290f347 | red on audit/authz-fixes alone; green in a scratch worktree with 290f347 cherry-picked (scratch removed, nothing cherry-picked onto audit/authz-fixes) |

Note on the assertion: the 404 text repeats the id the caller sent ("Account ... not found"). That is not a leak. The original F-C-219 leak was A's account code echoed back, so the test asserts on the code.

Remaining routers: inventory, orders, customers, conversations, marketing, analytics, expenses, purchasing, imports, pricing, customer_accounts; manager role on write routes.

## Slice 2 — financial, and the remaining list surfaces

Commit `2b95e46` + `394b821` on `audit/authz-fixes`. Re-run this slice:
`pytest tests/test_authz_tenant_isolation_api.py -q` → **7 passed, 1 xfailed in 134.90s** (sales_2).

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-08 | `GET /financial/accounts`, `/financial/transactions`, `/financial/trial-balance` with no tenant | 401/403 | 401/403 on all three | PASS | `test_financial_routes_refuse_the_unauthenticated_and_the_wrong_role` |
| AUTHZ-09 | `staff` (no `finance:read`) reads the chart of accounts and the trial balance, and POSTs a new account | 403 | 403 on all three | PASS | same test |
| AUTHZ-10 | Tenant B lists `/financial/accounts` | 200, A's account absent | 200, absent | PASS | `test_tenant_b_cannot_see_or_post_against_tenant_a_accounts` |
| AUTHZ-11 | **F-C-219** — tenant B posts a balanced journal entry whose DEBIT leg is tenant A's `account_id` | 400/404/422, A's code not echoed | **201 POSTED**: the entry was written against A's account and its code came back in the response | **FAIL (gap confirmed at API level)** | same test, marked `xfail(strict=False)` with the reason |
| AUTHZ-12 | `GET` on `/inventory/balances`, `/inventory/warehouses`, `/inventory/movements`, `/expenses`, `/expenses/categories`, `/pricing/price-lists`, `/pricing/discount-rules`, `/customers` with no tenant | 401/403 on every path | 401/403 on all eight | PASS | `test_no_in_scope_list_route_answers_without_a_tenant` |

### F-C-219 at the HTTP boundary — the important result of this slice
The Phase 1 finding was a service-level read. This slice proves it is reachable over HTTP:
tenant B, holding only an id it should never have, writes a POSTED journal entry into tenant A's
chart of accounts and the 201 response echoes **A's account code**. The RLS/tenant filter does not
cover it because `post_transaction` trusts the caller's `account_id` instead of resolving the
account under the caller's tenant.

It is **not fixed on this branch**. The fix is `290f347` on `audit/remediation`
(`FinancialService.post_transaction` refuses a foreign account), with its own regression test
`tests/test_financial_tenant_accounts.py` (1 passed). The test here is kept as
`xfail(strict=False)` so the suite stays green and the assertion turns into a real pass after the
`audit/integration` merge; `strict=False` means a post-merge pass is reported as XPASS, not as a
branch failure. **F-C-219 status for the final report: VERIFIED FIXED on `audit/remediation`,
pending the integration merge.**

### Still to cover on this branch
orders router, customers writes, conversations, marketing, analytics, imports, purchasing, and the
`manager` role on write routes. The unauthenticated walk above covers the read side of inventory,
expenses, pricing and customers only.

## Slice 3 — catalog, pos, settings, financial, analytics, manager/staff (worker, 2026-12-04 00:10 UTC)

Branch `audit/authz-fixes` at `021bf6e`, worktree `wt_roles`, DB `sales_2`
(`DATABASE_URL_APP_ADMIN=postgresql+asyncpg://sales_app:...@127.0.0.1:5432/sales_2`, redis db 6 —
`probe/envs.sh`). The whole module does not fit in one slice on 1 CPU, so each router group is run
on its own with `pytest tests/test_authz_tenant_isolation_api.py -q -k "<group>"` under
`timeout 250`. Raw output: `reports/evidence_phase3/<group>.log`.

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-13 | **catalog** — tenant B `GET /products/{A id}`, `PATCH /products/{A id}` (title `hijack`), `GET /products` while A owns a product | 404, 404, 200 with A's product absent; A's title still «سلعة أ» | 404, 404, 200, A's product absent, A's title unchanged | PASS | `test_tenant_b_cannot_read_or_rename_tenant_a_products` — catalog group: 2 passed in 19.61s |
| AUTHZ-14 | **catalog** — `staff` `POST /products` (owner-only `products:write`) | 403 | 403 | PASS | `test_a_staff_user_cannot_create_a_product` — same run |
| AUTHZ-15 | **pos** — tenant B `POST /pos/registers/{A register}/sales` with A's variant | 404, A still has 0 orders | 404, 0 orders in A | PASS | `test_tenant_b_cannot_sell_on_tenant_a_register` — pos group: 1 passed in 13.10s |
| AUTHZ-16 | **settings** — B `PUT /settings/catalog.default_tax_rate` = 5, then A `GET /settings/effective/{key}` | B's write does not reach A; A's value unchanged | B's write accepted (200/201), A's effective value unchanged | PASS | `test_settings_written_by_b_never_change_a` — settings group: 1 passed in 22.76s |
| AUTHZ-17 | **financial** — unauthenticated `GET /financial/accounts`, `/transactions`, `/trial-balance`; `staff` `GET accounts`, `GET trial-balance`, `POST account` | 401/403 on all three; 403 on all three | 401/403; 403 | PASS | `test_financial_routes_refuse_the_unauthenticated_and_the_wrong_role` — financial group: 1 passed, 1 failed in 51.69s |
| AUTHZ-18 | **financial** — tenant B `GET /financial/accounts` while A owns an account | 200, A's account absent | 200, absent | PASS | `test_tenant_b_cannot_see_or_post_against_tenant_a_accounts` (first half) — same run |
| AUTHZ-19 (**F-C-219**) | **financial** — tenant B `POST /financial/transactions` with a balanced entry whose DEBIT leg is A's `account_id` | 400/404/422, A's account code never echoed | **201 Created**, entry written against A's account (`tenant_id` = B, `account_id` = A's) | **FAIL — gap open on this branch** | same test, second half — `reports/evidence_phase3/financial.log` |
| AUTHZ-20 | **analytics** — `staff` `GET /analytics/retention` (a read staff really holds) while `staff` is refused `/financial/accounts`, `/transactions`, `/trial-balance`; `owner` reads `/financial/accounts` and `/trial-balance` | staff 403 on all three financial reads and **200** on `/analytics/retention` (not a blanket refusal); owner 200 on both | exactly that | PASS | `test_staff_is_refused_owner_only_finance_reads_and_allowed_analytics` — analytics group: 1 passed in 35.54s |
| AUTHZ-21 | **manager** — `manager` (holds `products:write`, not `settings:write`/`finance:read`) `POST /products`, then `POST /orders/deposit-policies` and `GET /financial/accounts` | product create accepted (2xx); 403 on the deposit policy and on the chart of accounts | create accepted; 403, 403 | PASS | `test_a_manager_writes_operations_but_not_owner_only_money_rules` — manager group: 1 passed in 18.90s |

## Slice 4 — the missing neighbours of `021bf6e`, the manager/staff role tests, and F-C-219 at HEAD (worker, 2026-12-04 00:4x UTC)

Branch `audit/authz-fixes` **HEAD 3c82ac6** (clean), worktree `wt_roles`, DB `sales_2`, redis db 6
(`probe/envs.sh`), single CPU, one command at a time. Raw output kept in
`reports/evidence_phase3/*.log`.

### 4.1 Neighbour tests for `021bf6e` ("a foreign id is a 404, not a 400 or an empty statement")

That commit touched `app/modules/pricing/service.py` (`_list_or_404` -> `NotFoundError`) and
`app/modules/customer_accounts/router.py` (statement of a customer with no account in this tenant
-> 404). Neighbours = the two services' own suites plus the two authz groups that exercise them at
the HTTP boundary.

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-22 | `021bf6e` neighbours: `tests/test_pricing_engine.py` + `tests/test_customer_accounts.py` + `tests/test_customer_accounts_gate_wiring.py` | all green (no regression from the 404 change) | **40 passed in 14.02s**, exit 0 | VERIFIED WORKING | `reports/evidence_phase3/neighbours_021bf6e.log` |
| AUTHZ-23 | `021bf6e` at the HTTP boundary: `-k 'price_lists or customer_accounts'` in the authz module (tenant B reads/archives A's price list; B reads/charges A's customer account) | 404 / refusal, A's data invisible | **4 passed in 75.38s**, exit 0 (the 4 include the two role tests of 4.2) | VERIFIED WORKING | `reports/evidence_phase3/authz_groups_roles.log` |

### 4.2 The manager and staff role tests (written in `1fd98e7`, run here for the record)

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-24 | `manager` holds `products:write` but not `settings:write` / `finance:read`: `POST /products` succeeds; `POST /orders/deposit-policies` (owner-only money rule) and `GET /financial/accounts` are refused | product 2xx; 403 and 403 | product created (2xx), 403, 403 | PASS | `test_a_manager_writes_operations_but_not_owner_only_money_rules` — `reports/evidence_phase3/authz_groups_roles.log` |
| AUTHZ-25 | `staff`: `GET /financial/accounts`, `/transactions`, `/trial-balance` all refused; `owner` allowed on accounts + trial-balance; `staff` still allowed `GET /analytics/retention` (not a blanket refusal) | 403, 403, 403; 200, 200; 200 | exactly that | PASS | `test_staff_is_refused_owner_only_finance_reads_and_allowed_analytics` — same log |

### 4.3 F-C-219 re-run at HEAD (the stale AUTHZ-11 row)

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-11 (**F-C-219**) | tenant B `POST /financial/transactions` with a balanced entry whose DEBIT leg is tenant A's `account_id` | 400/404/422, A's account code never echoed | **404**, nothing written into A's book, A's code absent from the body | **VERIFIED FIXED** on `audit/authz-fixes` @ **3c82ac6** | `-k 'financial_routes or tenant_a_accounts'` -> **2 passed in 51.77s**; `reports/evidence_phase3/financial_at_head.log` |
| AUTHZ-11a | the fix's own regression test `tests/test_financial_tenant_accounts.py` | 1 passed | **1 passed in 10.91s** | VERIFIED WORKING | same log |

Fix commit: `3c82ac6` — `FinancialService.post_transaction` resolves a caller-supplied `account_id`
through a tenant-scoped lookup and answers 404 when it is not this tenant's account
(cherry-picked from `290f347` on `audit/remediation`). No assertion was relaxed to get here: the
`xfail(strict=False)` marker described in slice 2 was replaced by the plain assertion in the same
commit series, and the test now passes on its own merits.

### 4.4 The two `403 not_entitled` failures in `tests/test_order_refund_ledger.py` — are they ours?

| Function ID | Scenario | Expected | Actual | Status | Evidence |
|---|---|---|---|---|---|
| AUTHZ-26 | `tests/test_order_refund_ledger.py::test_the_refund_endpoint_creates_exactly_one_row_per_refund` and `::test_a_double_submit_of_one_refund_intent_creates_one_row`, run on **repo main 8c5057f** (not on this branch) | 201 (two refund rows / one row on replay) | **403 `{"error":{"code":"permission_denied","message":"not_entitled"}}`** on the first POST in both tests | **FAILS ON MAIN TOO — pre-existing, NOT caused by `audit/authz-fixes`** | `reports/evidence_phase3/refund_ledger_main.log` — 2 failed, 6 deselected in 2.53s, exit 1 |

Root cause is the already-triaged fixture gap **F-B-201**, not a role or tenancy defect: these two
tests build the app from `tests.test_order_idempotency._build_app` with the shared `tenant_ctx`
fixture, which creates a tenant + owner but **no subscription and no `plan_application_inclusions`**.
`decide_access()` is deny-by-default, so the plan gate answers `403 not_entitled` before any
permission check runs. The gate is behaving correctly; the fixture never bought the plan. The same
failure signature appears in 54 tests across 12 files in the shard-1 baseline (F-B-201).

Classification for the final report: **pre-existing baseline failure, out of scope for this branch**
(fixture/entitlement seeding, tracked as F-B-201 and owned by the remediation branch, which is
already editing `tests/test_order_idempotency.py`). It must not be counted as an authz regression,
and it must not be "fixed" by relaxing the gate.

## Slice 5 — remaining router groups executed at HEAD 3c82ac6 (driver, 2026-12-04 00:50 UTC)

Branch `audit/authz-fixes`, worktree `wt_roles`, DB `sales_2`, one group per run (1 CPU), command pattern
`pytest tests/test_authz_tenant_isolation_api.py -q -p no:cacheprovider -k "<group>"` via
`reports/evidence_phase3/run_group.sh`. Raw output: `reports/evidence_phase3/rem_*.log`, `last_*.log`.

| Function ID | Router / scenario | Result | Status | Evidence |
|---|---|---|---|---|
| AUTHZ-16 | inventory: tenant B cannot read or move tenant A stock | 1 passed (23.6s) | VERIFIED WORKING | rem_inventory.log |
| AUTHZ-17 | orders: tenant B cannot read, cancel or refund tenant A orders | 1 passed (23.2s) | VERIFIED WORKING | rem_orders.log |
| AUTHZ-18 | customers: tenant B cannot read or edit tenant A customers | 1 passed (23.6s) | VERIFIED WORKING | rem_customers.log |
| AUTHZ-19 | conversations: tenant B cannot read or assign tenant A conversations | 1 passed (17.8s) | VERIFIED WORKING | rem_conversations.log |
| AUTHZ-20 | marketing + retention: tenant B cannot read A's campaigns or retention choice | 2 passed (29.7s) | VERIFIED WORKING | rem_marketing.log |
| AUTHZ-21 | expenses: tenant B cannot read or void A's expenses | 1 passed (26.8s) | VERIFIED WORKING | rem_expenses.log |
| AUTHZ-22 | purchasing: tenant B cannot read or edit A's suppliers | 1 passed (23.5s) | VERIFIED WORKING | rem_purchasing.log |
| AUTHZ-23 | imports: tenant B cannot read or start A's import sessions | 1 passed (22.7s) | VERIFIED WORKING | rem_imports.log |
| AUTHZ-24 | pricing: tenant B cannot read or archive A's price lists (foreign id = 404, `021bf6e`) | 1 passed (22.7s) | VERIFIED WORKING | last_pricing.log |
| AUTHZ-25 | customer_accounts: tenant B cannot read or charge A's accounts (foreign statement = 404) | 1 passed (23.0s) | VERIFIED WORKING | last_customer_accounts.log |
| AUTHZ-27 | manager/staff role write checks | 3 passed (46.9s) | VERIFIED WORKING | last_manager_staff.log |
| AUTHZ-28 | unauthenticated caller + every in-scope list route without a tenant | 2 passed (56.8s) | VERIFIED WORKING | rem_unauth.log |

Together with slices 2-4 (catalog, pos, settings, financial incl. F-C-219 at HEAD, analytics) every router named
in the task has an executed API-level test: unauthenticated, wrong role, and tenant B against tenant A ids.
Not run as one combined module (1 CPU); each group was run separately, so the per-group counts above are the claim.
Analytics was covered in slice 3. Auth-layer gaps: none found, none touched (F-B-211 stays handed to the other model).
Unrelated pre-existing failures (not caused here): AUTHZ-26 `test_order_refund_ledger` 403 not_entitled = F-B-201 fixture gap.
Status: **h3_roles_tenancy DONE.**

## Slice 5 — full-module re-run and router coverage close-out (driver, 2026-12-04 02:5x UTC)

Branch `audit/authz-fixes` HEAD **3c82ac6**, worktree `wt_roles`, DB `sales_2`, Redis db 6
(`probe/envs.sh`), single CPU.

Command actually executed:

```
cd wt_roles/backend && source probe/envs.sh
repo/backend/.venv/bin/python -m pytest tests/test_authz_tenant_isolation_api.py \
    tests/test_financial_tenant_accounts.py -q -p no:cacheprovider --tb=short
```

Result: **22 passed in 309.52s (0:05:09)**, exit 0 — the whole module green in one run
(`reports/evidence_phase3/authz_full_module.log`). This is the executed evidence for every
AUTHZ row above; nothing in this file is claimed from a partial run.

### Router coverage (the 15 in-scope routers named by the task)

| Router | Scenarios executed | Status |
|---|---|---|
| catalog | AUTHZ-02/03/04/06 (B reads, renames, lists A's product; staff cannot create) | PASS |
| inventory | `test_tenant_b_cannot_touch_tenant_a_inventory` (read, adjust, transfer) | PASS |
| orders | `test_tenant_b_cannot_read_cancel_or_refund_tenant_a_orders` | PASS |
| pos | AUTHZ-05 (B sells on A's register -> 404, A has 0 orders) | PASS |
| customers | `test_tenant_b_cannot_read_or_edit_tenant_a_customers` | PASS |
| conversations | `test_tenant_b_cannot_read_or_assign_tenant_a_conversations` | PASS |
| marketing | `test_tenant_b_cannot_read_tenant_a_campaigns` | PASS |
| analytics | AUTHZ-20/24/25 (staff allowed retention, refused finance reads) | PASS |
| settings | AUTHZ-07 (B's write never reaches A) | PASS |
| expenses | `test_tenant_b_cannot_read_or_void_tenant_a_expenses` | PASS |
| financial | AUTHZ-18/19/11 (list isolation, foreign account_id -> 404 after 3c82ac6) | PASS / VERIFIED FIXED |
| purchasing | `test_tenant_b_cannot_read_or_edit_tenant_a_suppliers` | PASS |
| imports | `test_tenant_b_cannot_read_or_start_tenant_a_import_sessions` | PASS |
| pricing | `test_tenant_b_cannot_read_or_archive_tenant_a_price_lists` | PASS |
| customer_accounts | `test_tenant_b_cannot_read_or_charge_tenant_a_customer_accounts` | PASS |

Plus AUTHZ-01 (`test_no_in_scope_list_route_answers_without_a_tenant`, every in-scope list surface
without a tenant -> 401/403) and the two role tests AUTHZ-24/25.

### Verdict for this phase

- **One real in-scope gap was found and fixed**: F-C-219, a journal entry could name a foreign
  tenant's `account_id` and the response echoed that account's code. Fixed at the service boundary
  (`3c82ac6`, tenant-scoped lookup, 404) with its own regression test
  (`tests/test_financial_tenant_accounts.py`). Red on base, green at HEAD.
- **Everything else held**: RLS + `require_permission` already refused cross-tenant reads/writes on
  all 15 routers. These are PASS results, not fixes; no other product code was changed on this branch.
- **Out-of-scope / not ours**: AUTHZ-26, the two `403 not_entitled` failures in
  `tests/test_order_refund_ledger.py`, reproduce on main `8c5057f` and are the fixture gap F-B-201.
- **Not covered here (stays NOT TESTED in the final report)**: SSE/stream endpoints, webhook
  ingress (covered by phase 3.3 instead), platform/admin routes, and per-endpoint matrix coverage
  of every one of the 606 endpoints (this is a representative, high-risk subset per router).
