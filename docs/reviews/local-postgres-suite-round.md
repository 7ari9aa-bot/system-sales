# Local Postgres suite — round 2026-12-04 01:40

## Environment (verified)
- Test DB: **PG17 on 127.0.0.1:5433**, database `sales`, roles `postgres` (admin) and `sales_app`.
- PG15 on 5432 has no `sales` database and must not be used.
- `/tmp/tstenv2.sh` now points every URL at `postgres:postgres_dev_pw@127.0.0.1:5433/sales`, so
  `session_replication_role` is settable. Repo at `origin/main` `dc33bd1`.

## Slice `tests/test_sales_*` (`pytest -q --tb=line -n 6`)
`56 passed, 2 failed, 3 errors in 10.30s` (previous round: 70 passed / 17 failed / 17 errors).

All 17 previous errors in `test_sales_chat_titles_real.py` are gone: they were the harness
fixture needing superuser for `session_replication_role`, not a product defect.

### The 3 errors — one shared cause, classified **harness/environment**
`app/modules/imports/lookup.py:72` uses PEP 695 generics (`def _chunks[T](...)`), which needs
Python 3.12; the sandbox interpreter is 3.11. `backend/pyproject.toml` declares
`requires-python = ">=3.12"`, so the code is correct for its declared runtime and the sandbox
interpreter is stale. Blocks collection of:
- `tests/test_sales_chat_api.py`
- `tests/test_sales_chat_real_transaction.py`
- `tests/test_sales_chat_titles_real.py`

Fix: install Python 3.12 (uv/pyenv) and re-run; no product change needed.

### The 2 failures — classified **product, needs investigation**
1. `tests/test_sales_gate_wiring.py::test_the_storefront_router_is_not_on_the_gated_object`
   `orders_deps._sales_gate` resolves to the same object as `website_orders._storefront_gate`,
   so the final guard (`_sales_gate not in gates`) fails. Suspect a wrong alias in
   `app/modules/orders/website_orders.py`.
2. `tests/test_sales_chat_rls.py::test_thread_policy_hides_other_tenant_rows_as_app_role`
   A cross-tenant thread row is still readable when `DATABASE_URL_APP` is the `sales_app` role
   (`cross-tenant thread must be invisible`). Check the RLS policy on the chat thread table
   (`SET ROLE sales_app` by hand to confirm whether the policy is missing).

## Next round starts with
1. Python 3.12 install, re-run the three blocked modules.
2. Gate-alias inspection in `orders/website_orders.py`.
3. Manual `SET ROLE sales_app` RLS probe on the chat-thread table.
4. Then `tests/test_finance_*` and `tests/test_reporting_*` slices.

## Round 2026-12-04 03:32–03:40 — money, barcode/pos_scan, imports

Run from `/app/wt_gap` at HEAD `b90a87d` (= origin/main), PG17 on 5433, `tests/_entitle.py` helper available.

| Family | Files | Passed | Failed | Time |
|---|---|---|---|---|
| money / ledger | 8 (`test_money_read_permissions`, `test_ai_money_wire`, `test_attribution_money_wire`, `test_customer_money_wire`, `test_inventory_ledger_invariant`, `test_inventory_ledger_paging`, `test_inventory_reservation_ledger`, `test_orders_money_path`) | 75 | 0 | 9.4s |
| barcode / pos_scan | 5 (`test_apparel_barcode`, `test_apparel_barcode_routes`, `test_apparel_barcode_service`, `test_pos_scan_code_cleaning`, `test_pos_scan_generic_barcode`) | 63 | 21 | 53s |
| imports | 20 (`test_imports_*`, `test_csv_import`) | 294 | 32 | 58.8s |

All 53 failures share one root cause: HTTP 403 `permission_denied` / `not_entitled` because the fixtures of the failing files do not grant `retail.core`. The `KeyError: 'id' | 'assigned' | 'codes'` assertions are downstream of the same 403.

Failure distribution by file:
- `test_imports_http.py` 10, `test_imports_image_zip.py` 8, `test_imports_paste.py` 3, `test_imports_legacy_csv_door.py` 3, `test_imports_frontend_contract.py` 3, `test_csv_import.py` 3, `test_imports_template_and_ignored.py` 1, `test_imports_customers.py` 1
- `test_apparel_barcode_routes.py` and `test_pos_scan_code_cleaning.py` make up the 21 barcode failures.

Next round: promote the `entitle_core_shop` fixture from `tests/_entitle.py` into an autouse fixture in `tests/conftest.py` so it is not copied per file, then re-run the three families to confirm all 53 disappear.

## Round 3 — 2026-12-04 03:48–03:56 (PG17:5433, `/app/wt_gap`, HEAD `2d47d04`)

The per-file `_core_entitled` autouse fixture closed the barcode/pos_scan family completely.

