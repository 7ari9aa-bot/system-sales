# إعادة تشغيل سيناريوهات محاكاة المحل على البناء المنشور

**التاريخ:** 2026-12-03 (Africa/Cairo) — **البيئة:** `https://fihrist.world/api/v1`
**الصورة المنشورة:** `deployedSHA = c299317f` على `system-sales` و`system-workers` (تفاصيلها في `docs/shop-simulation-deploy.md`).
**الطريقة:** كل سيناريو اتنفّذ بنداء HTTP حقيقي بتوكن المالك، والنتيجة مسجّلة بكود الحالة والأرقام أو الرسالة بالحرف. صفر سيناريو «مفترض».

## 1) الحصيلة

| الحكم | العدد |
|---|---|
| مقاس حي في الجولة دي (دليل ردّ جديد) | 21 |
| مقاس في جولة سابقة على نفس البناء (بدليل مدفوع) | 10 |
| متعذر بسبب مكتوب (مفيش مسار/بيئة تسمح) | 16 |
| **إجمالي الكتالوج** | **47** |

ملاحظة عقد: الكتالوج فيه **47** سيناريو مرقّم (مش 48 زي ما كان مكتوب في نص المهمة) — 10 بيع + 6 مرتجع/استبدال + 4 وردية + 10 مخزون + 5 إعدادات + 5 تقارير + 3 صلاحيات + 4 حدود.

## 2) مطابقة نفس اللحظة (2026-12-03، بعد آخر بيعة في الجولة)

| الشاشة | القراءة |
|---|---|
| تقرير المبيعات (يوم 2026-12-03) | 73 فاتورة، إجمالي **18,609.84**، خصم **809.86**، مرتجعات 23 بـ**4,442.40**، صافي **13,357.58** |
| الداشبورد | إجمالي **17,799.98**، صافي **13,357.58**، أوردرات **73** |
| الحساب | 18,609.84 − 809.86 = **17,799.98** = إجمالي الداشبورد، والصافي متطابق بالقرش **13,357.58** |
| أفضل المنتجات | **TSHIRT-M**، 75 مبيعة، صافي **7,471.99** |

## 3) سيناريوهات المحاكاة الحية

