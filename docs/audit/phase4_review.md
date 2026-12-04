# PHASE 4 — Independent Adversarial Review

Goal: sales-os-full-audit. Reviewer task: h4_review. Repo `/app/conversations/6b11d896e76a175cd117099e/repo`
(main @ 8c5057f). Local sandbox only: Postgres 17 127.0.0.1:5432 (sales_1..sales_4), Redis 6379,
one CPU. Nothing pushed. Out of scope and untouched: identity/auth/mfa/security/email, and the
pre-existing uncommitted edit `wt_backend/backend/tests/security/test_customer_accounts_authz.py`.

This file is appended after every step. Statuses: VERIFIED FIXED / FIX INCOMPLETE / REGRESSION /
FALSE-POSITIVE TEST / NOT TESTED.

## 0. Branch inventory (step 1) — EXECUTED

`git branch -v` + `git log --oneline main..<branch>` + `git diff --stat main..<branch>`, run at
2026-12-04 00:4x UTC. Working trees: repo clean at 8c5057f; wt_backend, wt_e2e, wt_frontend,
wt_roles, wt_settings clean; wt_remediate clean except untracked `.audit_env.sh` and `backend/.venv`.

| Branch | HEAD | commits vs main | files | insertions/deletions |
|---|---|---|---|---|
| audit/authz-fixes | 3c82ac6 | 8 | 5 | +968 / -2 |
| audit/backend-fixes | d1482f4 | 1 | 3 | +56 / -8 |
| audit/e2e-fixes | e9afce3 | 4 | 8 | +915 / -79 |
| audit/frontend-fixes | 7fffce7 | 2 | 8 | +111 / -24 |
| audit/remediation | 03bedd4 | 15 | 33 | +1792 / -120 |
| audit/settings-fixes | 513c5c3 | 3 | 3 | +488 / -20 |

Commit list per branch (real `git log` output):

- audit/authz-fixes: 544c926, 24f63ae, 2b95e46, 394b821, 1fd98e7, 6f6e55f, 021bf6e, 3c82ac6
- audit/backend-fixes: d1482f4
- audit/e2e-fixes: ad7ee07, ae3b568, ec795eb, e9afce3
- audit/frontend-fixes: e4eaf31, 7fffce7
- audit/remediation: 4637a6e, ca5ee72, dd257db, e71c863, 290f347, 2b17cfc, 3996ead, 5534486,
  ad15d9c, 9cdc9e7, 1d2534b, c3d10b2, 7c0acdd, d96c294, d80c550, 03bedd4 (16 commits, 15 shown
  by diffstat grouping)
- audit/settings-fixes: 7c36f13, 1ae8527, 513c5c3

Cross-branch note (found while listing): **audit/remediation and audit/authz-fixes both carry a
commit titled "fix(financial): a journal entry can only touch this shop's own accounts"**
(290f347 vs 3c82ac6), and **audit/remediation and audit/backend-fixes both carry "the streamed turn
publishes its frame contract"** (2b17cfc vs d1482f4). Divergent duplicate fixes of the same finding
will conflict at integration; checked below whether the content is identical.

## 1. Red-then-green verification of the priority fixes (step 2) — EXECUTED

Method (identical for every row): a clean worktree `wt_review` on **main 8c5057f**; the branch's
test file is copied in with `git show <branch>:backend/tests/<file>`, run against **main product
code** (must FAIL = the test is not a false positive), then the fix commit's `backend/app/...` is
`git checkout <commit> -- ...` and the same file is run again (must PASS). Env: sales_3 /
redis db 7 (`.audit_env.sh`), venv `wt_remediate/backend/.venv`, `timeout 250`, one pytest at a time.

| # | Finding | test file (from branch) | on main | with fix | verdict |
|---|---|---|---|---|---|
| 1 | F-C-205/206 ZATCA signing + submission | tests/test_zatca_provider.py (audit/remediation) | **8 failed, 3 passed** (ImportError on verify_invoice_signature + 7 behavioural) | **13 passed** incl. test_einvoice_pos_integration.py | VERIFIED FIXED |
| 2 | F-C-219 financial foreign account | tests/test_financial_tenant_accounts.py (audit/authz-fixes) | **1 failed** (`test_a_journal_entry_cannot_reference_another_shops_account`) | **1 passed** | VERIFIED FIXED |
| 3 | F-C-200 return skips account lock | tests/test_customer_accounts.py | **failed** (`test_a_return_takes_the_account_row_lock_before_it_reads_the_balance`) | **24 passed** | VERIFIED FIXED |
| 4 | F-C-201 edit clears credit limit | same file | **failed** (`test_editing_an_account_without_a_credit_limit_keeps_the_limit`) | same run | VERIFIED FIXED |
| 5 | F-C-213/214 entitlements | tests/test_entitlements.py | **collection ERROR** (`ImportError: cannot import name '_CAPABILITY_APPLICATION'`) | **22 passed** | VERIFIED FIXED (weak red: see F-R-006) |

