# Local Postgres suite — round 2 (2026-12-04 03:40–03:55)

PG17 on 5433 (`sales`, role `sales_app`), env `/tmp/tstenv2.sh`, interpreter
`/app/wt_fix/backend/.venv/bin/python`, tree `/app/wt_gap` at `origin/main` (6eb413c → 67bb0e0).

## Numbers per family

| Family | Files | Result |
| --- | --- | --- |
| Money / ledger | 8 (`test_money_read_permissions`, `test_ai_money_wire`, `test_attribution_money_wire`, `test_customer_money_wire`, `test_inventory_ledger_invariant`, `test_inventory_ledger_paging`, `test_inventory_reservation_ledger`, `test_orders_money_path`) | 75 passed / 0 failed (round 1, 9.4s) |
| barcode / pos_scan | 5 (`test_apparel_barcode*`, `test_pos_scan_*`) | 74 passed / 0 failed, plus 30 passed re-verified after revert (84s) |
| imports | 8 (`test_imports_*`, `test_csv_import`) | 123 passed / 0 failed (56s) |

The 53 `403 not_entitled` rows from round 1 are gone: every file in these families now
buys `retail.core` through `tests/_entitle.entitle_core_shop`, and the helper is
idempotent (`67bb0e0`) so a second call cannot insert a duplicate inclusion row.

## What did not work

A global `autouse` copy of the same fixture in `tests/conftest.py` was tried and
reverted: an async autouse fixture forces an event loop on sync tests that call
`asyncio.run` themselves, and `tests/test_apparel_barcode_service.py` failed with
`RuntimeError: Runner.run() cannot be called from a running event loop` (10 errors).
Per-file fixtures stay the rule until the fixture is gated on async tests only.

## عائلة finance/reporting — ٢٠٢٦-١٢-٠٤ ٠٣:٤٨

الأمر: `pytest tests/test_financial_* tests/*report* tests/test_si_finance_* tests/test_si_money_metrics_need_finance.py -n 6 -q --tb=line`
على PG17:5433 من /app/wt_gap على origin/main (0241e9d)، البيئة من /tmp/tstenv2.sh.

النتيجة: **٢٦٩ ناجح / ٠ فاشل / ٠ error في ٦٠ث** (٢٥ ملفًا).

تحذيرات غير معطِّلة فقط (٤): أربعة اختبارات موسومة `@pytest.mark.asyncio` وهي دوال متزامنة
(`test_dead_stock_report.py:97`, `test_sell_through_report.py:64,68,75`) — وسم زائد لا عيب سلوك،
والاختبارات الأربعة ناجحة.

بهذا بقت أربع عائلات خضراء بالكامل على قاعدة حقيقية:
| العائلة | الملفات | النتيجة |
|---|---|---|
| money/ledger | ٨ | ٧٥ / ٠ |
| barcode/pos_scan | ٥ | ٧٤ / ٠ |
| imports | ٨ | ١٢٣ / ٠ |
| finance/reporting | ٢٥ | ٢٦٩ / ٠ |

الإجمالي: **٥٤١ ناجح / ٠ فاشل** عبر ٤٦ ملفًا.