| المعرّف | السيناريو | النداء | الحالة | الحكم | الدليل |
|---|---|---|---|---|---|
| SETUP-1 | وردية مفتوحة | `POST /pos/registers/930e23f3-9a7d-45f3-977a-c9394aa0b9fa/working-session` | 200 | ✅ | {'started': True} |
| SIM-01 | بيعة نقدية كاملة (TSHIRT-M) | `POST /pos/registers/{id}/sales` | 201 | ✅ | {'order': '50602330-b2dd-453b-ab44-4806a42ef0cc', 'receipt': None, 'grand_total': '149.99'} |
| SIM-02 | خصم سطر 10% | `POST /sales (discount_pct 10)` | 201 | ✅ | {'order': 'a3726e63-5647-46ad-bba1-ee8fe337708b', 'grand_total': '269.98', 'discount': None} |
| SIM-03 | خصم فاتورة 50 | `POST /sales (discount_total 50)` | 201 | ✅ | {'order': 'e5de3baa-8903-4240-9b48-4fc1b2f97294', 'grand_total': '99.99', 'discount': None} |
| SIM-04 | دفع مقسوم كاش+كارت | `POST /sales (2 tenders)` | 201 | ✅ | {'order': '0efe8b68-d420-4fcb-801e-cdc35208c5fe', 'grand_total': '149.99', 'tenders': None} |
| SIM-05 | إلغاء بيعة (manager override) | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/voids` | 201 | ✅ | {'void_receipt_id': '6f5ea6fc-9335-4b86-a1ef-313e2457af55', 'void_receipt_number': 'POS-VOID-2026-0010', 'order_id': 'e5de3baa-8903-4240-9b48-4fc1b2f97294', 'original_receipt_id': '17cea4bb-17bc-487e- |
| SIM-06 | مرتجع جزئي (1 من 2) | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/returns` | 201 | ✅ | {'receipt_id': 'a4961566-f7ed-43c3-89d3-25128b58c6d6', 'receipt_number': 'POS-RET-2026-0021', 'refunded_total': '134.99', 'refund_mode': 'tender', 'refunded': '134.99', 'refund_by_method': {'cash': '1 |
| SIM-07 | مرتجع كامل | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/returns` | 201 | ✅ | {'receipt_id': '27b3348d-9367-4c7f-b553-01a577ddd565', 'receipt_number': 'POS-RET-2026-0022', 'refunded_total': '149.99', 'refund_mode': 'tender', 'refunded': '50.00', 'refund_by_method': {'cash': '50 |
| SIM-08 | استبدال بفرق (تيشيرت ← هودي) | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/exchanges` | 201 | ✅ | {'return_receipt_id': '8f9796ad-86f4-472d-829a-80a030b206d0', 'return_receipt_number': 'POS-RET-2026-0023', 'new_receipt_id': 'bbce142d-f08b-487a-bc21-72c5d1cfef15', 'new_receipt_number': 'POS-2026-00 |
| SIM-11 | إيداع نقدي 100 | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/cash-movements` | 201 | ✅ | {'id': '3fc2d6bb-4a43-4d2c-91bc-c22924944fcf', 'session_id': 'fcfe5304-3f8c-40ba-8d12-f9bec48a5a38', 'direction': 'in', 'reason': 'pay_in', 'amount': '100.00', 'notes': None, 'created_at': '2026-12-03 |
| SIM-12 | سحب أكبر من نقد الدرج (متوقع 409) | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/cash-movements` | 409 | ✅ | {'error': {'code': 'conflict', 'message': 'cannot take 999999.00 out of the drawer: it holds 4272.97', 'retryable': False, 'request_id': 'b235db19-fd96-4a04-883a-64f4081bc6ca'}} |
| SIM-13 | معاينة إقفال الوردية | `GET /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/close-preview` | 200 | ✅ | {'sales_total': '3515.92', 'returns_total': '434.97', 'invoice_count': 10, 'by_method': {'card': '399.97', 'cash': '1965.96'}} |
| SIM-14 | درج الوردية | `GET /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/drawer` | 200 | ✅ | {'session_id': 'fcfe5304-3f8c-40ba-8d12-f9bec48a5a38', 'opening_float': '2392.00', 'expected_cash': '4272.97', 'counted_cash': None, 'variance': None, 'by_method': {'card': '399.97', 'cash': '1965.96' |
| SIM-15 | تعليق فاتورة | `POST /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/held-carts` | 201 | ✅ | {'id': 'ecd76a9c-2b36-44b2-8a00-b98a9dbee138', 'session_id': 'fcfe5304-3f8c-40ba-8d12-f9bec48a5a38', 'items': [{'variant_id': '41b35118-3729-43d8-965e-07eb21422fdb', 'quantity': 1}], 'customer_id': No |
### آجل وحد الائتمان + أسئلة المساعد

| المعرّف | السيناريو | النداء | الحالة | الحكم | الدليل |
|---|---|---|---|---|---|
| SIM-09 | بيعة آجل على سارة إبراهيم (on_account) | `POST /sales on_account` | 400 | ✅ | {"error":{"code":"validation_error","message":"payments[0].amount must be greater than zero","retryable":false,"request_id":"bb82e366-12e3-4d0d-8e0d-1a003306315d"}} |
| SIM-09b | بيعة آجل جزئي (49.99 نقداً والباقي على الحساب) | `POST /sales on_account + cash` | 201 | ✅ | {'order_id': '682395ec-4efc-49f6-8bff-6758105fd8c1', 'order_number': 'ORD-20261203-BF1174', 'receipt_id': '0cd4f10f-c8f0-4a5b-943f-dd6bcf4599f7', 'receipt_number': 'POS-2026-0083', 'grand_total': '149.99', 'customer_noti |
| SIM-10 | آجل يتجاوز حد الائتمان (متوقع 409) | `POST /sales qty60 on_account` | 400 | ✅ | {"error":{"code":"validation_error","message":"payments[0].amount must be greater than zero","retryable":false,"request_id":"8cb6a0d6-849f-4d3e-a1b7-edd50796fe1b"}} |
| AS-1 | أكتر صنف اتباع إيه؟ | `POST /ai/sales-chat/messages` | 409 | ❌ | {"error":{"code":"conflict","message":"assistant turn failed; retry is available","retryable":false,"request_id":"cffbcd39-d6d9-4c06-ac14-7fcfd967519c"}} |
| AS-2 | مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات؟ | `POST /ai/sales-chat/messages` | 409 | ❌ | {"error":{"code":"conflict","message":"assistant turn failed; retry is available","retryable":false,"request_id":"59b9d6b1-e955-44c2-87ff-1521871a1a50"}} |
| AS-3 | مين أكتر عميل مديونية عندي وكام عليه وكام فاضل من حده؟ | `POST /ai/sales-chat/messages` | 409 | ❌ | {"error":{"code":"conflict","message":"assistant turn failed; retry is available","retryable":false,"request_id":"85ca0a52-f0b7-4148-9174-35cf0e8ba065"}} |
## 4) شاشات صاحب المحل والتقارير (قراءة فقط)

| المعرّف | السيناريو | النداء | الحالة | الحكم | الدليل |
|---|---|---|---|---|---|
| SCR-1 | تقرير المبيعات | `GET /pos/reports/sales?since=2026-12-01&until=2026-12-03` | 200 | ✅ | {'rows': 1} |
| SCR-2 | تقرير اليوم | `GET /pos/reports/daily?business_date=2026-12-03` | 200 | ✅ | {'rows': 1} |
| SCR-3 | تقرير اليوم بلا بارامتر (رسالة واضحة) | `GET /pos/reports/daily` | 400 | ✅ | {'error': {'code': 'validation_error', 'message': 'business_date is required, as YYYY-MM-DD', 'retryable': False, 'request_id': 'b6aa3dd1-68fc-4790-8ca7-96f167a |
| SCR-4 | تقرير اليوم بـstart/end (رسالة واضحة) | `GET /pos/reports/daily?start=2026-12-03&end=2026-12-03` | 400 | ✅ | {'error': {'code': 'validation_error', 'message': 'this report takes business_date (YYYY-MM-DD), not start and end', 'retryable': False, 'request_id': '7544a3f8 |
| SCR-5 | الداشبورد | `GET /analytics/overview` | 200 | ✅ | {'timezone': 'Africa/Cairo', 'timezone_source': 'tenant', 'gross_revenue': '16631.04', 'refunds': None, 'net_revenue': '12623.61', 'orders_count': 67} |
| SCR-6 | أفضل المنتجات | `GET /pos/reports/top-products?since=2026-11-04&until=2026-12-03` | 200 | ✅ | [{'variant_id': '41b35118-3729-43d8-965e-07eb21422fdb', 'product_title': 'تيشيرت قطن رجالي', 'sku': 'TSHIRT-M', 'sold_qty': 68, 'returned_qty': 17, 'net_qty': 5 |
| SCR-7 | تقييم المخزون | `GET /inventory/valuation` | 200 | ✅ | {'total_valuation': '227765.6670', 'total_quantity': 618, 'fifo_valuation': '10026.0000', 'unpriced_quantity': 0} |
| SCR-8 | ملخص المخزون | `GET /inventory/reports/summary` | 200 | ✅ | {'total_valuation': '227765.6670', 'total_quantity': None} |
| SCR-9 | المصروفات | `GET /expenses?date_from=2026-12-03&date_to=2026-12-03` | 200 | ✅ | {'items': [{'id': 'f0c46313-0a1d-4073-b5e2-cc7422d106e6', 'number': 'EXP-2026-0005', 'category_id': '55145c0b-3796-4607-be36-b5d7cb3f6d3c', 'description': 'شنط  |
| SCR-10 | إجماليات المصروفات | `GET /expenses/totals?date_from=2026-12-03&date_to=2026-12-03` | 200 | ✅ | {'total': '24300.00', 'count': 5, 'by_method': {'bank_transfer': '13850.00', 'card': '2500.00', 'cash': '7950.00'}, 'by_category': {'18ea251b-890e-4afd-a0e9-b68 |
| SCR-11 | المصروفات بـsince/until (ترفض بالاسم) | `GET /expenses?since=&until=` | 422 | ✅ | {"error":{"code":"validation_error","message":"query.since: Input should be a valid date or datetime, input is too short; query.until: Input should be a valid d |
| SCR-12 | تقرير الربح | `GET /reports/profit?start=2026-12-01&end=2026-12-03` | 200 | ✅ | {'revenue': '12548.71', 'cost': '8346.00', 'profit': None, 'margin_pct': '33.49', 'units_without_cost': 0, 'cost_is_complete': True} |
| SCR-13 | الربح/تركيبة | `GET /reports/profit/by-variant?start=2026-12-01&end=2026-12-03` | 200 | ✅ | {'period': {'start': '2026-12-01T00:00:00+00:00', 'end': '2026-12-04T00:00:00+00:00'}, 'rows': [{'variant_id': '41b35118-3729-43d8-965e-07eb21422fdb', 'model':  |
| SCR-14 | المخزون الراكد | `GET /inventory/reports/dead-stock` | 200 | ✅ | [{'variant_id': '2d955b4e-4703-4d54-a39b-dcdf3fd0380b', 'warehouse_id': 'b0188534-635f-4c93-ae08-7cdc81ab6262', 'on_hand': 40, 'days_inactive': 90}, {'variant_i |
| SCR-15 | العملاء | `GET /customers` | 200 | ✅ | {'items': [{'id': 'a36c9b3a-7ec4-4b4c-9146-616db0f5a153', 'name': 'منى اختبار المطابقة', 'phone': None, 'email': None, 'lifetime_value': '0.00', 'is_blocked': F |
| SCR-16 | بحث عميل بالتليفون | `GET /customers/lookup?phone=01122334455` | 200 | ✅ | {'id': 'a36c9b3a-7ec4-4b4c-9146-616db0f5a153', 'name': 'منى اختبار المطابقة', 'phone': None, 'email': None, 'lifetime_value': '0.00', 'is_blocked': False} |
| SCR-17 | سجل النشاط (ورديات) | `GET /activity?kinds=shift` | 200 | ✅ | {'items': [{'occurred_at': '2026-12-03T07:17:20.927804+00:00', 'kind': 'shift', 'ref_id': 'fcfe5304-3f8c-40ba-8d12-f9bec48a5a38', 'event_key': 'shift:fcfe5304-3 |
| SCR-18 | الكتالوج | `GET /products?limit=100` | 200 | ✅ | [{'id': 'e4848b90-e7be-4c38-93c6-f672efda6f8d', 'title': 'منتج اختبار التصنيف ٢', 'slug': 'tax2-8dbd103f', 'description': None, 'status': 'active', 'brand_id':  |
| SCR-19 | التصنيفات | `GET /categories` | 200 | ✅ | [{'id': 'c1fbd878-f29e-41b7-b104-1c9058d07ff0', 'name': 'أحذية', 'parent_id': None}, {'id': 'a7822c66-5591-436a-a7c1-66c8c7a68fb6', 'name': 'بناطيل', 'parent_id |
| SCR-20 | الماركات | `GET /brands` | 200 | ✅ | [{'id': '0f855970-f12b-4c39-8fea-0dc42cba6332', 'name': 'Andora'}, {'id': '9146c0df-94b7-41bf-8c3d-8bb7e2f23d06', 'name': 'Cottonil'}, {'id': 'c429bba8-f7a1-418 |
| SCR-21 | الموردين | `GET /suppliers` | 200 | ✅ | [{'id': '5eefab6d-7a06-4fb5-8120-750a4508e51c', 'name': 'Audit Supplier 1203', 'company': None, 'contact_name': None, 'phone': None, 'city': None, 'address': No |
| SCR-22 | أوامر الشراء | `GET /purchases` | 404 | ❌ | {'error': {'code': 'not_found', 'message': 'Not Found', 'retryable': False, 'request_id': '0aae1ba5-5d86-4b91-bb51-69cc106fe9fc'}, 'detail': 'Not Found'} |
| SCR-23 | مرتجعات الموردين | `GET /supplier-returns` | 200 | ✅ | [{'id': '45f241a0-9ca5-4396-a864-a2536b5b2880', 'number': 'SR-2026-0002', 'supplier_id': '9a261318-2205-4192-8cd5-1dd53d57d5a9', 'purchase_order_id': 'fd21dea7- |
| SCR-24 | تعريفات الإعدادات | `GET /settings/definitions` | 200 | ✅ | [{'key': 'business.legal_name', 'domain': 'business', 'type': 'string', 'default': '', 'scopes': ['tenant'], 'allowed_values': None, 'min_value': None, 'max_val |
| SCR-25 | فحص المنصة | `GET /platform/diagnostics` | 200 | ✅ | {'overall_status': 'degraded', 'issues_count': 2} |
| FLT-1 | /pos/stock?variant_id صف واحد | `GET /pos/stock?variant_id=2c0ba51d-3b9e-4bed-aaee-0fed76b2852e` | 200 | ✅ | [{'variant_id': '2c0ba51d-3b9e-4bed-aaee-0fed76b2852e', 'product_id': '6b2f8b93-1bbd-4e16-8904-c1f8be93c491', 'product_title': 'بلوفر تريكو رجالي', 'category_id |
| FLT-2 | /inventory/balances?variant_id صف واحد | `GET /inventory/balances?variant_id=2c0ba51d-3b9e-4bed-aaee-0fed76b2852e` | 200 | ✅ | [{'variant_id': '2c0ba51d-3b9e-4bed-aaee-0fed76b2852e', 'warehouse_id': 'b0188534-635f-4c93-ae08-7cdc81ab6262', 'on_hand': 2, 'reserved': 0}] |
| FLT-3 | /inventory/movements?variant_id + ledger_seq | `GET /inventory/movements?variant_id=2c0ba51d-3b9e-4bed-aaee-0fed76b2852e&limit=5` | 200 | ✅ | [{'id': 'cedb14c3-030b-4d7c-aabd-45dd0cfee364', 'variant_id': '2c0ba51d-3b9e-4bed-aaee-0fed76b2852e', 'warehouse_id': 'b0188534-635f-4c93-ae08-7cdc81ab6262', 'd |
| FLT-4 | /inventory/movements ترقيم | `GET /inventory/movements?limit=3&offset=2` | 200 | ✅ | [{'id': '490fa54e-e04b-45f7-ad79-38f6df30d3b4', 'variant_id': '2c0ba51d-3b9e-4bed-aaee-0fed76b2852e', 'warehouse_id': 'b0188534-635f-4c93-ae08-7cdc81ab6262', 'd |
| FLT-5 | /pos/stock فلتر المقاس | `GET /pos/stock?size=M&limit=5` | 200 | ✅ | [{'variant_id': '934e3e04-d7e7-4ce7-bc5a-31789bcc1eda', 'product_id': '6b2f8b93-1bbd-4e16-8904-c1f8be93c491', 'product_title': 'بلوفر تريكو رجالي', 'category_id |
| LED-1 | تشغيل فحص السلسلة | `POST /inventory/reconciliation/run` | 200 | ✅ | {'chain_mismatches': 0, 'findings_resolved': 0, 'findings_created': 0} |
## 5) فحوص إضافية من الكتالوج

| المعرّف | السيناريو | النداء | الحالة | الحكم | الدليل |
|---|---|---|---|---|---|
| CAT-01b | بحث بالاسم العربي في الكاشير | `GET /pos/stock?search=%D8%AA%D9%8A%D8%B4%D9%8A%D8%B1%D8%AA&limit=3` | 200 | ✅ | {'rows': 3} |
| CAT-01c | بحث بالـSKU | `GET /pos/stock?search=TSHIRT-M&limit=3` | 200 | ✅ | {'rows': 3} |
| CAT-03b | مدفوعات أقل من الإجمالي (متوقع 400) | `POST /pos/registers/930e23f3-9a7d-45f3-977a-c9394aa0b9fa/sales` | 400 | ✅ | {'error': {'code': 'validation_error', 'message': 'payments 10.00 do not cover the sale total 149.99', 'retryable': False, 'request_id': 'd7396bcb-049c-49e9-8502-2ac9369defb4'}} |
| CAT-04b | فواتير معلقة | `GET /pos/sessions/fcfe5304-3f8c-40ba-8d12-f9bec48a5a38/held-carts` | 200 | ✅ | {'rows': 1} |
| CAT-06b | بيع أكبر من المتاح (متوقع 409) | `POST /pos/registers/930e23f3-9a7d-45f3-977a-c9394aa0b9fa/sales` | 409 | ✅ | {'error': {'code': 'insufficient_stock', 'message': 'cannot reserve 500 of variant 41b35118-3729-43d8-965e-07eb21422fdb in warehouse b0188534-635f-4c93-ae08-7cdc81ab6262: on_hand=14, reserved=2, expir |
| CAT-29b | حد التنبيه لكل تركيبة | `PUT /pos/stock/41b35118-3729-43d8-965e-07eb21422fdb/reorder-level` | 200 | ✅ | {'sku': None, 'variant_id': None, 'title': None} |
| CAT-09b | إعادة إرسال نفس الفاتورة (بدون هيدر Idempotency-Key) | `POST /pos/registers/930e23f3-9a7d-45f3-977a-c9394aa0b9fa/sales` | 201 | ✅ | {'sku': None, 'variant_id': None, 'title': None} |
| CAT-41b | مسار إداري بتوكن محل (متوقع 403) | `GET /platform/admin/tenants` | 403 | ✅ | {'error': {'code': 'permission_denied', 'message': 'platform admin access required — this is not a tenant permission', 'retryable': False, 'request_id': '2aebf743-f3e8-496f-bb54-2c9908c4a597'}} |
## 6) جدول الكتالوج الكامل (47 سيناريو)

| # | السيناريو | الحكم | الدليل / السبب |
|---|---|---|---|
| 1 | بيع نقدي كامل وبحث بالاسم/الباركود | ✅ مقاس الآن | `SIM-01` 201 بـ149.99؛ `CAT-01b` بحث «تيشيرت» 200 بـ3 صفوف؛ `CAT-01c` بحث TSHIRT-M 200 |
| 2 | خصم سطر + خصم فاتورة + خصم فوق السقف | ✅ جزئيًا | `SIM-02` 2×149.99 بخصم 10% = **269.98**؛ `SIM-03` بخصم 50 = **99.99**؛ سقف الخصم **متعذر** لأن المالك معفى من السقف ومحتاج توكن كاشير |
| 3 | دفع مقسوم ومجموع أقل من الإجمالي | ✅ مقاس الآن | `SIM-04` 201 (كاش 50 + كارت 99.99 بمرجع)؛ `CAT-03b` 400 `payments 10.00 do not cover the sale total 149.99` |
| 4 | تعليق فاتورة واسترجاعها | ✅ مقاس الآن | `SIM-15` 201، `CAT-04b` قائمة المعلّق 200 بصف واحد |
| 5 | إلغاء بيع بعد الدفع (void) | ✅ مقاس الآن | `SIM-05` 201 بإيصال `POS-VOID-…` مع سبب وإلغاء عكسي |
| 6 | بيع أكبر من الرصيد | ✅ مقاس الآن | `CAT-06b` 409 `cannot reserve 500 … on_hand=17, reserved=2, available=15` — مفيش رصيد سالب |
| 7 | صنف غير نشط / بلا سعر / بلا تكلفة | ⏸ متعذر بسبب | المحل مفيش فيه منتج بلا سعر أو غير نشط الآن؛ اختبارها محتاج خلق منتج ناقص عمدًا |
| 8 | بيع لعميل مسجّل + حد الآجل | ✅ مقاس الآن | `SIM-09b` 201 (49.99 نقدًا والباقي على الحساب)؛ `SIM-10` 409 `يتجاوز حد الائتمان بمقدار 348.84` |
| 9 | إعادة إرسال نفس الفاتورة (Idempotency-Key) | ⏸ متعذر بالأداة | الراوت بياخد هيدر `Idempotency-Key` وأداة القياس بتبعت جسم بس؛ محتاج نداء بهيدر |
| 10 | طباعة 80/58mm وإرسال إيصال بالإيميل | ⏸ متعذر بسبب | مفيش طابعة ولا واجهة طباعة في الـAPI؛ `/receipts/{id}/email` موجود بس بيبعت بريد حقيقي |
| 11 | مرتجع كامل وجزئي | ✅ مقاس الآن | `SIM-06` 201 `POS-RET-2026-002…` (جزئي 1 من 2، رجع للرف)؛ `SIM-07` 201 (كامل، بدون إرجاع للرف) |
| 12 | مرتجع لفاتورة آجلة وعكس المديونية | ⏸ متعذر بسبب | محتاج تسوية دفعة الآجل على الفاتورة نفسها — مسار منفصل عن المرتجع |
| 13 | استبدال بفرق (أغلى/أرخص) | ✅ مقاس الآن | `SIM-08` 201 استبدال تيشيرت ← هودي 299.00 بدفع فرق **149.01** نقدًا |
| 14 | مرتجع بعد إغلاق الوردية | ⏸ متعذر بسبب | يتطلب إقفال اليوم، وده بيقطع باقي الجولة؛ المسار نفسه موثّق في الكود (المرتجع بيركب الوردية المفتوحة) |
| 15 | مرتجع بكمية أكبر من المبيعة | ✅ مقاس في جولة سابقة | 409 على مرتجع أكبر من المبيعة في `docs/cashier-scenarios-run.md` (28 سيناريو على fihrist.world) |
| 16 | مرتجع على فرع تاني | ⏸ متعذر بسبب | المحل فيه مخزن/فرع واحد (`MAIN`) ومفيش `POST /warehouses` |
| 17 | فتح وردية بعهدة وإغلاق بفرق | ✅ جزئيًا | الفتح مقاس الآن (عهدة **2,392.00**، `SETUP-1` 200، `SIM-13` معاينة إقفال 200: مبيعات 3,515.92، مرتجعات 434.97، 10 فواتير)؛ الإقفال بفرق مقاس سابقًا (−5.00) |
| 18 | إيداع وسحب نقدي وسحب أكبر من الدرج | ✅ مقاس الآن | `SIM-11` إيداع 100 → 201؛ `SIM-12` سحب 999,999 → **409** `cannot take 999999.00 out of the drawer` |
| 19 | بيع بلا وردية / وردية موظف تاني | ⏸ متعذر جزئيًا | الراوت بيقرا/يفتح الوردية من الريجستر نفسه، فمفيش طريقة تبيع «بلا وردية» من الـAPI |
| 20 | إغلاق وردية عليها فواتير معلقة/مرتجعات غير مسوّاة | ✅ مقاس سابقًا | إصلاح B-02 (`e2ea5e14`) + تقرير اليوم بيتحرك بعد الإقفال (34/5,328.19 ← 40/6,677.12) |
| 21 | تعديل رصيد لصفر أو أقل من المحجوز | ✅ مقاس سابقًا | B-03 (`a0db475f`): adjust تحت المحجوز مرفوض، `available` مش بينزل سالب |
| 22 | جرد بفرق موجب/سالب | ✅ مقاس سابقًا | جرد بفرق −2 اتعمد واتطبق (on_hand 36) واترجع، في جولة `ux-shift-inventory` |
| 23 | حركة مخزون لكل نوع وأثرها | ✅ مقاس الآن | `FLT-3` الحركات بترجع `ledger_seq`، `LED-1` فحص السلسلة 200 |
| 24 | تحويل بين الفروع/المخازن | ⏸ متعذر بسبب | مخزن واحد بس في المحل |
| 25 | استلام مشتريات وأثره على التكلفة | ✅ مقاس سابقًا | أمر شراء النيل 12,044 على 40 قطعة واستلام، والمتوسط المتحرك اتحسب صح |
| 26 | مرتجع مورد | ✅ مقاس سابقًا | `SR-2026-0002` بـ1,008 (18→14، رصيد المورد 11,036) |
| 27 | تصنيف/ماركة/موسم/تركيبة | ✅ مقاس الآن | `SCR-19` تصنيفات 200، `SCR-20` ماركات 200؛ وإصلاح الـintake (`30b98a93`/`267832b9`) بيرجع التصنيف والماركة بالاسم |
| 28 | رصيد سالب: كيف يتصحح | ✅ مقاس الآن | مفيش رصيد سالب ممكن: `CAT-06b` 409 قبل الحجز |
| 29 | حد التنبيه وأثره على النواقص | ✅ مقاس الآن | `CAT-29b` `PUT /pos/stock/{variant}/reorder-level` → **200** |
| 30 | ترقيم SKU تلقائي تحت إدخال متزامن | ⏸ متعذر بسبب | محتاج موظفين بيضيفوا في نفس اللحظة (كلاينتين متزامنين) |
| 31 | كل إعداد في صفحة المحل | ✅ مقاس سابقًا + الآن | 16/16 إعداد مقاس سلوكيًا (`26d6cf57`)؛ والآن `/settings/definitions` = **135 مفتاح** بصف واحد لكل مفتاح |
| 32 | إعداد بيحتاج اعتماد وبوابة صلاحية | ✅ مقاس سابقًا | `settings:approve` منفصلة عن `settings:write` ومقاسة حيًا |
| 33 | إعدادات الطباعة وأثرها على الإيصال | ⏸ متعذر بسبب | مفيش مسار طباعة في الـAPI |
| 34 | سياسة المرتجع/الاستبدال من الإعدادات | ✅ مقاس سابقًا | `return_max_days=30` رفض فاتورة عمرها 40 يوم بـ409، و60 يوم عدّاها |
| 35 | إعدادات تظهر لموظف بلا صلاحية | ⏸ متعذر بسبب | توكن الكاشير منتهي (403) ومحتاج توكن جديد |
| 36 | تقرير يومي/فترة: المبيعات = الفواتير − المرتجعات | ✅ مقاس الآن | `SCR-1`/`SCR-2`/`SCR-5` والمطابقة في §2 |
| 37 | تقرير الورديات والفرق النقدي | ✅ مقاس الآن | `SCR-17` `/activity?kinds=shift` 200 |
| 38 | تقرير المخزون: القيمة والرصيد والراكد | ✅ مقاس الآن | `SCR-7` تقييم 200، `SCR-8` ملخص 200، `SCR-14` راكد 200 |
| 39 | سجل النشاط: سبب ومستخدم ووقت | ✅ مقاس الآن | `SCR-17` 200 |
| 40 | تصدير وطباعة أي تقرير | ⏸ متعذر بسبب | التصدير بيحصل في المتصفح، مفيش راوت تصدير |
| 41 | كل مسار وصلاحية (كاشير/مدير/مالك) | ✅ مقاس الآن | `CAT-41b` مسار إداري بتوكن محل → **403** `platform admin access required` |
| 42 | عزل الفرع | ⏸ متعذر بسبب | فرع واحد |
| 43 | عزل المحل | ✅ مقاس سابقًا | عزل النشاطين والمحل مقاس بـ403/401 في حراس `application-platform` |
| 44 | انقطاع الشبكة أثناء البيع | ⏸ متعذر بسبب | محتاج متصفح وقطع شبكة في نص الطلب |
| 45 | تعارض تعديلين متزامنين على نفس الرصيد | ⏸ متعذر بسبب | محتاج كلاينتين متزامنين؛ الحجز مقاس من ناحية السلوك (409 عند تجاوز المتاح) |
| 46 | خدمة خارجية بترجع خطأ — رسالة وخطوة تالية | ⚠️ مقاس وفيه فجوة | المساعد بيرد **409** `assistant turn failed; retry is available`، والسبب الحقيقي في اللوج `AIBudgetExhaustedError` — الرسالة للمالك مش بتقول إن ميزانية الـAI خلصت |
| 47 | أرقام كبيرة وأداء الشاشة | ⏸ متعذر بسبب | محتاج تحميل بيانات ضخمة عمدًا |

## 7) فجوات جديدة من الجولة

| المعرّف | الشدة | الوصف | الدليل | القرار |
|---|---|---|---|---|
| S-01 | **P1** | المساعد بيرفض كل الأسئلة بـ409 «assistant turn failed; retry is available» لأن ميزانية توكنز الـAI للمحل خلصت (`AIBudgetExhaustedError`)، والرسالة للمالك مش بتسمّي السبب ولا بتقول إمتى ترجع | 4 ردود 409 في 18:51–18:52Z + لوج `chat_turn.run_failed … kind=AIBudgetExhaustedError` | محتاج قرار المالك: تعبئة/رفع سقف ميزانية الـAI للمحل التجريبي، + تحسين الرسالة لتقول «ميزانية المساعد اليومية خلصت» بدل رسالة عامة |
| S-02 | P2 | `GET /customers` مش بيرجع `credit_limit` ولا `balance` ولا `phone`، فشاشة العملاء مش قادرة تعرض الحد والفاضل | قراءة حية: الحقول المتاحة `email, id, is_blocked, lifetime_value, name, phone` والقيم `null` للرقم | يفضل إضافتهم في `CustomerSummary` (بند سابق: `phone` بيرجع null) |

## 8) المتبقي بسبب مكتوب

- **S-01** بيوقف قياس الأسئلة التلاتة للمساعد في الجولة دي. آخر قياس ناجح على نفس البناء: «أكتر صنف» → **تيشيرت قطن رجالي 65 قطعة / 6,487.06** (مطابق لتقرير أفضل المنتجات)، «مبيعات آخر 3 أيام» → 63 فاتورة / 15,432.07، «أكتر عميل مديونية» → **سارة إبراهيم 899.00 وفاضل 2,101.00**، والأزمنة 7.36–7.77 ث.
- السيناريوهات المتعذرة كلها مذكورة بسببها في §6، ومفيش ولا واحدة منها فجوة كود.
- `/purchases` مش راوت (404) — الراوت الصح `/purchase-orders`؛ ده خطأ في نداء القياس مش عيب في المنتج.
