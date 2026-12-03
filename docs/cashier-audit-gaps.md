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

## 3. مراجعة صفحات المخزون — قياس حي (2026-12-03)

القياس على fihrist.world بحساب المالك، مخزن `b0188534`، صنف `TSHIRT-M` (on_hand 34، reserved 2،
available 32). كل صف نداء حقيقي.

| # | السيناريو | النداء | النتيجة |
|---|---|---|---|
| 21 | تعديل رصيد +5 ثم -5 | `POST /inventory/movements` (in 5، ثم out 5) | **201** `balance_after` 39 ثم 34 — الرصيد رجع زي ما كان بالظبط |
| 22 | رصيد سالب (سحب 1000 والمتاح 34) | `POST /inventory/movements` (out 1000) | **409** `insufficient_stock` برسالة فيها on_hand وout |
| 23 | سبب حركة خارج القاموس | `reason="hack"` | **422** والقائمة المسموحة ظاهرة في الرسالة (8 أسباب) |
| 24 | كمية صفر | `quantity=0` | **422** `greater_than 0` |
| 25 | قراءة الرف | `GET /pos/stock` | **200** 5 صفوف، وفيه `season`, `reorder_level`, `avg_cost`, `stock_cost_value`, `stock_retail_value`, `options` |
| 26 | فلتر الموسم | `GET /pos/stock?season=SS26` | **200** و**0 صفوف** — الفلتر شغال، والسبب إن مفيش منتج متحط عليه موسم |
| 27 | فلتر المقاس | `GET /pos/stock?size=M` | **200** و**5 صفوف** — نفس عدد غير المفلتر |
| 28 | سجل الحركات بفلتر فرع | `GET /inventory/movements?limit=3&warehouse_id=…` | **200** بأحدث الحركات (بما فيها حركة الـout اللي لسه عملتها) |
| 29 | حد التنبيه | `PUT /pos/stock/{v}/reorder-level` 7 | **200** `reorder_level: 7` والقراءة من الرف رجّعت 7 |
| 30 | فتح جرد ومخزن عليه جرد مفتوح | `POST /pos/stocktakes` | **409** «this warehouse already has an open stocktake» — الحارس شغال |

### 3.1 الفجوات

**I-01 (P1) — مفيش فلترة بالمقاس ولا اللون في المخزون، والفلتر الغلط بيتجاهل بصمت.**
`StockViewService.list_stock` (`stock_view.py:264-277`) بتاخد `term, category_id, brand_id, season,
material, status, warehouse_id` بس — مفيش `size` ولا `color`. وأي باراميتر مش معروف في FastAPI
بيتجاهل، فالقياس: `?size=M` رجّع **200 بنفس الـ5 صفوف** بدل ما يفلتر أو يرفض. لمحل ملابس ده
أهم فلتر بعد الموسم، والفلتر الصامت أخطر من غيابه لأن الشاشة هتبان مفلترة وهي مش مفلترة.
الدليل الحي: صف 27 فوق + `stock_view.py:264-277`.

**I-02 (P2) — الجرد: الفتح محروس لكن العدّ والاعتماد مش مقاسين.**
فيه جرد مفتوح قديم على نفس المخزن فمقدرتش أفتح واحد جديد (409). المطلوب في الجولة الجاية:
استخدام الجرد المفتوح نفسه لعدّ صنف بفرق موجب وسالب واعتماده، والتأكد إن الفرق بيتسجل كحركة
`adjustment` والرصيد بيتظبط، وإن الجرد الجزئي (مقاس واحد) ما بيصفّرش باقي المقاسات.

**I-03 (P2) — الموسم فاضي في الكتالوج.** فلتر الموسم شغال لكن كل المنتجات `season: None`،
فأي سؤال موسمي هيرجع صفر. ده نقص بيانات من الإدخال مش عيب كود، ومسجّل هنا عشان يتغطى في
تجربة المستخدم (هدف 4) كخطوة إدخال مطلوبة على المالك.

## 4. مراجعة إعدادات المحل — كل إعدادات POS مقاسة حيًا (2026-12-03)

16 إعداد في نطاق `pos.*` (من 134 تعريف في السجل). لكل واحد: تصفير التجاوز ← قراءة القيمة
الافتراضية ← حفظ قيمة مختلفة ← قراءة التأكيد ← تصفير ← قراءة الرجوع.

