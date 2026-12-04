# Phase 1 — Backend test triage, part C (shard_1 close-out, bounded)

Scope: shard_1 only (it is the only shard that finished). Read-only: no repo change, no
uncommitted edit in `repo/` or `wt_backend/` was touched.

## Method actually used
1. shard_1 tail gives the authoritative summary: `96 failed, 3187 passed, 24 skipped, 20
   warnings in 2337.50s (0:38:57)`.
2. The run used `--tb=line`, so the `=== FAILURES ===` section holds **one line per failure**
   (`path:line: ExcType: msg`). Extracted those 95 lines and paired them **positionally** with
   the 96 `FAILED <nodeid>` lines. pytest emits both in execution order, so pairing is exact
   except for a one-line drift at the very tail (96 FAILED vs 95 tb lines — one failure printed
   no line of its own; it is `test_voice_inbound.py::test_transcription_is_blocked_when_the_budget_is_exhausted`,
   whose tb line is the asyncpg "Event loop is closed" blob).
   **No `--collect-only` position mapping was needed for shard_1** (the finished run already
   names every node ID) — the part-A method is only required for shard_2/3/4, which never
   finished.
3. One representative test per group re-run to confirm, with env from `env.sh` overridden to
   `sales_1` / redis db 5 as instructed, from `repo/backend`:
   `.venv/bin/python -m pytest <file> -x -q --tb=short -p no:cacheprovider --timeout=90`.
   Only **one** group got its confirmation run inside the 12-minute box
   (`not_entitled`, the largest, 53 tests). The remaining groups are evidenced by the shard's
   own `--tb=line` line plus the captured request/stdout context in `shard_1.txt`; where a
   group was not re-run this is stated in its entry.

## Failing files in shard_1 (96 failures / 28 files)
| file | F |
|---|---|
| tests/test_sales_chat_titles_real.py | 13 |
| tests/assistant/test_scope_guard.py | 12 |
| tests/test_pos_prescription.py | 10 |
| tests/test_imports_image_zip.py | 8 |
| tests/test_pos_sale_note.py | 5 |
| tests/test_order_shipping_event.py | 5 |
| tests/test_order_idempotency.py | 5 |
| tests/test_product_season.py | 4 |
| tests/test_pos_return_audit_and_day_holder.py | 4 |
| tests/test_sales_chat_real_transaction.py | 3 |
| tests/test_pos_profile_read_access.py | 3 |
| tests/assistant/test_empty_window_reports_the_record.py | 3 |
| tests/test_p3_settings_wiring.py | 2 |
| tests/test_owner_memory_chat_e2e.py | 2 |
| tests/test_migrations.py | 2 |
| tests/test_catalog_sku_counter.py | 2 |
| tests/test_ai_budget_lock_self_contention.py | 2 |
| tests/test_whatsapp_template_send_components.py, test_voice_inbound.py, test_si_tool_choice_hints.py, test_si_rewrite_after_rejection.py, test_si_held_message_is_answered_by_the_model.py, test_si_data_recorded_attached.py, test_repo_hygiene.py, test_marketing_gate_wiring.py, test_imports_customers.py, test_ai_runtime.py, test_ai_chat_title_off_path.py | 1 each |

Error-line histogram (positional pairing): not_entitled 37 · scope_guard copy 12 ·
`assert 403 == 201` 6 · `NoneType.execute` 5 · `assert (403 == 201)` 4 ·
`orders.customer_id` NOT NULL 3 · `KeyError: 'stats'` 3 · rest 1–2 each.

---

## Grouped findings

### F-B-201 — Every route behind the applications gate answers `403 not_entitled` for a tenant created by the shared `tenant_ctx` fixture
- Severity: **P2** (54 tests; blocks POS/orders/catalog/import/assistant coverage wholesale)
- File:line: `tests/conftest.py:171-192` (`tenant_ctx`), gate at
  `app/modules/applications/access.py:90`, inclusions written only from
  `app/modules/billing/services/subscriptions.py:75-77` (`seed_plan_inclusions`)
