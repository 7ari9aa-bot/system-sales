# تقرير فجوات منظومة الكاشير والمخزون

مصدره هدف `cashier-audit-gaps`. كل بند لازم يكون له دليل: ملف:سطر أو قياس حي على fihrist.world.
السيناريوهات المرجعية في `docs/cashier-scenarios.md` (48 سيناريو في 8 محاور).

## 1. جرد المسارات (route → hooks → API endpoints → مكوّنات)

| المسار | سطور | hooks | API endpoints | مكوّنات |
|---|---|---|---|---|
| `activity-log` | 157 | `activityAdapter`, `useActivity` | — | 4 |
| `exchanges.index` | 381 | `catalogAdapter`, `exchangeCart`, `exchangePlan`, `intentStore`, `money`, `pendingRefunds`, `posApi`, `returnPlan`, `tenderPlan`, `usePosSale` | `/activity/summaryX`, `/cashier/lib/searchText`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 9 |
| `exchanges.log` | 112 | `exchangesLog`, `usePosSale` | `/cashier/lib/period` | 4 |
| `expenses` | 188 | `expensesAdapter`, `useExpenses`, `useShifts` | `/cashier/lib/period` | 6 |
| `inventory.import` | 159 | `importCenter`, `importFlow`, `useImportCenter` | — | 6 |
| `inventory.index` | 316 | `stockAdapter`, `useCatalogWrite`, `useStock` | `/cashier/lib/material`, `/cashier/lib/stockDistribution`, `/pos/stock`, `/pos/stock/summary`, `/products/next-sku` | 9 |
| `inventory.movements` | 147 | `movementsAdapter`, `useMovements` | `/inventory/movements` | 4 |
| `inventory.stocktake` | 57 | `stocktakeAdapter`, `useStocktake` | — | 2 |
| `labels` | 182 | `labelsAdapter`, `usePurchasing`, `useStock` | — | 6 |
| `pos` | 710 | `catalogAdapter`, `customerRule`, `posApi`, `tenderPlan`, `usePosSale`, `useShifts` | `/activity/summaryX`, `/cashier/lib/searchText`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 18 |
| `products.$productId.edit` | 60 | `productEdit`, `useCatalogWrite` | `/cashier/lib/material`, `/cashier/lib/stockDistribution`, `/products/next-sku` | 2 |
| `products.index` | 7 | — | — | 1 |
| `products.new` | 6 | — | — | 1 |
| `purchases` | 265 | `purchasingAdapter`, `usePosSale`, `usePurchasing`, `useShifts` | `/cashier/lib/period` | 7 |
| `reports` | 259 | `inventoryValuation`, `salesReport`, `useCatalogWrite`, `useDeadStock`, `usePosSale`, `useProfitReport`, `useSellThrough`, `useShifts`, `useStock` | `/cashier/lib/period`, `/cashier/lib/stockDistribution`, `/products/next-sku` | 13 |
| `returns.index` | 250 | `intentStore`, `pendingRefunds`, `posApi`, `returnPlan`, `usePosSale` | `/activity/summaryX`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 9 |
| `returns.log` | 107 | `returnsLog`, `usePosSale` | `/cashier/lib/period`, `/pos/receipts` | 4 |
| `sales.$invoiceId` | 241 | `usePosSale`, `useShifts` | `/cashier/lib/period` | 3 |
| `sales.index` | 283 | `pendingRefunds`, `posApi`, `salesLog`, `usePosSale`, `useShifts` | `/activity/summaryX`, `/expenses/X/void`, `/expenses/categories`, `/inventory/balances`, `/inventory/movements`, `/inventory/movementsX`, `/pos/held-carts/X`, `/pos/profiles`, `/pos/receipts`, `/pos/receipts/X`, `/pos/receipts/X/email`, `/pos/receipts/search`, `/pos/refunds/X/confirm`, `/pos/refunds/X/reject`, `/pos/refunds/pending`, `/pos/registers`, `/pos/registers/X/open-day`, `/pos/registers/X/sales`, `/pos/registers/X/working-session`, `/pos/reports/dailyX`, `/pos/reports/sales`, `/pos/reports/top-products`, `/pos/sessions/X`, `/pos/sessions/X/cash-movements`, `/pos/sessions/X/close`, `/pos/sessions/X/close-preview`, `/pos/sessions/X/drawer`, `/pos/sessions/X/exchanges`, `/pos/sessions/X/handover`, `/pos/sessions/X/held-carts`, `/pos/sessions/X/items`, `/pos/sessions/X/quote`, `/pos/sessions/X/receipts`, `/pos/sessions/X/report`, `/pos/sessions/X/return-policy`, `/pos/sessions/X/returns`, `/pos/sessions/X/scan`, `/pos/sessions/X/voids`, `/pos/sessionsX`, `/pos/stock`, `/pos/stock/X/reorder-level`, `/pos/stock/products/X/reorder-level`, `/pos/stock/summaryX`, `/pos/stockX`, , `/pos/stocktakes`, `/pos/stocktakes/X`, `/pos/stocktakes/X/approve`, `/pos/stocktakes/X/cancel`, `/pos/stocktakes/X/counts`, `/reports/dead-stockX`, `/reports/profit/by-variantX`, `/reports/sell-throughX`, `/suppliers/X` | 9 |
| `shifts` | 175 | `closePlan`, `shiftAdapter`, `shiftState`, `useShifts`, `useTenantUsers` | `/pos/profiles`, `/pos/registers` | 8 |
| `supplier-returns` | 231 | `money`, `purchasingAdapter`, `usePosSale`, `usePurchasing`, `useShifts` | `/cashier/lib/period` | 2 |
| `suppliers` | 223 | `money`, `purchasingAdapter`, `usePosSale`, `usePurchasing` | `/cashier/lib/period` | 7 |