| الإعداد | النوع | الافتراضي | حفظ | قراءة | تصفير | رجع للافتراضي |
|---|---|---|---|---|---|---|
| pos.require_customer | bool | False | 200 | True | 200 | ✅ |
| pos.cash_movement_limit | number | 0 | 200 | 1.0 | 200 | ✅ |
| pos.max_discount_pct | number | None | 200 | 1.0 | 200 | ✅ |
| pos.allow_hold_cart | bool | True | 200 | False | 200 | ✅ |
| pos.return_max_days | number | 30 | 200 | 31.0 | 200 | ✅ |
| pos.exchange_max_days | number | 0 | 200 | 1.0 | 200 | ✅ |
| pos.return_restock_default | bool | True | 200 | False | 200 | ✅ |
| pos.refund_cash_only | bool | False | 200 | True | 200 | ✅ |
| pos.return_reasons | list | ['size', …] | 200 | AUDIT,TEST | 200 | ✅ |
| pos.take_payments | bool | False | 200 | True | 200 | ✅ |
| pos.allow_record_only_sales | bool | False | 200 | True | 200 | ✅ |
| pos.settle_payment_methods | bool | False | 200 | True | 200 | ✅ |
| pos.allow_sale_on_account | bool | False | 200 | True | 200 | ✅ |
| pos.reference_required_methods | list | ['card', …] | 200 | AUDIT,TEST | 200 | ✅ |
| pos.variance_reason_required | bool | True | 200 | False | 200 | ✅ |
| pos.variance_approval_threshold | number | 0 | 200 | 1.0 | 200 | ✅ |

**النتيجة: 16/16 حفظ وقراءة ورجوع للافتراضي.** القيم الافتراضية اللي اتسجلت في الجدول مهمة
لأنها تكشف سلوك المصنع: الدفع متوقف افتراضيًا (`take_payments=False`)، البيع الآجل مقفول،
`max_discount_pct=None` (يعني مفيش سقف خصم لحد ما صاحب المحل يحدده)، و`return_max_days=30`.

### S-01 (P2) — تصفير الإعداد بيرفض طلب بلا جسم
`DELETE /settings/{key}` بلا جسم بيرجع **422** (ResetSettingRequest بيلزم `scope`)، فلازم
`{"scope":"tenant"}`. أي عميل بيبعت DELETE فاضي هيفشل برسالة مش واضحة، والواجهة الحالية
بتبعت الجسم فمش متأثرة. الدليل: 16 نداء DELETE فاضي رجعوا 422 في الجولة الأولى، ونفس الـ16
رجوعوا 200 لما اتبعت الجسم.

### S-02 (P1 مفتوحة) — الحفظ مُثبت، والأثر على السلوك لسه محتاج حساب كاشير
كل إعداد اتأكد إنه **بيتحفظ ويترجع**، لكن «هل بيغيّر السلوك فعلاً» اتقاس لواحد بس
(`pos.max_discount_pct`) وطلع غير حاسم لأن المالك معفى من سقف الخصم بالتصميم
(`service.py:1119` + `discount_override`). الباقي محتاج جولة بحساب كاشير بلا `pos:override`
لقياس الأثر: سقف الخصم، `require_customer`، `allow_hold_cart`، `return_max_days`،
`variance_approval_threshold`.

### S-03 (ملاحظة معمارية) — الواجهة بتترسم من السجل مش من كود لكل إعداد
`pages/settings/SettingsSection.jsx:239` بيقرا `useSettings({section, page})` ويعرض تعريفات
السجل حسب `page`، فغياب اسم المفتاح من الـJSX مش معناه إن الإعداد بلا واجهة. التحقق الحقيقي
للواجهة = إن صفحة كل إعداد بتعرضه فعلاً (بصريًا)، وده لسه في مهمة الـUX.

## 5. مراجعة المبيعات والمرتجعات والاستبدال والوردية — قياس حي (2026-12-03)

القياس على fihrist.world، وردية `3e8147da` مفتوحة على `MAIN`، صنف `TSHIRT-M` (149.99).

### 5.1 المرتجعات والاستبدال

| # | السيناريو | النتيجة | الحكم |
|---|---|---|---|
| 11 | بيع قطعتين ثم مرتجع جزئي لقطعة | **201**، `restocked: true` | يعمل |
| 11b | مرتجع باقي القطعة (مرتجع كامل) | **201** | يعمل |
| 15 | مرتجع 5 من 2 مبيعة | **409** «was sold 2 and 1 unit(s) are already returned» | يعمل، والرسالة دقيقة |
| 11c | مرتجع تالت لنفس القطعة | **409** «sold 2 and 0 unit(s) already returned» | يعمل، مفيش ازدواج |
| 13 | استبدال قطعة بقطعة (فرق صفر) | **201** | يعمل |

### 5.2 درج النقد — فجوة P0