- Evidence (confirmed by representative re-run, `-x -q --tb=short`, sales_1 / redis 5):
  ```
  tests/test_pos_profile_read_access.py:57: in test_every_till_role_can_read_profiles
      assert resp.status_code == 200, (role, path, resp.text)
  E   AssertionError: ('staff', '/api/v1/pos/profiles', '{"error":{"code":"permission_denied","message":"not_entitled","retryable":false,"request_id":"f54f73db8fb4469b"}}')
  E   assert 403 == 200
  {"method": "GET", "path": "/api/v1/pos/profiles", "status": 403, ...}
  1 failed in 18.00s
  ```
  shard_1 shows the same body from every affected surface, e.g.
  `test_pos_prescription.py:72 → POST /api/v1/pos/registers/…/sales 403`, and the assertion
  forms `assert 403 == 201` (6), `assert (403 == 201)` (4), `assert 403 == 400`,
  `assert 403 == 422`, `assert (403 == 200)` are the *same* 403 seen through tests that expected
  a validation code. `KeyError: 'stats'` (3, `test_imports_image_zip.py:168/182/198`) and
  `KeyError: 'grand_total'` (1, `test_pos_sale_note.py`) are downstream of it — the 403 body has
  no `stats`/`grand_total` key.
- Root cause: `tenant_ctx` creates tenant + owner + membership but **no subscription and no
  `plan_application_inclusions` rows**. `decide_access()` is deny-by-default and returns
  `not_entitled` when the key is absent from `entitled_applications`
  (`access.py:88-90`). Inclusion rows are only written by `seed_plan_inclusions`, which has
  exactly one caller — subscription start (`subscriptions.py:77`) — plus the backfill migration
  `fe2026112708_plans_include_their_applications.py`, which runs before the fixture's tenant
  exists. Nothing in `tests/conftest.py` or `tests/fixtures/` seeds inclusions (grep for
  `plan_application_inclusions` under `tests/` hits only `test_plan_applications.py`).