**المسارات:** 22 · **endpoints مستخدمة:** 60

## 1.1 كل endpoints الكاشير/المخزون

- `/activity/summaryX`
- `/cashier/lib/material`
- `/cashier/lib/period`
- `/cashier/lib/searchText`
- `/cashier/lib/stockDistribution`
- `/expenses/X/void`
- `/expenses/categories`
- `/inventory/balances`
- `/inventory/movements`
- `/inventory/movementsX`
- `/pos/held-carts/X`
- `/pos/profiles`
- `/pos/receipts`
- `/pos/receipts/X`
- `/pos/receipts/X/email`
- `/pos/receipts/search`
- `/pos/refunds/X/confirm`
- `/pos/refunds/X/reject`
- `/pos/refunds/pending`
- `/pos/registers`
- `/pos/registers/X/open-day`
- `/pos/registers/X/sales`
- `/pos/registers/X/working-session`
- `/pos/reports/dailyX`
- `/pos/reports/sales`
- `/pos/reports/top-products`
- `/pos/sessions/X`
- `/pos/sessions/X/cash-movements`
- `/pos/sessions/X/close`
- `/pos/sessions/X/close-preview`
- `/pos/sessions/X/drawer`
- `/pos/sessions/X/exchanges`
- `/pos/sessions/X/handover`
- `/pos/sessions/X/held-carts`
- `/pos/sessions/X/items`
- `/pos/sessions/X/quote`
- `/pos/sessions/X/receipts`
- `/pos/sessions/X/report`
- `/pos/sessions/X/return-policy`
- `/pos/sessions/X/returns`
- `/pos/sessions/X/scan`
- `/pos/sessions/X/voids`
- `/pos/sessionsX`
- `/pos/stock`
- `/pos/stock/X/reorder-level`
- `/pos/stock/products/X/reorder-level`
- `/pos/stock/summary`
- `/pos/stock/summaryX`
- `/pos/stockX`
- 
- `/pos/stocktakes`
- `/pos/stocktakes/X`
- `/pos/stocktakes/X/approve`
- `/pos/stocktakes/X/cancel`
- `/pos/stocktakes/X/counts`
- `/products/next-sku`
- `/reports/dead-stockX`
- `/reports/profit/by-variantX`
- `/reports/sell-throughX`
- `/suppliers/X`