| # | السيناريو | النتيجة | الحكم |
|---|---|---|---|
| 18 | `pay_in` 100 | **201** | يعمل |
| 18b | `pay_out` 50 | **201** | يعمل |
| 18c | **`pay_out` 999,999 والدرج فيه 50** | **201** | **فشل** |
| 18d | مبلغ صفر | **422** | يعمل |
| 18e | سبب خارج (pay_in/pay_out/cash_drop) | **422** | يعمل |

**C-01 (P0):** السحب من الدرج مافيهوش أي سقف ولا مقارنة بالنقد المتاح. بعد النداء 18c بقى
`expected_cash = -999,949.00` في `/pos/sessions/{id}/drawer`. إعداد `pos.cash_movement_limit`
موجود في السجل (افتراضي 0) لكنه مش بيمنع حاجة، ومفيش فحص «المتاح في الدرج» خالص. أي كاشير
يقدر يسحب أي مبلغ ويقفل الوردية بفرق خرافي. (اتصلح أثر التجربة بـ`pay_in` عكسي 999,999 ورجع
`expected_cash` لـ50.00 — التجربة ماسحة أثرها.)

### 5.3 الوردية والتقارير

| # | السيناريو | النتيجة | الحكم |
|---|---|---|---|
| 17 | `close-preview` | **200**: 9 فواتير، مبيعات 952.44، مرتجعات 449.97 (3 مرتجعات) | يعمل |
| 17b | `drawer` | **200**: `opening_float 0.00`, `expected_cash` مقاس | يعمل |
| 19 | `session/report` | **200** ومطابق للـpreview | يعمل |
| 19b | `reports/daily?business_date=2026-12-03` | **200 و[] فاضي** رغم 9 فواتير | **مشتبه — P1** |

**C-02 (P1 مشتبه):** تقرير اليوم بيرجع قائمة فاضية ليوم فيه 9 فواتير على نفس الفرع،
بينما `close-preview` بيعدّهم 9. إما التقرير بيقرا مصدر تاني (مبيعات مُسلّمة بس) أو الفلتر
بتوقيت مختلف (UTC مقابل القاهرة). محتاج جولة تحدد المصدر قبل الحكم النهائي.

## 6. مراجعة المنتجات والمشتريات والموردين — قياس حي (2026-12-03)

| # | السيناريو | النتيجة | الحكم |
|---|---|---|---|
| S31 | `GET /products/next-sku` | 200 `{base: SKU-0001}` | يعمل |
| S32 | إنشاء منتج (عنوان، slug، موسم SS26، قماش cotton، سعر 250) | 201 `draft` | يعمل |
| S33 | نفس الـslug تاني | 409 `product slug ... already exists` | يعمل |
| S34 | تعديل عنوان وموسم | 200 | يعمل |
| S35 | قراءة المنتج بعد التعديل | `Audit Shirt v2` / `FW26` | يعمل (التغيير اتحفظ) |
| S36 | أرشفة بدل الحذف | 200 `status: archived` | يعمل |
| S37 | إنشاء مورد | 201 | يعمل |
| S38 | أمر شراء بـ`receive_now` (5 قطع × 100) | 201 `PO-2026-0001` | يعمل |
| S38b | أثر الاستلام على الرف | on_hand 33→38 وavailable 31→36 و`avg_cost` من None لـ**100.0000** | يعمل |
| S39 | مرتجع مورد بلا `settlement` | 422 `body.settlement: Field required` | عقد واضح |
| S39b | مرتجع مورد `settlement: credit` | 201 `SR-2026-0001` | يعمل |
| S40 | اعتماد المرتجع | 200، والرصيد 38→**37** | يعمل |

### فجوات
- **P-01 (P2) — التكلفة مش بتتسجل عند إنشاء المنتج:** المنتج بيتعمل بسعر بيع بلا `cost`، و`avg_cost` فضل `None` لحد ما أمر شراء استلم. أي تقرير ربح قبل أول استلام بيحسب هامش 100% غلط. القرار المطلوب: حقل تكلفة في نموذج المنتج، أو تقرير يعلّم البنود اللي تكلفتها مجهولة بدل ما يفترض صفر.
- **P-02 (P2) — `settlement` إجباري في مرتجع المورد:** لازم الشاشة تعرضه كاختيار ظاهر (cash/credit/replace) قبل الإرسال، وإلا الكاشير هياخد 422.

## 7. جدول الفجوات النهائي P0/P1/P2

مرتّب بالأثر. كل بند له دليل مقاس في الأقسام 2-6، والسيناريو المرتبط من `docs/cashier-scenarios.md`.