- Classification: **stale test / fixture seed gap** (the gate is behaving as designed for a
  tenant with no inclusions). Note the same absence in production is precisely the outage
  described in `app/core/plan_applications.py:1-10` and `applications/inclusions.py:1-8`
  ("every workspace was refused its own core: the live dashboard answered `not_entitled` for a
  shop that had been selling the day before"), so a defensive fallback to
  `inclusions_for(plan_code)` when an account has *no* inclusion rows at all is worth a
  product-side discussion — but the test-side defect is the fixture.
- Proposed fix: seed inclusions in `tenant_ctx` (or an autouse fixture on the POS/orders
  tests): `await seed_plan_inclusions(db, tenant_id=tenant.tenant_id, plan_code="starter")`
  plus the `plan_application_inclusions` rows, or attach a `Subscription` on `starter` through
  `billing/services/subscriptions.py` so the same code path runs as in production. Do **not**
  relax the gate.
- Count affected: **54** (37 direct `not_entitled` + 6 `assert 403 == 201` + 4 `assert (403 == 201)`
  + 1 `403 == 400` + 1 `403 == 422` + 1 `403 == 200` + 3 `KeyError: 'stats'` + 1 `KeyError: 'grand_total'`). Files: test_pos_prescription 10, test_sales_chat_titles_real ≥10,
  test_pos_sale_note 3, test_imports_image_zip 7, test_order_shipping_event 3,
  test_pos_return_audit_and_day_holder 4, test_product_season 4, test_sales_chat_real_transaction 3,
  test_pos_profile_read_access 3, test_catalog_sku_counter 2, test_order_idempotency 2,
  test_imports_customers 1.

### F-B-202 — `test_scope_guard` asserts Egyptian-dialect refusal phrases the product no longer emits
- Severity: P3 (copy/tone drift, 12 tests, one root cause)
- File:line: `tests/assistant/test_scope_guard.py:36` and `:53`
- Evidence (12 identical assertion pairs in `shard_1.txt`):
  `assert 'مش من شغلي' in 'هذا خارج نطاق عملي — أنا أقرأ أرقام متجرك فقط: المبيعات والمخزون والعملاء والخزينة. هل تريد أن أعرض لك مبيعات اليوم؟'`
  and `assert 'مش بقدر' in 'لا أستطيع تحويل الأموال أو إرسالها — أنا أقرأ أرقام متجرك فقط. هل تريد أن أعرض لك إجمالي ما تم تحصيله اليوم؟'`
- Root cause: the scope-guard refusal copy was rewritten to MSA; the test pins the older
  Egyptian-dialect substrings. The refusal *behaviour* is correct in all 12 cases (the ask is
  refused, no model call), only the wording differs. Not re-run individually (time box); the
  `--tb=line` text is unambiguous and identical 12×.
- Classification: **stale test** (copy assertion), unless the product's tone-of-voice contract
  for the assistant is Egyptian dialect — in which case it is a **product copy regression**.
  Needs the owning author's intent; recommend asserting on the structured refusal reason
  (e.g. `refusal == "out_of_scope"`) instead of a dialect substring.
- Proposed fix: assert the refusal reason/code, not the prose; or update the expected substrings
  to the current MSA copy.
- Count: **12** (`test_creative_asks_are_refused_without_a_model_call` ×8,
  `test_money_movement_is_refused` ×4).

### F-B-203 — `test_repo_hygiene` : 18 top-level docs absent from `docs/README.md`, and `ruff` is not installed
- Severity: P3 (docs index + tooling, 1 test)
- File:line: `tests/test_repo_hygiene.py:120`-ish (assertion), `:133` (ruff skip)
- Evidence: `AssertionError: add these to docs/README.md: ['assistant-critical-review.md', 'cashier-audit-gaps.md', 'cashier-final-audit.md', …]` (18 names); separately
  `SKIPPED [1] tests/test_repo_hygiene.py:133: ruff is not installed`.
- Root cause: two independent defects in one file — (a) the docs index is stale: 18 top-level
  `*.md` files were added without being listed in `docs/README.md`; (b) `ruff` is absent from
  the sandbox venv, so the lint half of the test is skipped, not failed.
- Classification: (a) **stale docs index** (repo hygiene, real but cosmetic) — arguably a
  genuine repo defect since the test is the gate; (b) **sandbox limitation** (missing `ruff`).
- Proposed fix: add the 18 filenames to `docs/README.md`'s index; install `ruff` in the CI venv
  (or pin it in the dev extras) so the lint assertion actually runs.
- Count: **1** test, 2 causes.

### F-B-204 — Chat title generation never runs on the off-path: `done == []` where `[True]` expected
- Severity: **P2** (user-visible: chats keep placeholder titles; 1 test)
- File:line: `tests/test_ai_chat_title_off_path.py:88`
- Evidence: `assert [] == [True]` — "Right contains one more item: 'own_session'"/flag never
  appended, i.e. the background title task did not execute.
- Root cause: the title task is scheduled as a fire-and-forget background task; under the test's
  harness nothing awaits/drains it, so the recorded list stays empty. Either the task is not
  scheduled at all on this path, or it is scheduled but never awaited (a real bug for
  short-lived processes: a request that ends immediately can lose the task). Not re-run
  individually (time box) — needs one confirmation run to separate "not scheduled" (product bug)
  from "scheduled but not drained" (test harness).
- Classification: **product bug (probable)** — pending the one-run confirmation described above.
- Proposed fix: confirm with `-x -q --tb=long`; if the task is scheduled, the test must await
  the task registry; if not, the off-path must enqueue the title job before returning.
- Count: **1**.

### F-B-205 — Budget-lock self-contention: contention never reaches the dedicated-session path (same root cause as F-B-004)
- Severity: **P1** — already diagnosed as F-B-004 (part B); this is its shard_1 footprint.
- File:line: `tests/test_ai_budget_lock_self_contention.py:77`, `app/modules/ai/budget.py:443-452/495-506`
- Evidence: `AssertionError: التنازع ما راحش لمسار الجلسة المخصوصة` (`assert [] == ['own_session']`);
  sibling failure `IntegrityError … fk_ai_budget_reservations_tenant_id_tenants … Key is not
  present in table "tenants"` (the retry runs on a **fresh session** that cannot see the
  caller's uncommitted tenant — the same "retry on a fresh session" defect). `test_voice_inbound.py::test_transcription_is_blocked_when_the_budget_is_exhausted`
  shows the production signature too: `ai.budget_lock_contended_retry tenant=…` immediately
  before the task is torn down (`RuntimeError: … attached to a different loop`).
- Root cause: identical to **F-B-004** — `AIBudgetExhaustedError` subclasses
  `RateLimitExceededError`, is raised while the advisory lock is still held, and the broad
  `except RateLimitExceededError` retries on a new session that (a) blocks on the lock, (b)
  cannot see the caller's uncommitted tenant row.
- Classification: **product bug** — **duplicate of F-B-004**, no new fix needed; these tests are
  the regression tests that F-B-004's fix must turn green.
- Proposed fix: as F-B-004 (`except AIBudgetExhaustedError: raise` before the broad catch, or a
  dedicated `BudgetLockTimeoutError`).
- Count: **3** (2 in `test_ai_budget_lock_self_contention.py` + 1 in `test_voice_inbound.py`).

### F-B-206 — `op.get_bind()` is `None` when a migration's `upgrade()` is imported and called directly
- Severity: P3 (test-harness only, 2 tests)
- File:line: `migrations/versions/fe2026112708_plans_include_their_applications.py:53`,
  failing test `tests/test_migrations.py`
- Evidence: `AttributeError: 'NoneType' object has no attribute 'execute'` at
  `fe2026112708_plans_include_their_applications.py:53` (`bind = op.get_bind()` → `bind.execute(...)`).
- Root cause: `op.get_bind()` returns `None` outside an alembic `MigrationContext`, so a test
  that imports the module and calls `upgrade()` in-process gets `None`. The migration itself is
  fine when run by alembic. (The sibling `test_migrations` skips —
  `tests/test_migrations.py:610 anon/authenticated do not exist here (plain Postgres, not Supabase)`
  and `:650 no default ACLs` — are the documented sandbox gaps.)
- Classification: **sandbox / test-harness limitation**.
- Proposed fix: drive the migration through `alembic.command.upgrade` against the test DB (as the
  other migration tests do) instead of importing `upgrade()`; or guard `upgrade()` with
  `if (bind := op.get_bind()) is None: return`.
- Count: **2**.

### F-B-207 — `applications/repository.py:87` dereferences a `None` session (3 order-idempotency failures)
- Severity: **P1 if reachable in production** (unclear; 3 tests)
- File:line: `app/modules/applications/repository.py:87`; failures in `tests/test_order_idempotency.py`
- Evidence: `AttributeError: 'NoneType' object has no attribute 'execute'` at
  `app/modules/applications/repository.py:87`, ×3, immediately after the two `not_entitled`
  failures in the same file (paired positionally; the tb line names the library path, not the
  test, which is why the naive file-match pairing missed it).
- Root cause: not established inside the time box. Two candidates: (a) the repository is
  constructed with `session=None` on a code path that only exercises the entitlement read when
  the gate is reached — i.e. a *latent* `None` session that the `not_entitled` short-circuit
  normally hides (F-B-201 masks it); (b) a test that builds the repository without a session.
  This must be re-read at `repository.py:70-95` before any fix.
- Classification: **product bug (suspected)** — needs one confirmation run.
- Proposed fix: after F-B-201 is fixed (so the gate is passed), re-run
  `tests/test_order_idempotency.py`; if `:87` still raises, pass the session explicitly and add
  a non-null assertion in the constructor.
- Count: **3**.

### F-B-208 — Orders are inserted with `customer_id = NULL`, violating the NOT NULL constraint
- Severity: **P1** (an order that cannot be written is a lost sale; 3 tests)
- File:line: `tests/assistant/test_empty_window_reports_the_record.py` (3 tests), raised from
  `asyncpg.py:797`
- Evidence: `sqlalchemy.exc.IntegrityError … <class 'asyncpg.exceptions.NotNullViolationError'>:
  null value in column "customer_id" of relation "orders" violates not-null constraint`, ×3 —
  the first three failures of the run, i.e. exactly the three
  `test_empty_window_reports_the_record` tests.
- Root cause: the order-creation path (or the fixture that builds the sale) omits
  `customer_id` while the schema requires it. Either a walk-in sale is now supposed to have a
  placeholder customer row and the writer was not updated, or the column was made NOT NULL
  without a default. Not re-run individually (time box); the constraint text is conclusive
  about *what* fails, not about which side is wrong.
- Classification: **product bug (schema/writer mismatch)** — verify which side moved.
- Proposed fix: read the `orders` migration that set NOT NULL and the order writer; either give
  walk-in sales a sentinel customer or make the column nullable again.
- Count: **3**.

### F-B-209 — `test_marketing_gate_wiring` expects a `marketing` application key; the registry exposes `segments`
- Severity: P3 (wiring assertion, 1 test)
- File:line: `tests/test_marketing_gate_wiring.py:39`
- Evidence: `assert {'campaigns', …', 'segments'} == {'campaigns', …, 'marketing'}`
- Root cause: the marketing application was renamed/split (`growth.marketing` → the
  `campaigns`/`segments` sub-surfaces) and this wiring test still asserts the old key set.
  Related to `PLAN_APPLICATIONS` using `growth.marketing`
  (`app/core/plan_applications.py:47`) — the two names must be reconciled.
- Classification: **stale test** (or an incomplete rename — needs the registry read at
  `app/modules/applications/manifests.py`).
- Proposed fix: assert the registry-derived key set rather than a hard-coded literal, so a
  rename fails in one place.
- Count: **1**.

### F-B-210 — WhatsApp template button error message widened to include `flow`
- Severity: P3 (stale assertion, 1 test)
- File:line: `tests/test_whatsapp_template_send_components.py:139`
- Evidence: `Expected regex: 'quick_reply or url'` / `Actual message: 'a button type is quick_reply, url or flow'`
- Root cause: the validator gained the `flow` button type; the test's regex was not updated.
- Classification: **stale test**.
- Proposed fix: relax the regex to `quick_reply, url or flow` (or assert the error code).
- Count: **1**.

### F-B-211 — `test_p3_settings_wiring` leaks `WeakPasswordError` instead of returning a 422
- Severity: P2 (an unhandled domain error becomes a 500 for the caller; 2 tests)
- File:line: `tests/test_p3_settings_wiring.py:167`; raise site
  `app/modules/identity/password_policy.py:87`
- Evidence: `AssertionError: Regex pattern did not match.` /
  `app.modules.identity.errors.WeakPasswordError: كلمة المرور يجب ألا تقل عن 8 حرفًا.`
- Root cause: the route path exercised by this wiring test calls the password policy directly
  and does not translate `WeakPasswordError` into a 422 body, so the exception escapes to the
  test (and would escape to the ASGI handler in production).
- Classification: **product bug (missing error mapping)**. *Borderline out-of-scope*: the file is
  settings wiring, not an identity test, but the defect is in identity's error mapping — the
  identity owner should take it.
- Proposed fix: register `WeakPasswordError` in the app's exception handlers (or map it in the
  settings route) to `422 weak_password`.
- Count: **2**.

### F-B-212 — Owner-memory chat: memory write is refused as a secret, and a stored memory is not recalled
- Severity: **P2** (two different behaviours; at most one is a bug)
- File:line: `tests/test_owner_memory_chat_e2e.py:121`, `:169`
- Evidence:
  - `assert ('ما حفظتش' in 'لم أحفظ. يبدو هذا سرًّا (كلمة مرور أو بطاقة أو رقم قومي أو مفتاح)، ولا أحفظ هذه الأشياء.')`
    → same class as F-B-202: refusal copy is MSA, test pins dialect. **Stale test.**
  - `assert ('سر نجاحي' not in 'لا توجد ملاحظة عندي عنك.')` → the memory the earlier turn wrote is
    **not retrieved** ("I have no note about you"). **Product bug** (recall path), unless the
    secret-classifier dropped the write in the same test — which the first assertion suggests.
- Classification: mixed — **stale test** (copy) + **product bug suspected** (recall).
- Proposed fix: fix the copy assertion first, then re-run; if recall still returns empty, debug
  the memory retrieval for the owner scope.
- Count: **2**.

### F-B-213 — `si_*` (5 files) and `test_ai_runtime` / `test_sales_chat_titles_real` non-403 residue
- Severity: unknown (P2/P3)
- Files/evidence (one line each, not re-run — **time box hit**):
  - `test_si_tool_choice_hints.py`: `AssertionError: si_shop never explains view=receivables`
  - `test_si_rewrite_after_rejection.py`: `assert (160 is not None and None is not None)`
  - `test_si_held_message_is_answered_by_the_model.py`: reply text is the "numbers not verified" refusal — the model never answered the held message
  - `test_si_data_recorded_attached.py`: `assert 'data_recorded' in 'analyze\n\nرد باللهجة المصرية البسيطة زي ما…'`
  - `test_ai_runtime.py:120`: `assert None is not None` (tool call not recorded)
  - `test_sales_chat_titles_real.py`: `assert 0 < 0`, `assert 0 == 1`, `assert '' == 'الذاكرة'`, `IndexError: list index out of range` (beyond its 9 `not_entitled`/403 failures)
  - `test_order_shipping_event.py`: `IndexError: list index out of range`, `assert 0 == 1` (beyond its 3 `not_entitled` failures)
- Classification: **untriaged** — see the untriaged list at the bottom.
- Count: 11 (4 si_* + 1 ai_runtime + 4 titles residue + 2 order_shipping_event residue) — identical to the untriaged list below.

---

## OUT-OF-SCOPE (listed only, not analysed)
No identity / auth / mfa / security / email / mail **test file** appears among shard_1's 28
failing files, so nothing is excluded from this shard on scope grounds.
- `tests/test_p3_settings_wiring.py` is a settings test but its defect is identity's
  `WeakPasswordError` mapping (F-B-211) — flagged for the identity owner, not analysed here.
- Skips recorded in the tail, not failures: `tests/test_migrations.py:610` (no anon/authenticated
  roles — plain Postgres, not Supabase), `tests/test_migrations.py:650` (no default ACLs),
  `tests/test_repo_hygiene.py:133` (ruff not installed).

## Shards 2, 3 and 4 — BASELINE INCOMPLETE
| shard | state | evidence |
|---|---|---|
| shard_2 | died on `--timeout=120` inside `tests/test_contract_reachability.py`, then `done` | tail: `+++ Timeout +++` / `done`; 82 lines, ~600 of ~3200 tests executed (`[ 18%]`) |
| shard_3 | truncated mid-progress, no summary | tail: `............F........................................... [ 62%]` then `........---` |
| shard_4 | truncated mid-progress, no summary | tail: `.......................FFFFF...........................` (no `[ %]`, no summary) |

They yield **no** `FAILED` list and no `--tb=line` lines, so no failure can be named from them
without a re-run. Per the brief they are recorded as **baseline incomplete, rerun needed**
rather than mapped through `--collect-only` (the part-A position→node method is only cheap for
shard_2's first 60 files, and a 260-file `--collect-only` on one CPU does not fit the 12-minute
box). shard_3/4 additionally need `--timeout` raised or `test_contract_reachability.py`
isolated, since shard_2 proves the suite can die on a single hanging test.

## UNTRIAGED at the 12-minute stop
Files whose failures were **not** classified to a root cause (evidence collected above, no
confirmation run, no fix proposed beyond a pointer). **11 failures of 96:**
1. `tests/test_si_tool_choice_hints.py` (1) — `si_shop never explains view=receivables`
2. `tests/test_si_rewrite_after_rejection.py` (1) — `assert (160 is not None and None is not None)`
3. `tests/test_si_held_message_is_answered_by_the_model.py` (1) — model never answers the held message
4. `tests/test_si_data_recorded_attached.py` (1) — `assert 'data_recorded' in …`
5. `tests/test_ai_runtime.py` (1) — `assert None is not None` (tool call not recorded)
6. `tests/test_sales_chat_titles_real.py` — 4 of its 13 (`IndexError: list index out of range`,
   `assert 0 < 0`, `assert 0 == 1`, `assert '' == 'الذاكرة'`); its other 9 are F-B-201
7. `tests/test_order_shipping_event.py` (2) — `IndexError: list index out of range`,
   `assert 0 == 1`; its other 3 are F-B-201
8. `tests/test_marketing_gate_wiring.py` — F-B-209 is a hypothesis; the registry was not read
9. `tests/test_owner_memory_chat_e2e.py::…:169` — F-B-212 second half (recall) unresolved
10. `tests/test_order_idempotency.py` — F-B-207 (`repository.py:87`) symptom named, root cause unread
11. `tests/assistant/test_empty_window_reports_the_record.py` — F-B-208 side (writer vs schema) unknown

Triage arithmetic: **85 of 96** failures assigned to a group
(F-B-201 54, F-B-202 12, F-B-203 1, F-B-204 1, F-B-205 3, F-B-206 2, F-B-207 3, F-B-208 3,
F-B-209 1, F-B-210 1, F-B-211 2, F-B-212 2 = 85). **11** are the untriaged residue above.
Three of the assigned groups (F-B-204, F-B-207, F-B-208) name the symptom and a probable cause
but still owe one confirmation run before a fix is written.