Detail — F-C-205/206 (commit 4637a6e, 4 files, +618/-56):
- crypto.py now signs the 32-byte decoded invoice hash with the device's secp256k1 key
  (`ec.ECDSA(Prehashed(SHA256))`), returns base64 DER, adds `verify_invoice_signature()`, and raises
  `ZatcaNotConfiguredError` when `credentials.private_key` is missing/unreadable/not secp256k1.
  Root cause (sha256(hash|device_serial) called a signature) is gone; the old value is not accepted
  by the verifier (`test_signature_keyed_by_device_serial_is_not_accepted`, red on main).
- provider.py `submit()` now POSTs `{invoiceHash, uuid, invoice(base64)}` to
  `{api_url}/invoices/{reporting|clearance}/single` with the CSID `Authorization: Basic` header and
  `Accept-Version: V2`; 2xx without `reportingStatus=REPORTED` / `clearanceStatus=CLEARED*` is a
  failure; 4xx → `rejected`, 5xx/transport → retryable `failed`; missing api_url/token → fail-closed
  `zatca_not_configured`; `check_status` no longer fabricates `reported`. httpx is injectable
  (`ZatcaEInvoiceProvider(http=...)`) and the tests use `MockTransport`, so no real network call.
- Side effect examined and accepted: the old code short-circuited any `api_url` containing
  "sandbox"/"test" into a fake success. That branch is gone, so a tenant configured with a sandbox
  URL now really POSTs to it and gets a real 4xx/5xx. Correct behaviour, but a staging tenant that
  relied on the fake success will start seeing `failed` — intended by the finding.
- Existing test changed, not weakened: test_einvoice_pos_integration.py asserted
  `doc.status == "reported"` for a device with no CSID (it was asserting the fabricated success).
  It now asserts `status == "failed"` and `authority_uuid is None`, and generates a real key so the
  document is genuinely signed. The assertions moved to the fail-closed contract; nothing was
  relaxed. Verified by running the branch's version (passes) and main's version (fails).
- Residual/new-surface question (SSRF): `api_url` is read from `device.credentials` and is NOT run
  through `app/core/net_guard.assert_public_url`, unlike every other outbound URL in the codebase.
  Checked the write path: `EInvoiceDevice` rows are created only by
  `EInvoiceService.get_or_create_device()` (no credentials) and there is no tenant route that writes
  `credentials` (`grep -rn api_url app/` → only config/eta/zatca). So the value is operator-set
  today → POTENTIAL only, not exploitable by a tenant. Recorded as F-R-003 (P3) with the one-line
  guard as the fix if a device-credentials route is ever added.

Detail — F-C-219 (290f347 == 3c82ac6, byte-identical patches on two branches): the body-supplied
`account_id` is now resolved with a tenant-scoped `SELECT ChartOfAccount.account_id WHERE
tenant_id = :t AND account_id = :id`, raising `NotFoundError` otherwise. Checked for another path to
the same bug: the sibling `account_code` branch already resolves through
`get_account_by_code(session, tenant_id, ...)` (tenant-scoped), and `post_transaction` is the only
place a caller-supplied account id enters. No second unvalidated path found.

Detail — F-C-200/201 (dd257db, e71c863): `open_account` uses an `_UNSET` sentinel and the router
passes `credit_limit` only when `"credit_limit" in body.model_fields_set`, so an edit that renames
the note keeps the limit while an explicit `null` still clears it; `reverse_unpaid_return` now takes
`_locked()` (SELECT … FOR UPDATE) before reading the balance and returns `None` for a customer with
no account. Both were red on main. Note (not a defect): creating an account while omitting
`credit_limit` still means "no limit", which is the documented semantic.


## 2. OPEN ITEM 1 — the 503 `idempotency_unavailable` on the derived-key POS tests (step 3) — RESOLVED

Reproduced first, at wt_review HEAD (staged audit set + untracked tests), sales_3 / redis db 7,
one pytest at a time:

```
$ pytest tests/test_pos_idempotency.py -q
FAILED tests/test_pos_idempotency.py::test_a_double_tap_without_a_key_sells_once
FAILED tests/test_pos_idempotency.py::test_two_different_carts_without_a_key_are_two_sales
FAILED tests/test_pos_idempotency.py::test_two_cashiers_selling_the_same_cart_both_sell
FAILED tests/test_pos_idempotency.py::test_the_derived_window_is_short_and_expires
4 failed, 8 passed in 13.59s
# captured stdout, first failure:
[error] idempotency_store_unavailable  error="MemoryStore.begin() got an unexpected keyword
        argument 'ttl'"  path=/api/v1/pos/registers/.../sales
```