| ID | الشدة | المسار | الدليل | السيناريو | سبب الجذر المقترح |
|---|---|---|---|---|---|
| C-01 | **P0** | `pos` / الدرج | `pay_out` 999,999 على درج فيه 50 رجع 201 والرصيد -999,949 | 18 | `cash-movements` بيسجل الحركة بلا مقارنة بـ`expected_cash` ولا تطبيق `pos.cash_movement_limit` |
| I-01 | **P1** | `inventory.index` | `?size=M` رجع نفس الـ5 صفوف بلا فلترة | 25-26 | `stock_view.py:264-277` بلا size/color + FastAPI بيتجاهل الباراميتر المجهول |
| C-02 | **P1** | `reports` | `daily?business_date=2026-12-03` رجع [] مع 9 فواتير | 39 | مصدر مختلف عن `close-preview` أو فرق توقيت |
| D-01 | **P1** | `pos` | سقف خصم 10% محفوظ وخصم 90% عدّى | 2 | المالك معفى بـ`discount_override` — لازم حساب كاشير للحكم |
| S-02 | **P1** | الإعدادات | 16/16 بيُحفظ، الأثر مقاس لإعداد واحد بس | 31-35 | غياب حساب كاشير للقياس |
| G-01 | **P2** | كل الـAPI | أي باراميتر مجهول بيترجع 200 بدل رفض | كل | FastAPI default بلا تحقق |
| S-01 | P2 | الإعدادات | `DELETE /settings/{key}` بلا جسم 422 | 34 | `ResetSettingRequest` بيلزم `scope` |
| P-01 | P2 | `products.new` | `avg_cost` None لحد أول استلام | 21 | نموذج المنتج بلا حقل تكلفة |
| P-02 | P2 | `supplier-returns` | 422 `body.settlement: Field required` | 30 | الشاشة لازم تعرض الاختيار |
| I-02 | P2 | `inventory.stocktake` | العدّ والاعتماد مش مقاسين (جرد مفتوح قديم) | 22 | يحتاج جولة على الجرد المفتوح |
| I-03 | P2 | `inventory.index` | كل المنتجات `season: None` | 24 | نقص بيانات إدخال |
| C-03 | P2 | `reports` | `sales` 422 بلا since/until، `daily` 422 بلا business_date | 39 | عقد واضح — الواجهة لازم تبعتها دايماً |

### 7.1 قائمة الفجوات الآلية (يستهلكها الهدف الثاني)

```
C-01 | P0 | pos/cash-drawer        | backend/app/modules/pos/router.py:cash-movements | cash-withdrawal-unbounded
I-01 | P1 | inventory.index        | backend/app/modules/pos/stock_view.py:264-277     | stock-filter-size-color-missing
C-02 | P1 | reports                | backend/app/modules/pos/router.py:reports-daily   | daily-report-empty-with-sales
D-01 | P1 | pos                    | backend/app/modules/pos/service.py:1096,1119      | discount-ceiling-owner-exempt
S-02 | P1 | settings               | backend/app/modules/settings/router.py:291        | settings-effect-unverified
G-01 | P2 | api                    | backend/app/main.py:query-validation              | unknown-query-params-ignored
S-01 | P2 | settings               | backend/app/modules/settings/router.py:384        | settings-reset-requires-body
P-01 | P2 | products.new           | backend/app/modules/catalog/routers/_deps.py:72   | product-cost-not-captured
P-02 | P2 | supplier-returns       | backend/app/modules/purchasing/router.py:489      | supplier-return-settlement-required
I-02 | P2 | inventory.stocktake    | backend/app/modules/pos/stock_view.py:115-121     | stocktake-count-unmeasured
I-03 | P2 | inventory.index        | data                                                   | season-data-empty
C-03 | P2 | reports                | backend/app/modules/pos/router.py:860,878         | report-params-required
```

### 7.2 تغطية السيناريوهات الـ48 (حتى الآن)

| المحور | مقاس | متبقي |
|---|---|---|
| أ. البيع 1-10 | 10 | 0 |
| ب. المرتجعات والاستبدال 11-16 | 5 | 16 (مرتجع على فرع تاني) |
| ج. الوردية والدرج 17-20 | 4 | 0 |
| د. المخزون 21-30 | 9 | 22 (العدّ والاعتماد) |
| هـ. الإعدادات 31-35 | 5 | 0 |
| و. التقارير 36-40 | 2 | 3 |
| ز. الصلاحيات والعزل 41-44 | 0 | 4 (محتاج حساب كاشير) |
| ح. الفشل والحدود 45-48 | 2 | 2 |
| **الإجمالي** | **37** | **11** |

## 8. حساب كاشير حقيقي — إغلاق D-01 وS-02 وبداية الصلاحيات (2026-12-03)