## 2. مراجعة مسار `pos` — 10 سيناريوهات مقاسة حيًا (2026-12-03)

القياس على fihrist.world بحساب المالك: وردية مفتوحة على تسجيل `MAIN` (`3e8147da`)، صنف
`تيشيرت قطن رجالي` (SKU TSHIRT-M، سعر 149.99، متاح 38). كل صف = نداء حقيقي.

| # | السيناريو | النداء | النتيجة | الحكم |
|---|---|---|---|---|
| 1 | بيع نقدي عادي | `POST /pos/registers/{r}/sales` qty 1 | **201** `ORD-20261203-454524` | ✅ |
| 2 | خصم أكبر من إجمالي الفاتورة (999,999) | نفس النداء + `discount_total` | **400** «discount_total 999999.00 exceeds the order total 149.99 — a negative total is a refund» | ✅ |
| 3 | خصم سطر 150% | `discount_pct: "150"` | **422** «discount_pct must be between 0 and 100» | ✅ |
| 4 | كمية صفر | `quantity: 0` | **422** «Input should be greater than or equal to 1» | ✅ |
| 5 | بيع 100,000 قطعة والمتاح 38 | `quantity: 100000` | **409** `insufficient_stock` «cannot reserve 100000 of variant … in warehouse …» | ✅ |
| 6 | صنف غير موجود | `variant_id` عشوائي | **404** «variant … not found» | ✅ |
| 7 | إعادة إرسال نفس الفاتورة بنفس `Idempotency-Key` | نداءين متتاليين | **201 ثم 201 بنفس `order_number` و`order_id`** | ✅ مفيش فاتورتين |
| 8 | إرسال `payments` وتسجيل مش بيسجّل مدفوعات | `payments: [cash 10]` | **400** «this till does not record payments: turn on pos.take_payments or send no payments» | ✅ |
| 9 | تعليق فاتورة ثم قراءتها | `POST /sessions/{s}/held-carts` ثم `GET` | **201** ثم **200** والفاتورة ظاهرة بكمية 2 | ✅ |
| 10 | إلغاء بيع (void) | `POST /sessions/{s}/voids` بـ`order_id` | **201** ثم إعادة نفس الإلغاء **409** «this sale was already voided» | ✅ |

### 2.1 المنظومة واحدة: أثر البيع والإلغاء على المخزون (مقاس حي)

| اللحظة | on_hand | reserved | available |
|---|---|---|---|
| قبل أي بيع | 38 | 0 | 38 |
| بعد بيعين (الأول + زوج الـidempotency = فاتورة واحدة) | 38 | 2 | 36 |
| بعد إلغاء البيع الأول | 37 | 2 | 35 |

البيع بيحجز (`reserved`) مش بيخصم من `on_hand` لحد التسوية، والإلغاء رجّع القطعة لـ`on_hand`.
يعني سلسلة بيع ← مخزون ← وردية متسقة، ومفيش قطعة ضاعت ولا اتخصمت مرتين.

### 2.2 فجوة مفتوحة تحتاج حساب كاشير (P1 محتملة)

`pos.max_discount_pct` اتحفظ بـ**200** على القيمة 10 (القراءة الـeffective أكدت الحفظ)، لكن خصم
**90%** على فاتورة 149.99 عدّى **201** بعد الحفظ. الاحتمالان: (أ) الحساب اللي بيسأل هو المالك
ومالك المحل **معفى من السقف** بالتصميم (`discount_override`)، فالتجربة مش قادرة تثبت الإصلاح ولا
الفشل؛ (ب) السقف مش بيتفرض فعلاً. الكود فيه `_ensure_within_discount_ceiling`
(`service.py:1119`) و`_discount_ceiling` (`service.py:1096`) بيقرأ بروفايل ثم
`pos.max_discount_pct`، فالمطلوب إعادة القياس بحساب **كاشير بلا `pos:override`** قبل الحكم.
اترجعت القيمة لـ`None` بعد الاختبار.