Four failures, not two: the two named in the task plus the two other derived-key tests, all one
cause. `test_the_derived_window_is_short_and_expires` additionally died on
`AttributeError: 'MemoryStore' object has no attribute 'records'`.

### F-R-004 — the idempotency test double drifted from the store contract; every derived-key request 503'd

| field | value |
|---|---|
| title | `MemoryStore`/`SessionStore` did not accept the `ttl` the middleware passes for a server-derived key |
| category | test-infrastructure / contract drift (masqueraded as a product failure) |
| severity | P2 for the audit (four behaviour tests unusable, F-C-001 looked broken); **no production impact** |
| file:line | `backend/tests/test_order_idempotency.py:73` (`MemoryStore.begin`), `:106` (`SessionStore.begin`); product side `backend/app/core/idempotency.py:295` (`IdempotencyService.begin`), `:439` (`DbIdempotencyStore.begin`), `:697` (middleware sets `begin_kwargs["ttl"] = DERIVED_KEY_TTL`) |
| evidence | the four failures + stdout above; `git diff main..audit/*` shows `ttl` was added to the real store and the service only |
| repro | `pytest tests/test_pos_idempotency.py -q` in wt_review before the fix |
| impact | In tests only: the middleware's `except Exception` fail-closed branch turned a `TypeError` into `503 idempotency_unavailable`, so F-C-001's server-derived key could not be exercised at all — a genuine regression in that feature would have been indistinguishable from "the store is down". No production path: the real store has the argument. |
| root cause | The store's `begin()` contract gained an optional `ttl` (F-C-001, seconds-long window for a derived key). `DbIdempotencyStore` and `IdempotencyService` were updated; the two doubles in `tests/test_order_idempotency.py` were not. Nothing binds a double to the real signature, so the drift was silent until a behaviour test hit the new path — and then the fail-closed catch reported it as infrastructure, not as a bug. The derived-key tests also assume `records()`/`expire_all()` helpers the double never had. |
| fix | `MemoryStore.begin` now takes `ttl: timedelta | None = None`, stores `ttl` (seconds) and `expires_at`, and reclaims a lapsed record delete-on-claim exactly as `IdempotencyService.begin` does; added `records()` and `expire_all()` for the window/expiry assertions. `SessionStore.begin` takes `ttl` and **forwards** it to `IdempotencyService.begin` (swallowing it would give a double-tap key the 7-day retention and start refusing the next genuine sale). Added `test_store_doubles_accept_the_arguments_the_middleware_passes`, which `inspect.signature(...).bind()`s the exact client-key and derived-key call against `MemoryStore`, `SessionStore` and the real `DbIdempotencyStore`, so this class of drift now fails at test level instead of as a 503. |
| test | `tests/test_pos_idempotency.py` 12 passed (was 4 failed / 8 passed); `tests/test_pos_idempotency.py + tests/test_request_integrity.py` 48 passed; `ruff check` clean, `ruff format --check` clean on the touched file |

Red-then-green of the guard itself: `inspect.signature(Stale().begin).bind(scope=…, key=…,
request_hash=…, ttl=timedelta(seconds=10))` → `TypeError: got an unexpected keyword argument
'ttl'`, i.e. the new test fails against the pre-fix double and passes against the fixed one.

### Real store checked, not assumed (the task's "does the real signature match?")

The store is **Postgres**, not Redis — `app/core/idempotency.py:43` says so explicitly and there is
exactly one store class in the tree (`DbIdempotencyStore`, `:433`); `grep -n "redis" app/core/idempotency.py`
matches only that docstring line. There is no Redis idempotency store to compare against, so the
check was done against the store that exists, on both signature and behaviour (sales_3, real
`SessionLocal`, probe rows deleted afterwards):

| probe | result |
|---|---|
| `DbIdempotencyStore.begin(..., ttl=DERIVED_KEY_TTL)` | `new`; `expires_at - now() = 10.0 s`, const 10 s |
| `DbIdempotencyStore.begin(...)` with no `ttl` (client key) | `expires_at - now() = 7.0 days` (`KEY_TTL`) |
| same key twice while live | `new` then `in_progress` |
| `expires_at` forced 1 s into the past, then re-`begin` | `new` — delete-on-claim works on the real store |