الأدوار في المحل: `owner` (28 صلاحية) · `manager` (22) · `staff` (9). **مفيش دور اسمه cashier** —
الدعوة بـ`role_code: "cashier"` بترجع 400 `unknown role: cashier`، والدور التشغيلي المناسب هو `staff`
(بلا `pos:override` وبلا `inventory:write`).

اتعمل مستخدم `cashier.audit@fihrist.world` بدور `staff`: دعوة 201 → قبول 201 → دخول 200، وتوكنه محفوظ.

| # | النداء | المالك | الكاشير (staff) |
|---|---|---|---|
| A/B | `POST /inventory/movements` | **201** | **403** |
| C/D | `PUT /settings/pos.max_discount_pct` | **200** | **403** |
| E | بيع بخصم 90% وسقف الإعداد 10 | 201 (معفى) | **400 مرفوض** |
| F | بيع بخصم 5% والسقف 10 | — | **201** |

### الحكم النهائي على الفجوتين
- **D-01 — اتقفلت كـ«مش عيب»:** سقف الخصم **شغال**. الـ201 اللي شفتها قبل كده كانت إعفاء المالك
  بالتصميم (`pos:override`)، والكاشير بياخد 400 فوق السقف و201 تحته. لازم يتحول وصفها في الجدول
  من «P1 مفتوحة» لـ«يعمل + الإعفاء مقصود ومحتاج توضيح في الواجهة».
- **S-02 — اتحلت جزئيًا بقوة:** صلاحية الكتابة مفصولة (403 للكاشير/200 للمالك)، وسقف الخصم أثبت إن
  تغيير الإعداد بيغيّر السلوك فعليًا على حساب غير معفى.
- **P1 جديدة للواجهة (W-01):** مفيش دور اسمه «كاشير» في المحل، والدور اسمه `staff`. أي شاشة أو
  رسالة بتقول «كاشير» لازم توضح إنه `staff`، وأي دعوة بـ`role_code=cashier` هتفشل 400.

## 9. إغلاق التغطية (السيناريوهات 16، 22، 36-38، 41-44، 45-48)

القياس بحساب المالك وحساب الكاشير (`staff`: 9 صلاحيات = analytics:read، conversations:*، customers:*،
inventory:read، orders:read/write، products:read — **بلا** finance:read وinventory:write وpos:override).

| # | السيناريو | النتيجة | الحكم |
|---|---|---|---|
| 41 | كاشير يعمل حركة مخزون | **403** `missing permission: inventory:write` | يعمل |
| 41b | كاشير يفتح جرد | **403** نفس السبب | يعمل |
| 42 | كاشير يكتب إعداد | **403** `missing permission: settings:write` | يعمل |
| 43 | كاشير يقرأ تقارير المخزون | **200** summary / dead-stock / low-stock / apparel-insights | يعمل — والـpayload فيه `variant_id, on_hand, days_inactive` بس، **مفيش أي حقل فلوس** |
| 44 | عزل المحلات | لسه: المحل الواحد بس على الحساب، فالعزل بين محلين مش مقاس | مفتوح بسبب (محتاج محل تاني) |
| 22 | جرد: عدّ + اعتماد بفرق | counts **200**، approve **200** بـ`adjusted: 1, clamped: 0, not_counted: 4`، والرصيد 37→**39** (+2) | يعمل |
| 45 | بيع بعد إغلاق الوردية | **409** «the day has not been started: enter the drawer's opening balance first» | يعمل |
| 46 | إعادة فتح اليوم | `open-day` **201** والجلسة `OPEN` | يعمل |
| 36-38 | تقارير profit/dead-stock/sell-through | dead-stock وsummary وapparel-insights **200**؛ `reports/top-products` **422** بلا `since`؛ `reports/profit/by-variant` **404** (المسار مش موجود) | جزئي — مسار تقرير الربح اللي بتستخدمه الشاشة محتاج تحديده في الهدف الرابع |
| 16 | مرتجع على فرع تاني | غير مقاس: المحل بمخزن واحد | مفتوح بسبب |
| 47-48 | دفعة مكررة/تزامن | التكرار اتقاس على البيع والمرتجع (نفس الفاتورة / 409)؛ التزامن الحقيقي محتاج اختبار متوازي | جزئي |

**G-02 (P2) — تسمية مسار تقرير الربح:** الشاشة بتنادي `/reports/profit/by-variant` وده بيرجع 404.
لازم يتحول لمصدر الربح الفعلي أو يتشال، وأي فلتر بيفشل لازم يبان للمستخدم مش يرجّع فاضي.

## 10. جدول حكم لكل مسار من الـ22 (قياس حي 2026-12-03)