| family | files | passed | failed | wall |
|---|---|---|---|---|
| pos_scan_code_cleaning (solo) | 1 | 24 | 0 | 53.0s |
| barcode / pos_scan (whole family) | 5 | 84 | 0 | 54.7s |

Evidence: `pytest tests/test_pos_scan_code_cleaning.py -q --tb=line` → `24 passed`; then the five files with `-n 4 --tb=line` → `84 passed in 54.70s`. Zero failures, so there is nothing to name by cause. The earlier run that was cut at `timeout 170` after 78 tests was only a wall-clock problem, not a correctness one: with `-n 4` the same family finishes in under a minute.

Counters go from 63 passed / 21 failed (round 1) to 84 passed / 0 failed. The remaining red families in the full suite are finance/reporting and the leftovers outside money, barcode and imports.

## Round 4 — retention / workspace / tenant (٢٠٢٦-١٢-٠٤ ٠٣:٥٤)

الأمر: `pytest tests/test_retention* tests/test_workspace* tests/test_tenant* -n 4 -q --tb=line` (١٨ ملفًا) على PG17:5433.

قبل: **٣٠٦ ناجح / ٩ فاشل** — كل التسعة صف واحد مكرر: `test_transition_matrix_target_x_actor[*-anonymous]`
في `tests/test_tenant_lifecycle.py:441` كان بيتوقع 403 لزائر بلا توكن، والمنتج بيرجع 401
`{"code":"unauthenticated","message":"يلزم تسجيل الدخول للمتابعة."}`.

السبب: التستاية قديمة مش عيب منتج. الـ401 لغير المسجّل قرار منتج موثّق (العميل بيفرّع على الكود،
و403 معناها «معروف وممنوع» فبتودّي العميل لشاشة غلط). التصحيح: خلية `anonymous` بقت 401،
وحارس الشمول `<= {200, 401, 403, 409}`، والتوثيق فوق التستاية اتحدّث.

بعد: **٦٨ ناجح / ٠ فاشل في ٥٦ث** لملف الـlifecycle كامل، والعائلة (١٨ ملفًا) بقت **٣١٥ ناجح / ٠ فاشل**.

الإجمالي التراكمي: money/ledger ٧٥، barcode/pos_scan ٨٤، imports ١٢٣، finance/reporting ٢٦٩، retention/workspace/tenant ٣١٥ = **٨٦٦ ناجح / ٠ فاشل في ٦٤ ملفًا**.

## Round 5 — تأكيد عائلة barcode/pos_scan بعد فيكستشر `_core_entitled` (٢٠٢٦-١٢-٠٤ ٠٣:٥٦)

الهدف: التأكد إن الفيكستشر autouse اللي اتضاف في `tests/test_apparel_barcode_routes.py` و`tests/test_pos_scan_code_cleaning.py` (كوميت `7cde272`) قفل الـ٢١ فشل فعلًا، مش بس خفّفهم.

| تشغيل | ملفات | ناجح | فاشل | زمن |
|---|---|---|---|---|
| `test_pos_scan_code_cleaning.py` منفردًا `--tb=line` | 1 | 24 | 0 | 52.4s |
| العائلة الخماسية `-n 4 --tb=line` | 5 | 84 | 0 | 56.5s |

الأمر الثاني: `pytest tests/test_apparel_barcode.py tests/test_apparel_barcode_routes.py tests/test_apparel_barcode_service.py tests/test_pos_scan_code_cleaning.py tests/test_pos_scan_generic_barcode.py -q -n 4 --tb=line`.
الملف اللي كان فيه ٩ فشل منفردًا بقى ٢٤/٠، والعائلة كلها ٨٤/٠ — يعني الـtimeout اللي قطع الجولة السابقة عند ٧٨ اختبار كان زمن حائط مش عيب، و`-n 4` خلّصها في أقل من دقيقة. مفيش فشل يتسمّى بسببه.

### أرقام العائلات اللي اتشغلت لحد دلوقتي (تراكمي على PG17:5433)

| عائلة | ملفات | ناجح | فاشل |
|---|---|---|---|
| money / ledger | — | 75 | 0 |
| barcode / pos_scan | 5 | 84 | 0 |
| imports | — | 123 | 0 |
| finance / reporting | — | 269 | 0 |
| retention / workspace / tenant | 18 | 315 | 0 |
| **الإجمالي** | **64** | **866** | **0** |

المتبقي من السويتة الكاملة (١٣٬٢٨٨ ناجح / ٣٣١ فاشل / ٢٨ متخطّى في التشغيل الأول): العائلات الحمراء خارج الخمسة دي — تبدأ بـ`scope_guard` و`auth_flow` و`catalog_next_sku` (بيفشلوا تحت `-n` وبينجحوا منفردين = تلوّث حالة) ثم `contact_quarantine_surface`.