So the product code was right and the double was wrong: **the fake was the real cause**, and it is
the fake that was fixed. Nothing was weakened, skipped or xfailed — the four tests assert the same
behaviour as before and now actually reach the route.

### Residual, recorded (not fixed here)

- **No DB-backed derived-key test.** `tests/test_order_idempotency.py::test_order_creation_is_idempotent_against_the_database`
  is the only test that drives the middleware through the real store, and it is red for the
  pre-existing F-B-207 reason below. The derived-key path is therefore verified against the real
  store only by the direct `DbIdempotencyStore` probe above, not over HTTP. POTENTIAL (P3):
  add one DB-backed POS double-tap test once the gate/session issue is integrated.
- **Fail-closed catch-all is intentional and adequately logged.** The `except Exception` at
  `app/core/idempotency.py:703` is the design (503 beats a double charge), and the log line named
  the exact `TypeError`, so this was diagnosable. Checked-no-issue; no product change made.

### F-R-005 — wt_review is a PARTIAL merge: 7 tests are red on main and stay red here

| field | value |
|---|---|
| title | the staged review set does not include the `applications/dependencies.py` fix, so the order-idempotency suites remain red |
| category | integration gap in the audit branch set (not a product defect introduced by a fix) |
| severity | P2 for the audit — any "wt_review is green" claim is false; P3 for the product (already tracked as F-B-207) |
| file:line | `backend/app/modules/applications/repository.py:87` (`tenant_operational` uses `session`), reached via `app/modules/orders/routers/_deps.py:33` → `applications/dependencies.py:82` |
| evidence | `pytest tests/test_order_idempotency.py tests/test_order_refund_ledger.py -q` on **pristine main** (`repo/backend`, sales_4): `7 failed, 6 passed`; the same 7 fail in wt_review. Traceback: `AttributeError: 'NoneType' object has no attribute 'execute'` at `repository.py:87`, and `403` in the two refund tests. |
| repro | `/tmp/run_main.sh 4 tests/test_order_idempotency.py tests/test_order_refund_ledger.py` |
| impact | The five `test_order_creation_*` tests and two refund tests cannot be used as red-then-green evidence in this worktree; the pre-existing break is documented as F-B-207 in `phase1_test_failures_C.md:191`. |
| root cause | The audit's F-B-207 fix lives on `audit/remediation` (`applications/dependencies.py:91` raises a named `RuntimeError` instead of dereferencing a `None` session). `comm -23` of `git diff --name-only main..audit/remediation -- backend/app` against `git diff --cached --name-only` in wt_review shows **7 remediation files are not staged**, including `applications/dependencies.py`, `einvoice/service.py`, `pos/eta_adapter.py`, `privacy/service.py`, and the three `ai/` files. |
| fix | Not mine to apply: the missing files belong to the remediation branch and must be integrated by whoever assembles the merge (or the tests re-run after it). Recorded so no later worker reads these 7 failures as a regression from this review. |
| test | same 7 failures with identical tracebacks on main and in wt_review → pre-existing, not caused by the idempotency fix |

### Commit bookkeeping (recorded because it changed under me)

At 00:55:15 UTC I committed the F-R-004 fix alone as `9dc9949`; `git commit` had also swept the
12 staged audit files into it, so I soft-reset it (`git reset --soft HEAD~1`, index and worktree
preserved, nothing lost) to keep the staged set intact as instructed. **5 seconds later** a
concurrent process (`audit-bot <audit@local>`) created `dabe718 "test(review): integrate the
audit/* fixes for independent verification"`, which committed the whole staged set **plus** the
F-R-004 test fix; the worktree is clean at that commit and `git show dabe718:backend/tests/test_order_idempotency.py`
contains the fix (`_lapsed`, `ttl: timedelta | None`, `records()`, `expire_all()`).
So: the F-R-004 fix is IN the tree, at `audit/review-fixes` HEAD `dabe718`, not as a separate
commit. Nothing was discarded and no staged change was reset away — verified with `git reflog`.

## 3. Per-commit re-review of every `audit/*` commit vs main (step 2) — EXECUTED (read-only)

Method: for each commit `git show <c> --stat`, then the full `backend/app` hunk and the new test,
read against the finding it names. Questions asked of each: (a) is the stated root cause the one
that produced the symptom; (b) is there another path to the same bug; (c) side effects on
callers/tests; (d) does the change open a new hole; (e) is the test red on main and does it assert
behaviour rather than implementation. Commits already covered in §1/§2 (4637a6e, dd257db, e71c863,
290f347, 3c82ac6, 9dc9949/dabe718) are not repeated.

### audit/remediation