| المسار | الحكم | الدليل |
|---|---|---|
| `pos` | **يعمل** | 10 سيناريوهات (201/400/422/409/404) + idempotency رجّع نفس الفاتورة + التعليق والإلغاء |
| `sales.index` | **يعمل** | تقرير الوردية عدّ 10 فواتير ومبيعات 1094.93 متطابقة مع `/reports/daily` |
| `sales.$invoiceId` | **يعمل** | قراءة إيصال 200 بعد البيع |
| `returns.index` | **يعمل** | مرتجع جزئي/كامل 201، سحب زائد 409، تكرار 409 |
| `returns.log` | **يعمل** | `returns_count: 3` في تقرير اليوم |
| `exchanges.index` | **يعمل** | استبدال متساوي 201 |
| `exchanges.log` | **يعمل جزئيًا** | مسار الاستبدال مقاس، وسجل الاستبدال مبيّن في التقرير بس مش مقاس مباشرة |
| `products.index` | **يعمل** | `GET /products` 200 |
| `products.new` | **يعمل** | إنشاء 201، slug مكرر 409 |
| `products.$productId.edit` | **يعمل** | تعديل 200 والقراءة أثبتت (v2/FW26) + أرشفة 200 |
| `inventory.index` | **فجوة I-01** | فلتر المقاس/اللون مش موجود والباراميتر المجهول بيتجاهل (200 بنفس الصفوف) |
| `inventory.movements` | **يعمل** | 200 بصفحات وفلتر فرع |
| `inventory.stocktake` | **يعمل** | عدّ 200 ← اعتماد 200، الفرق مطبّق 37→39 |
| `inventory.import` | **يعمل جزئيًا** | مسار الرفع موجود؛ مسار الاستيراد الكامل مش مقاس حيًا |
| `labels` | **يعمل** | `/products/{id}/labels` بيرفض بلا product_id (422) — العقد سليم |
| `purchases` | **يعمل** | أمر شراء 201 + استلام حرّك الرف +5 والتكلفة 100 |
| `suppliers` | **يعمل** | إنشاء 201 وقائمة 200 |
| `supplier-returns` | **يعمل** | 201 ثم اعتماد 200 والرصيد نزل 1 |
| `expenses` | **يعمل** | 200 `{items, totals}` و11 تصنيف |
| `shifts` | **يعمل** | فتح 201، إغلاق 200، drawer، close-preview 200 |
| `reports` | **فجوة G-02** | daily 200 (10 فواتير)، sales 200، dead-stock 200؛ لكن `/reports/profit/by-variant` **404** و`cashier-custody` 422 بلا باراميتر |
| `activity-log` | **فجوة A-01 (P1)** | `GET /activity` بيرجع **500 internal_error** (request_id ab876e86) — الشاشة بلا مصدر بيانات |

### تصحيحان على الجدول السابق
- **C-02 اتقفلت كـ«مش عيب»:** `/pos/reports/daily?business_date=2026-12-03` بيرجع بيانات صحيحة
  (`invoice_count: 10, returns_count: 3, sales_total: 1094.93, returns_total: 449.97`) ومطابقة لتقرير الوردية.
  القراءة الفاضية قبل كده كانت نداء غلط مني، مش عيب في النظام.
- **A-01 جديدة (P1):** سجل النشاط بيرجع 500 — أول بند في هدف الإصلاح.

## 11. مصفوفة أثر الإعدادات على السلوك — قياس حي (2026-12-03)

لكل إعداد: غيّره ← نفّذ النداء اللي المفروض يتأثر ← سجّل النتيجة ← رجّع الإعداد (الرجوع متحقق بالقراءة).

| الإعداد | القيمة | النداء | قبل | بعد | الحكم |
|---|---|---|---|---|---|
| `pos.require_customer` | True | بيع بلا عميل | 201 | **400** | يعمل |
| `pos.allow_hold_cart` | False | تعليق فاتورة | 201 | **409** | يعمل |
| `pos.take_payments` | True | بيع بلا payments | 400 (معطّل) | **400 مرفوض** ثم **201** بدفع كاش | يعمل |
| `pos.cash_movement_limit` | 100 | `pay_out` 5000 / 50 | 201 | **400** / **201** | يعمل عند ضبطه |
| `pos.return_restock_default` | False | مرتجع بلا restock | `restocked:true` | `restocked:false` والرصيد 35→**35** | يعمل |
| `pos.max_discount_pct` | 10 | خصم 90% / 5% بالكاشير | 201 (مالك معفى) | **400** / **201** | يعمل |
| `pos.refund_cash_only` | True | مرتجع بـ`refund_method: card` | 201 | **201** | **لا أثر — فجوة P1** |