**ca5ee72 — fix(ai): a budget refusal keeps its code (F-B-004) — VERIFIED FIXED (by inspection)**
`reserve_budget` re-raises `AIBudgetExhaustedError`/`AIBudgetFallbackRequested` before the
`except RateLimitExceededError` contention branch (`budget.py:442-449`). Root cause confirmed by
reading `_reserve_in_session`: an advisory *xact* lock is re-entrant inside the same transaction,
so a caller that already holds it passes the `pg_try_advisory_xact_lock` loop, reaches
`_on_budget_exceeded` and raises **while still holding it** — the old handler then retried on a
fresh session and waited out its own lock. No second path: the only other raiser
(`gateway.py:392`) raises outside `reserve_budget`. Side effects checked: callers that must still
see the fallback keep it (`runtime.py:1300,1333,2113`, `message_worker.py:159` all catch
`AIBudgetFallbackRequested`), and genuine contention still reaches the retry branch. New hole: none
(the re-raise adds no state). Test `test_ai_budget_refusal_is_not_retried.py` is red on main by
construction (it asserts `retries == []` and `elapsed < BUDGET_LOCK_WAIT_SECONDS`, both of which the
old code violates) and asserts the error code/retryable flag, not the implementation. Minor gap
noted, not a defect: only the `block` branch (`on_exceed="block"`) is exercised; the `fallback`
branch relies on the same one-line re-raise.

**2b17cfc — fix(ai): the streamed turn publishes its frame contract (F-B-001/002/003) — FIX
INCOMPLETE (documentation) → F-R-007.** The route now declares `response_model=SalesChatStreamFrame`
and the test asserts the OpenAPI schema has `text`/`message`/`error`. Two mismatches survive:
the `done` frame the server actually writes is `SalesChatMessageOut.model_dump()` **at top level**
(`sales.py:419,441`), not nested under `message`, and the documented 200 content is
`application/json` while the response is `StreamingResponse(media_type="text/event-stream")`
(`sales.py:486-488`). A generated client following the new document would look for a `message` key
that is never sent. No runtime effect (FastAPI does not serialise a returned `Response`), so this is
P3 documentation — recorded as F-R-007 with a red test.

**3996ead — fix(ai): the streamed sales turn answers to the product gate (F-M-200) — VERIFIED
FIXED.** `dependencies=_GATE` added to the SSE route, matching the twelve siblings. Checked for
another path: the JSON route and the stream route are the only two entries for
`/sales-chat/threads/{id}/messages*`; both now carry the gate. Side effect: a workspace without
`ai.business_intelligence` now gets 403 on the stream — intended. Test: `test_ai_contract.py`'s
route inventory does not assert the dependency; the gate wiring itself is covered by the
`test_*_gate_wiring.py` family, not by a new test here — acceptable (the fix is a 3-line
declaration, and the contract suite would fail if the route disappeared).

**5534486 — fix(billing): a campaign capability answers to the product that sells it (F-C-213) —
VERIFIED FIXED, with one behaviour change to note.** `_CAPABILITY_APPLICATION` (CanSendCampaign →
growth.marketing, CanUseVoice → ai.customer_support) + `_UNRESTRICTED_CAPABILITIES` (CanUseAPI, with
a written reason) replace the `feature is None → True` fallthrough; `can()` branches to
`application_allowed` before touching `_CAPABILITY_FEATURE`. Read the whole predicate: it still
cannot raise for the new branch (`application_allowed` returns `False` when `effective_plan_code` is
None). **Behaviour change:** campaigns/voice are now DENIED for a tenant with **no subscription row
at all** (`application_allowed` → `plan_code is None` → `False`) and for a free/lapsed plan, where
before they were allowed for everyone. That asymmetry with the counter capabilities (which stay
unrestricted when there is no row) is deliberate per the docstring but is a product decision, not a
bug fix — recorded as an observation for the owner, not a defect. `CanUseVoice` → `ai.customer_support`
is the right product only if the voice surface is sold with the assistant; checked
`plan_applications.py` and the voice routes are gated by the same assistant product.

**ad15d9c — fix(billing): a lapsed subscription falls back to the free plan (F-C-214) — VERIFIED
FIXED.** `effective_plan_code` distinguishes "row in a non-live state → FREE_PLAN_CODE" from "no row
→ None"; `check_entitlement` and `plan_channels` both use it. Checked every reader of
`get_subscription(...) is None`: `check_entitlement`, `plan_channels`, `entitlements.can`,
`billing/service` snapshot — the two that gate features now consult `effective_plan_code`; the
snapshot read is informational. No other path returns unlimited for a lapsed tenant. Side effect
accepted by the finding: an expired trial now really loses seats/agents/channels.

**9cdc9e7 — fix(einvoice): the authority is never called from a transaction that can still roll
back (F-C-209) — VERIFIED FIXED.** `issue_einvoice(defer_transmission=True)` stores the document
`signed` with `SubmissionResult(success=False, status="signed", …)` and never calls
`provider.submit`. Verified the claim that the durable path already covers it: `signed` is in
`_OPEN_STORED = ("signed","failed","rejected")` (`providers/eta/delivery.py:67`) and
`einvoice.eta_deliver` is registered every minute (`scheduler_worker.py:111`). Verified `signed` is
an allowed value of `ck_einvoice_documents_status` (`einvoice/models.py:145`). One caller changed
(`pos/eta_adapter.py:508`), and `03bedd4` walks `app/` with `ast` to keep it that way. Residual
(accepted): a document now reaches the authority up to ~60 s after the sale, so a receipt printed
before delivery shows as `signed` — that is the intended trade-off, and `deliver_device` already
handled it.

**1d2534b — fix(provision): re-grant EXECUTE on the five delivery-queue functions (F-B-006) —
VERIFIED FIXED.** Five `GRANT EXECUTE` lines added to `FUNCTION_EXECUTE_GRANTS`, which is the
documented convergence list run by provision.py. Checked the signatures against the migrations
(`claim_invitation_delivery()`, `finish_invitation_delivery(uuid, boolean, text, integer)`,
`enqueue_security_notice(uuid, uuid, text, text, text, text)`, `claim_security_notice()`,
`finish_security_notice(uuid, boolean, text, integer)`) — they match. The whitespace normalisation
in the guard test is a test-only change and is correct (one migration wraps a long signature).
Not verified by execution in this worktree (needs a fresh provision run); the guard test is the
evidence.

**7c0acdd — fix(orders): the gate names a missing session (F-B-207) — FIX INCOMPLETE on its own;
completed by ad7ee07.** `workspace_gate` now raises a named `RuntimeError` before `gather_facts`,
which converts a confusing `AttributeError` into a diagnosable one but does **not** make the
DB-free tests pass. The actual repair is `ad7ee07` (test harness seeds the entitlement and supplies
a session) + `c3d10b2` (fixture). Both must be merged for the 5 `test_order_creation_*` tests to go
green; that is exactly what §1 step 1 re-runs. `test_orders_gate_wiring.py` is a real addition (it
pins that each orders route still carries the gate, so a test override cannot hide a lost gate).

**c3d10b2 — fix(tests): an order is written with its customer, not NULL (F-B-208) — FALSE-POSITIVE
TEST, fixed.** Confirmed from the model/migrations that `orders.customer_id` has been NOT NULL
since the stage-1 schema and that both production writers supply it (POS resolves the walk-in
customer). The fixture was the only wrong side; it now creates the walk-in row and imports the
customers models so the FK target exists. New test pins the invariant. No product change needed —
correct call.

**d96c294 — test(assistant): pin the scope guard's promise (F-B-202) — FALSE-POSITIVE TEST,
fixed.** The stale copy asserted the pre-8c5057f dialect (`مش من شغلي`); it now asserts the promise
(`أرقام متجرك`) and that the reply ends in a question. Test-only; behaviour unchanged. Adequate.