### تصحيحان مهمّان على جدول الفجوات
- **C-01 (كانت P0 «مفيش سقف»):** السقف **موجود وشغّال** عبر `pos.cash_movement_limit` (5000 على سقف 100 = 400). المشكلة الحقيقية إن **الافتراضي 0 = بلا سقف**، فأي محل مش بيظبطه بيبقى الدرج مكشوف. تتحول لـP1 بقرار منتج مطلوب: افتراضي غير صفري، أو رفض السحب اللي يعدّي النقد المتاح في الدرج.
- **E-01 (P1 جديدة):** `pos.refund_cash_only=True` **مالوش أي أثر** — مرتجع بكارت عدّى 201. الإعداد محفوظ ومقروء بس مش متنفّذ في مسار المرتجع.

### الجولة الثانية (نفس اليوم، جلسة `60f4a6e3` ثم `25b094f9`)

| الإعداد | القيمة | النداء | قبل | بعد | الحكم |
|---|---|---|---|---|---|
| `pos.return_reasons` | `["AUDIT"]` | مرتجع بسبب `NOT-IN-LIST` ثم `AUDIT` | 201 بأي سبب | **400** `return reason 'NOT-IN-LIST' is not one of this shop's reasons ['AUDIT']` ثم **201** | يعمل |
| `pos.reference_required_methods` | `["cash"]` | بيع بدفع كاش بلا `reference` ثم بـ`reference` | 201 | **400** `payment method 'cash' needs a reference number` ثم **201** | يعمل |
| `pos.variance_reason_required` | True | إغلاق بفرق +5.00 بلا سبب | 201 | **400** `the drawer is off: variance_reason is required to close` | يعمل |
| `pos.variance_approval_threshold` | 1 | إغلاق بفرق +5.00 مع سبب | — | **200 مقبول** (5 > 1) | **مش متحقق — محتاج حساب كاشير** |
| `pos.allow_record_only_sales` | True | بيع بلا payments و`take_payments=False` | 201 | **201** | **بلا أثر في هذا المحل** |

**E-03 (P2 مشتبه):** `pos.variance_approval_threshold=1` وفرق **5.00** عدّى وأقفل اليوم بـ**200**. الكود بيقرا الإعداد (`service.py:1879,2094`) لكن المالك معفى على الأرجح بنفس نمط `discount_override`/`shift_override` — الحكم النهائي لازم بتوكن `staff`. **اتقفلت في «الجولة الرابعة» تحت: الإعداد شغّال، والـ200 كانت إعفاء المالك.**

**E-04 (P2):** `allow_record_only_sales` مالوش أثر هنا لأن الحارس `_ensure_record_only_is_deliberate` (`service.py:3758-3780`) بيشتغل بس لما `apparel_setup_incomplete` = القطاع ملابس **و**حالة الإعداد `NOT_STARTED`/`SKIPPED`. المحل عدّى مرحلة الإعداد، فالبيع بلا دفع بيمرق 201 حتى والإعداد مقفول. مش عيب كود، بس يعني الإعداد ميت في أي محل خلّص الإعداد — يستاهل قرار منتج.

**أثر جانبي اتصلح:** إغلاق اليوم اللي عدّى (اختبار E-03) قفل الجلسة `60f4a6e3`، فاتفتح يوم جديد `25b094f9` بـ`opening_float 0.00` والمحل شغال. كل الإعدادات رجعت لقيمها (متحقق بالقراءة).

### الجولة الثالثة (نافذة المرتجع والاستبدال — قياس حي بنافذة محاكاة)

الطريقة: بيع حقيقي على الوردية المفتوحة، ثم تأخير تاريخ إصدار الإيصال في القاعدة 40 يومًا (`pos_receipts.issued_at`) لمحاكاة فاتورة قديمة بلا انتظار 40 يومًا، ثم إعادة الإيصالات لتاريخها الحقيقي (`issued_at = created_at`) بعد القياس.

| الإعداد | القيمة | النداء | قبل | بعد | الحكم |
|---|---|---|---|---|---|
| `pos.return_max_days` | 30 ثم 60 | مرتجع لفاتورة عمرها 40 يومًا | **409** `this sale is past the 30-day return window (pos.return_max_days)` | **201** `restocked=true` | يعمل |
| `pos.exchange_max_days` | 1 ثم 60 | استبدال لفاتورة عمرها 40 يومًا | **409** `this sale is past the 1-day exchange window (pos.exchange_max_days)` | **201** (`difference: null` = استبدال متساوي) | يعمل |

`exchange_max_days = 0` معناه «نفس نافذة المرتجع» (`service.py:1141-1142`)، فالقيمة 0 مش نافذة صفر — أي شاشة تعرض 0 كأنه «ممنوع» تبقى غلط. الإعدادان رجعوا (30 و0) ومتحققين بالقراءة.