**d80c550 — fix(privacy): erasure destroys the identifying columns (F-M-301) — VERIFIED FIXED,
one side effect to record.** Step 1 now overwrites `name/phone/email/extra`, deletes
`customer_identities` / `addresses` / `notes` and nulls `orders.shipping_address`, each with a row
count in the report. Checked for breakage: `phone` is nullable and the unique constraint is
`(tenant_id, phone)`, so `None` frees the slot and two erased rows both named `[deleted]` do not
collide; `customer_identities.customer_id` has `ondelete=CASCADE` and nothing FKs *to* it; the
`search_ts` generated column is recomputed from the cleared columns. **Side effect recorded:**
nulling `orders.shipping_address` destroys the buyer address on fiscal documents that e-invoice
retention rules normally require for years — a legal-retention tension the owner must decide, not a
code bug (P3, recorded in F-R-008's notes, no fix attempted). Test asserts each store is empty after
the erase and is red on main (name still `Nour Hassan`).

**03bedd4 — test(einvoice): pin every production caller to deferred transmission (F-C-209) —
VERIFIED (good guard test).** AST walk over `app/` fails with `file:line` for any `issue_einvoice`
call without `defer_transmission=True`; proved red by removing the keyword. This is the right shape
for "one production caller" invariants and closes the "another path to the same bug" question.

### audit/authz-fixes (544c926, 24f63ae, 2b95e46, 394b821, 1fd98e7, 6f6e55f)

Six test-only commits adding `tests/test_authz_tenant_isolation_api.py` (864 lines) and
`tests/test_financial_tenant_accounts.py`. Read the assertions: tenant B is refused at the HTTP
boundary (403/404, never 200) on customers, orders, inventory, financial, marketing, retention,
expenses and pricing list surfaces, and a payment into tenant A's account is refused **without a
balance figure** in the body. They assert status codes and the absence of tenant A's data, not
internal call shapes — the right level. One assertion is deliberately loose (see 021bf6e below).

**021bf6e — fix(authz): a foreign id is a 404, not a 400 or an empty statement (F-C-3xx) —
VERIFIED FIXED, with a P3 note.** `pricing._list_or_404` now raises `NotFoundError` (404) instead of
`ValidationError` (400) for missing/foreign; `customer_accounts` `GET /{customer_id}/statement`
returns 404 for a customer with no account in this tenant instead of `200 []`. Both are real
information leaks closed. **P3 note:** the same commit relaxes the authz test to accept "the
module's own 409" for a payment into a foreign account. A 409 there is an existence oracle that
distinguishes "foreign account exists" from "no such account" (404) — the tests were made to pass
around the module's error choice rather than the module being aligned to 404. Not exploitable for
data (nothing is returned) and not worth blocking the phase, but it is a genuine (small) weakening
introduced by a test commit. Recorded, no fix.

**3c82ac6 — fix(financial): a journal entry can only touch this shop's own accounts — VERIFIED
FIXED** (same patch as 290f347; see §1). Merge note: because the two branches carry the same patch
with different parents, the integration must not apply it twice. Verified by hashing the patch BODY
of each commit (`git diff <c>^ <c> -- backend/app`, `+/-` lines only, headers stripped): both are
`c10c69e081c9`, one file (`financial/service.py`). Note that a plain `git diff 290f347 3c82ac6 --
backend/app` is NOT empty (637 lines) because the two commit trees differ everywhere else — the
comparison has to be patch-to-patch, not tree-to-tree.

### audit/e2e-fixes

**ad7ee07 — test(e2e): seed the entitlement and bypass the DB gate in harnesses (F-B-201/207) —
VERIFIED (harness repair, 2 test files, +25/-1).** It seeds the real `retail.core` purchase in
`test_pos_sale_http.py` via the repo's own `entitle_retail_core()` (the gate still runs) and, for
the DB-free cases, overrides `orders/routers/_deps._sales_gate` in `_build_app` — the same contained
pattern the sales-chat contract suite already uses (c29d2d6). This is the commit that makes the
idempotency suites runnable. Legitimate — the gate has its own wiring test (7c0acdd) — but it
means the 5 order-idempotency tests no longer cover "the gate is present"; that coverage moved to
`test_orders_gate_wiring.py`, which is the correct split.

**ae3b568 — fix(pos): a double tap without an Idempotency-Key sells once (F-C-001) — VERIFIED
FIXED in mechanism; adversarial gaps found in step 3 (F-R-009, F-R-010).** Reviewed in full because
it is the centre of step 3. The derived key is
`sha256(tenant, user, METHOD, path, body_hash)` bound to the **signature-verified** bearer token
(`_principal_from_headers` → `decode_token`, `type == "access"`), so two cashiers or two carts are
two keys and an unauthenticated caller gets no key at all (the route's own auth then answers).
`DERIVED_KEY_TTL = 10 s` is passed as `ttl` to `begin` and only for a derived key; a client-supplied
key keeps `KEY_TTL` (7 days) — verified in `_expiry(ttl)` and in `DbIdempotencyStore.begin`. Two
gaps found by reading, both reproduced as tests in step 3: (1) the key is only minted when an
`Authorization: Bearer` header is present, so a cookie-authenticated client gets **no** protection;
(2) the 10 s window starts at `begin`, so a first sale that takes longer than 10 s re-opens the
double-sell window. Also noted: the record's `scope` includes the client IP, so a retry from a
different egress IP is a different row.

**ec795eb — fix(imports): a 0-row batch never completes a session with pending rows (F-C-226) —
VERIFIED FIXED.** `remaining == 0` is now the only completion condition; `taken == 0` with rows
pending queues a follow-up and is bounded by `MAX_EMPTY_BATCHES = 5`, after which the session fails
with `stats.reason`. Checked the counter's lifecycle: `empty_batches` is popped on completion so a
resumed session does not inherit a spent budget. Tests are behavioural (twin-run, loud failure).

**e9afce3 — fix(scheduler): claim a due job in its own committed transaction (F-M-101) — VERIFIED
FIXED.** Two-phase `_poll_once`: phase 1 commits the claim (`processing`, `attempts+1`) before any
handler runs; phase 2 runs each job in its own transaction. `_reclaim_stale` uses
`STALE_PROCESSING_AFTER = 15 min` on `updated_at`. Residual (documented in the code): a handler
that legitimately runs longer than 15 minutes would be reclaimed and could run twice — the code
states every handler is an idempotent sweep. `_drain_tenant` keeps the old single-transaction shape
for tests, sharing `_claim_due`/`_run_claimed`, so the two paths cannot drift.

### audit/settings-fixes

**513c5c3 — test(settings): registry count ratchet 134 → 135 (F-M-300) — VERIFIED (test-only).**
`pos.payment_methods` really is in the registry and the docs really said 134; the ratchet is the
right place to record it. **1ae8527** aligns the master spec (16 rows) and records 4 open decisions
— docs only, checked the numbers against `REGISTRY`. **7c36f13** adds
`test_settings_phase3_matrix.py` (417 lines) exercising every in-scope key over the API with restart
persistence; it asserts observable behaviour per key, not the resolver. All three are additive.

### audit/frontend-fixes

**e4eaf31 — fix(settings): four screens call the paths the routers register (F-F-001..004) —
VERIFIED FIXED.** Paths corrected to the mounted prefixes; `backendApiPaths.guard.test.js` reads the
panel sources and pins each string, so drift fails a test. Checked the router prefixes in
`app/modules/catalog/router.py` and `identity` — the new strings match.
**7fffce7 — fix(cashier): a failed settings load shows the error; void-expense asks for
inventory:write (F-F-010/012) — VERIFIED FIXED.** The `isLoading || !draft` condition made the error
branch unreachable (a failed query never sets a draft); now `loadError` is checked first. The void
button permission now matches `expenses/router.py` (`inventory:write`). Frontend only.

### audit/backend-fixes

**d1482f4 — fix(ai): the streamed turn publishes its frame contract — DUPLICATE of 2b17cfc**
(same patch, cherry-picked: patch-body hash `182f157d6520` on both, same two files). No separate
finding; merge must not double-apply it.

### Cross-branch duplicate patches (merge hazard)

- `290f347` (remediation) == `3c82ac6` (authz-fixes): identical `financial/service.py` patch.
- `2b17cfc` (remediation) == `d1482f4` (backend-fixes): identical `ai/` patch.
- `ai/chat/schemas.py` + `ai/routers/sales.py` are therefore touched by both branches with the same
  content — a `--no-ff` merge of both will present them as conflicts with identical sides.

## 4. ruff check + ruff format --check on `app tests scripts` (step 4) — EXECUTED

Tool: `wt_remediate/backend/.venv/bin/ruff --version` → **ruff 0.17.6** (installed; the venv is
shared because `wt_review` has no `.venv` of its own). Run in `wt_review/backend` (audit/review-fixes
@ dabe718) and, for the baseline, in `repo/backend` (pristine main @ 8c5057f), same tool, same args.

| tree | `ruff check app tests scripts` | `ruff format --check app tests scripts` |
|---|---|---|
| main 8c5057f | **40 errors** (22 auto-fixable) | **51 files would be reformatted**, 1816 already formatted |
| wt_review dabe718 | **43 errors** (23 auto-fixable) | **56 files would be reformatted**, 1814 already formatted |

So the baseline is NOT clean (this is pre-existing, mostly in `app/modules/identity/**` and
`tests/security/conftest.py`, which are out of scope and were not touched). The honest statement is:
**neither main nor the review branch passes `ruff check` or `ruff format --check`; the audit
branches add 3 new check errors and 5 new format offenders.** Computed by diffing the two
`--output-format=concise` file:line:code lists (`comm -13`), so this is not an estimate:

NEW `ruff check` errors introduced by the audit branches (all in-scope, all trivially fixable):
| file | code | introduced by |
|---|---|---|
| `app/modules/billing/service.py` | I001 import block un-sorted | 5534486 |
| `app/modules/einvoice/providers/zatca/provider.py` | E501 line too long (104 > 100) | 4637a6e |
| `tests/test_entitlements.py` | E501 line too long (105 > 100) | 5534486/ad15d9c tests |

NEW `ruff format --check` offenders: `app/modules/billing/services/entitlements.py`,
`tests/test_customer_accounts.py`, `tests/test_financial_tenant_accounts.py`,
`tests/test_scheduler_two_phase_claim.py`, `tests/test_zatca_provider.py`.

Recorded as **F-R-011** (P3, hygiene) and fixed on audit/review-fixes after the regression run
released the worktree (a formatter rewrite under a live pytest would corrupt the run).