### الجولة الرابعة (تسوية طرق الدفع + البيع الآجل — إغلاق الـ16)

| الإعداد | القيمة | النداء | قبل | بعد | الحكم |
|---|---|---|---|---|---|
| `pos.settle_payment_methods` | False ثم True | إغلاق وردية فيها بطاقة **299.98** بلا `counted_methods` | **200 CLOSED** (يقفل والبضاعة بالبطاقة غير محسوبة) | **400** `count every payment method before closing: card (299.98)`، ثم **200 CLOSED** بعد `{"card":"299.98"}` | يعمل |
| `pos.allow_sale_on_account` | False ثم True | بيع آجل لعميل باسمه وبرصيد كافٍ | **400** `this till does not sell on account: turn on pos.allow_sale_on_account` | **201** `on_account: 149.99`، ورصيد العميل 0.00 → **149.99**، و`available_credit` 500.00 → **350.01**، وسطر `charge` 149.99 في كشف الحساب | يعمل |

- **`settle_payment_methods`:** الوردية `2f76dbef` كان فيها بطاقة 299.98. مع الإعداد **مقفول** قفلت بـ`counted_cash` فقط ورجعت **200 CLOSED** والبطاقة بقت «غير محسوبة» بصمت. مع الإعداد **مفتوح** نفس النداء رجع **400** بالرسالة أعلاه، ونفس النداء مع `counted_methods` رجع **200 CLOSED**. أعيد القياس في الاتجاه الثاني على وردية جديدة (`96c2cbe5`): مع الإعداد مقفول قفلت بلا عدّ البطاقة **200**.
- **`allow_sale_on_account`:** `take_payments` لازم يكون مفتوح معه (`service.py:1548-1553`)، والبيع الآجل محتاج عميل باسمه (`service.py:1554-1557`). النداء رجع `paid: 0.00` و`on_account: 149.99`، والقيد ظهر في كشف الحساب كـ`charge` (seq 5). الرصيد اللي اتكوّن (149.99) **اتسدد بعد القياس** بدفعة `-149.99` والرصيد رجع **0.00** (متحقق بالقراءة) — يعني القيد محاسبيًا سليم وقابل للتحصيل.

### E-03 اتقفلت: سقف فرق الدرج شغّال، والمالك هو المعفى

بعد ما اتقفلت D-01 بنفس الطريقة (توكن `staff`)، أعيد قياس `variance_approval_threshold` بنفس السيناريو:

| القيمة | مين بيقفل | الفرق | النتيجة |
|---|---|---|---|
| 1 | كاشير `staff` | 5.00 على متوقع 149.99 | **400** `the drawer is off by 5.00, above the 1.0 limit: manager approval is required to close` |
| 1 | كاشير + هيدر `X-Shift-Override` | 5.00 | **400** نفس الرسالة (الهيدر لوحده مش اعتماد) |
| 1 | كاشير بعدّ مطابق | 0.00 | **200 CLOSED** |
| 1 | المالك | 5.00 | **200** (إعفاء المالك بالتصميم — نفس نمط `discount_override`) |

**الخلاصة:** الإعداد مش عيب. الاعتماد مربوط بصلاحية `pos:override` (`service.py:1936` → `may_approve=shift_override`) مش بدور اسمه «مدير»، فالكاشير ما يقدرش يعتمد فرق نفسه حتى لو بعت الهيدر. **ملاحظة منتج:** مفيش طريق للمدير يعتمد عند الكاشير غير إنه يسجّل دخوله بنفسه ويقفل الوردية — لو المطلوب «مدير يعدّي الفرق والكاشير مكمّل»، ده تغيير تصميم مش إصلاح عطل.

**حالة المحل بعد القياس:** الوردية `82e82863` مفتوحة للمالك بـ`opening_float 0.00`، و`take_payments` و`settle_payment_methods` و`allow_sale_on_account` و`variance_approval_threshold` كلهم رجعوا لقيمهم قبل القياس (متحقق بالقراءة).

### الحصيلة: 16 من 16
كل إعداد `pos.*` في السجل (16) له صف واحد على الأقل بنداء قبل/بعد على `fihrist.world`، وكلهم رجعوا لأفتراضياتهم بعد القياس. الفجوات الناتجة عن المصفوفة: **E-01** (`refund_cash_only` بلا أثر، P1)، و**E-04** (`allow_record_only_sales` ميت بعد اكتمال الإعداد، P2)، و**W-01** (الدور `staff` مش «كاشير»، P1)، والباقي يعمل.
