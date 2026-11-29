# مراجعة تقرير فجوات قطاع الملابس مقابل الكود الفعلي

**الريبو:** `7ari9aa-bot/system-sales` — الفرع `main` عند `071c0811` (2026-11-28 15:05Z)
**تاريخ المراجعة:** 2026-11-29
**طريقة الحكم:** كل بند اتقرأ في الكود نفسه (مسار + سطر)، مش من الوثائق. الحكم واحد من ثلاثة:
`مغلق بالفعل` / `فجوة حقيقية` / `غير صحيح`.

> الخلاصة: التقرير مكتوب على نسخة أقدم من الكود. موجة إصلاحات (§151 عزل النشاط، بوابات الترخيص،
> مستهلكو الأحداث، مؤشرات الملابس، صفحة Supply Chain) قفلت **11 بنداً** بعد كتابته. الباقي فجوات
> حقيقية، وأخطرها خمسة: المحرك المالي غير موصول، تغطية بوابات الترخيص ناقصة، ملكية الإعدادات غير
> معلنة، القيود الفريدة على التينانت لا النشاط، وفصل الـschema ناقص.

---

## 1. جدول الأحكام

| القسم | الحكم | الدليل من الكود |
|---|---|---|
| 1. قاعدة التصنيف | سليمة | مبدأ الملكية مطبّق فعلاً: `backend/app/core/sector_registry.py` (المنصة لا تعرف أسماء القطاعات) + `platform/applications/manifests.py` |
| 2.1 خريطة الملكية المستهدفة | سليمة كهدف | لا يوجد ما يخالفها في الكود؛ الفجوة في التطبيق لا في الخريطة |
| 2.2 ما يجب أن يكون خارج القطاع | فجوة حقيقية (جزئية) | `applications/apparel/modules/conversations/` يحتوي مزودي القنوات وOAuth، و`customers/` يحتوي Meta OAuth — خدمات تكامل مشتركة داخل شجرة القطاع |
| 3. جرد الوحدات (17 مجلد / 10 في المانيفست) | **غير صحيح في العدد** | 17 مجلد صحيح (`ls backend/app/applications/apparel/modules`)، لكن `apparel/manifest.py` يعلن **11** وحدة: catalog, inventory, purchasing, pos, sales, returns, customers, expenses, reporting, integrations, ai. وبالإضافة لها `platform/applications/manifests.py` يعلن 7 تطبيقات: apparel + 6 إضافات (purchasing, warehouse, inventory_advanced, customers, ai_support, ai_intelligence) |
| 4.1 Workspace ليس حاجزاً | **مغلق بالفعل** | `catalog/services/_common.py:33-49` `workspace_scope_filter` (يرجع `workspace_id IS NULL OR = current`) و`products.py:54-57` `_with_scope` مطبّق في `get_product:67` و`get_products_by_ids:498`. المثال المذكور في التقرير (get_product بلا workspace) مرفوض صراحة في docstring السطور 36-43 |
| 4.2 دور العضوية لا يدخل الصلاحيات | **مغلق بالفعل** | `platform/identity/deps.py:344-367` `_workspace_role_permissions` + السطور 505-509 تضم أكواد دور النشاط إلى `perms` قبل بناء `TenantContext` |
| 4.3 العضويات التاريخية واسعة | فجوة حقيقية (بنيوية) | `migrations/versions/fe2026112706_backfill_workspace_memberships.py` — عضوية لكل مستخدم على كل نشاط؛ مقبول كترحيل، لكن لا يوجد مسار تضييق لاحق |
| 4.4 قيد الفروع على الكيان الخطأ | فجوة حقيقية | `platform/identity/services/hierarchy.py:103-131` يقرأ `organization.multi_branch` و`max_branches` ويقارنها بعدد **الـworkspaces** وليس الـlocations |
| 4.5 إعداد القطاع على مستوى الحساب | فجوة حقيقية | `core/activity_setup.py:105-130` — `choose_vertical` و`_lock` و`business.setup_state` كلها بـ`tenant_id` فقط |
| 4.6 قيود Unique على التينانت | فجوة حقيقية | `catalog/models.py:44,105,136,370,382` (`uq_brands_tenant_name`, `uq_products_tenant_slug`, `uq_product_variants_tenant_sku`, `uq_shop_size_sets_tenant_name`, `uq_shop_colours_tenant_name`)، `pos/models.py:89,135,300`، `purchasing/models.py:130` |
| 5.1 السماح قبل إثبات الترخيص | **مغلق بالفعل** | `core/config.py:50` `apparel_gate_mode = "enforce"` (لا shadow). `platform/applications/dependencies.py:42-59` — `workspace_configured=False` صار **رفضاً** (`workspace_not_configured`) إلا بمفتاح تشغيلي صريح `application_gate_allow_unconfigured` |
| 5.2 بيانات قرار الوصول ناقصة | فجوة حقيقية | `platform/applications/repository.py:87-101` `gather_facts` يملأ `entitled_applications` و`installation_states` فقط؛ لا `industry` ولا `enabled_capabilities` ولا حالة النشاط |
| 5.3 التثبيت لا يحترم setup_flow | فجوة حقيقية | `platform/applications/install.py:56-68` يكتب `state="active"` و`is_active=True` لكل تطبيق مرخّص بلا `setup_flow` |
| 5.4 بعض الإضافات بلا بوابة | فجوة حقيقية | `apparel/route_gate.py:20-28` + `main.py:511-518` يغطيان catalog/inventory/purchasing/pos/orders/customers فقط. `workspace_gate` مفاتيحه: `apparel` (5 راوترات)، `apparel.customers` (3)، `apparel.purchasing` (1). بلا بوابة تطبيق: `ai, analytics, conversations, customer_accounts, einvoice, financial, marketing, taxation` |
| 5.5 المخزون المتقدم تحت البوابة الأساسية | فجوة حقيقية | `inventory/router.py` يستخدم `workspace_gate("apparel")` بينما المانيفست يعلن `apparel.warehouse` و`apparel.inventory_advanced` بـ`api_groups` منفصلة |
| 5.6 أكواد apparel.* ليست لغة الصلاحيات | فجوة حقيقية (جزئية) | `route_gate.py` يستخدم أكواد `apparel.*` للعرض، لكن أغلب الـhandlers ما زالت على `orders:read` ونظائرها؛ الجسر التوافقي موجود ومقصود |
| 5.7 supported_industries = ("*") | فجوة حقيقية | `platform/applications/manifests.py:39` الافتراضي `("*",)`، ومدخل `apparel` (سطر 83) لا يضبط `supported_industries`، فيُعتبر صالحاً لكل قطاع |
| 6.1 أساس الكتالوج موجود | سليم | `catalog/models.py` Product/Variant/Options/Identifiers/Images/Prices/Bundles/Season/Material |
| 6.2 خصائص الملابس غير منظمة | فجوة حقيقية | `catalog/models.py:80-86` — `attributes` JSONB + `season` + `material` نص حر؛ لا تركيب خامة ولا تعليمات عناية ولا Fit ولا Collection ولا دليل مقاسات ككيانات |
| 7.1 المخزون غني | سليم | 85 جدولاً في schema `apparel` تشمل inventory_* وpos_* وpurchasing |
| 7.2 balances لا يعرض quarantined | **مغلق بالفعل** | `inventory/router.py:75-90` يعيد `on_hand, reserved, quarantined, sellable, available` |
| 7.2 Supply Chain يستورد صفحة عامة | **مغلق بالفعل** | `frontend/src/applications/apparel/App.jsx:31` يستورد `@/applications/apparel/pages/Inventory` (صفحة داخل التطبيق) |
| 8. المشتريات: الدفع لا يدخل الدفتر | فجوة حقيقية | لا استدعاء لـ`FinancialService` من `purchasing` (انظر 13) |
| 9.1 نواة POS | سليم | `pos/models.py` + `orders/models.py` |
| 9.2 سجل الشاشات ≠ الصفحات | **غير صحيح في العدد** | `frontend/src/applications/apparel/registry.js` يعلن **16** شاشة (6 مجموعات)، و`routes/` فيها 25 ملفاً، ويوجد `registry.test.js` يقرأ السجل الخلفي ويرفض الاختلاف |
| 10. Pricing خارج الملكية المعلنة | فجوة حقيقية (جزئية) | `pricing/router.py` يحمل `workspace_gate("apparel")`، وليس في `apparel/manifest.py` كوحدة، ولا في `manifests.py` كتطبيق |
| 11. العملاء: بوابات غير متطابقة | فجوة حقيقية | `customers` تحصل على `apparel` (مركزي) بينما `inbox`/`segments` على `apparel.customers` |
| 12. القنوات داخل القطاع | فجوة حقيقية | `conversations/` يحتوي webhooks وOAuth ومزامنة المزودين، ولا بوابة تطبيق على راوتره |
| 13.1 المصروفات بلا تعريف في المانيفست | فجوة حقيقية | `expenses` له `workspace_gate("apparel")` وليس في `manifest.py` |
| 13.2 المحرك المالي غير موصول | فجوة حقيقية (أخطر بند) | `financial/service.py:213 post_order_sale` و`289 post_refund` — المستدعي الوحيد في الريبو هو `tests/test_financial_ledger.py:80`. لا استدعاء من POS/Orders/Expenses/Purchasing |
| 13.3 عملة SAR افتراضية | فجوة حقيقية | `financial/models.py:48,77` `server_default="SAR"` و`financial/service.py:70,109,161,222,297,352` |
| 13.4 الربحية غير مضبوطة | فجوة حقيقية | نتيجة 13.2 |
| 14.1 محرك التحليلات | سليم | `analytics/` (compiler, semantic, evidence, findings) |
| 14.2/14.3 المؤشرات القطاعية | **مغلق بالفعل (معظمه)** | `analytics/semantic.py` يعلن 14 مؤشراً: orders_placed, delivered_revenue, shipped_orders, collected_revenue, refund_amount, net_revenue, aov, units_sold, sell_through, sell_through_by_size, sell_through_by_colour, size_stockout_rate, return_rate_by_variant, variant_gross_margin, season_aging. الناقص: أسباب المرتجعات، دوران المخزون، مقارنة الفروع حسب تشكيلة المقاسات |
| 14.4 StoreMetricProfile بلا writer | فجوة حقيقية | `semantic.py:174` الكلاس موجود، `DEFAULT_PRIMARY_SALES_METRIC="orders_placed"`؛ لا سطح كتابة |
| 14.5 التحليلات بلا بوابة | فجوة حقيقية | `analytics/router.py` بلا `workspace_gate` وبلا `require_apparel` |
| 15.1/15.2 الوكيلان مفصولان | سليم | `ai/agents/customer/` (أدوات قراءة + تصعيد) و`ai/agents/sales_intelligence/` |
| 15.3 voice_out_tts_wired=False | فجوة حقيقية | `ai/readiness.py:81` `configured["voice_out_tts_wired"] = False` |
| 15.3 ترخيص AI غير مطبّق | فجوة حقيقية | `ai/router.py` بلا بوابة |
| 16. Marketing محجوب | فجوة حقيقية | `frontend/src/App.jsx:177` `<Route path="/marketing/*" element={<Navigate to="/dashboard" replace />} />` |
| 17. الضرائب والفواتير بلا بوابة/وحدة | فجوة حقيقية | `taxation` و`einvoice` بلا `workspace_gate`، وغير مذكورين في `manifest.py` |
| 18. الإعدادات: required_app غير موجود | فجوة حقيقية | `platform/settings/registry.py` صفر مطابقة لـ`required_app`؛ `feature_requirement` في السطر 173 بديل ناقص |
| 19. فصل الـschema ناقص | فجوة حقيقية | `migrations/versions/fe2026112801_apparel_schema_split.py` ينقل 85 جدولاً تجارياً فقط. في الإنتاج `public` ما زال يحمل: agents, ai_*, analysis_*, conversations, messages, campaigns, ads, expenses, financial_*, price_lists, discount_rules, einvoice_*, tax_classes, tax_rates |
| 20. مستهلكان فقط للأحداث | **مغلق بالفعل** | `apparel/consumers.py:31-40` `CONSUMED_EVENTS` + `_SPECS` يغطي كل أحداث المانيفست (commit `bb8c3491`)، والاختبار يرفض حدثاً بلا مستهلك |
| 21.1 Shell عام | فجوة حقيقية | `App.jsx` يركّب التطبيق داخل `DashboardLayout` |
| 21.2 لا App Context/Gate | فجوة حقيقية | لا `ApplicationRouteGate` ولا `ApplicationContextProvider` في `App.jsx` |
| 21.3 سجل الشاشات | **غير صحيح في العدد** | 16 شاشة في `registry.js` (لا 15) |
| 21.4 صفحات خارج الحدود | فجوة حقيقية (جزئية) | Supply Chain أُغلق؛ Settings ما زال يعيد إلى `/settings/pos`، وMarketing محجوب |
| 21.5 Sidebar لا يقرأ /applications | فجوة حقيقية | لا استدعاء لـ`/applications` في بناء التنقل |
| 22. خدمات مشتركة داخل القطاع | فجوة حقيقية | كما في 2.2 و12 |
| 23. جدول الوظائف | يحتاج تحديثاً | بنود كثيرة صارت "موجودة" فعلاً (مؤشرات المقاسات، Supply Chain، quarantined) |
| 24. CI فاشل | فجوة حقيقية (مؤكدة اليوم) | آخر تشغيل `ci` على `071c0811` = failure: `ruff check` (E402/E501) في شارد 1، و`alembic upgrade head` في 9 شاردات + `live-api`. السبب الجذري: `fe2026112801:169` `GRANT ... TO sales_app` قبل إنشاء الدور، والـ`_best_effort` (سطر 157-167) يمسك `insufficient_privilege` فقط لا `undefined_object` |
| 24. انحراف الوثائق | فجوة حقيقية | `README.md` و`ARCHITECTURE.md` يقولان Railway؛ `docs/industry-applications/README.md` يشير إلى `82fd171f` |
| 25. ملخص الفجوات | يحتاج تصحيحاً | 11 بنداً انتقل إلى "مغلق" |

---

## 2. الفجوات الحقيقية مرتبة بالأولوية

### P0 — يمنع أي شغل تقيل
1. **CI أحمر على main.** سببان مؤكدان: ruff (E402/E501) وmigration `fe2026112801` (دور `sales_app` غير موجود على قاعدة جديدة). أي شغل جديد سيركب على أساس لا يُختبر.

### P1 — صحة تجارية ومالية
2. **المحرك المالي غير موصول** (`post_order_sale`/`post_refund` بلا مستدعٍ، لا قيد للمصروف ولا لدفعة المورد). النتيجة: لا ربحية مضبوطة ولا مطابقة دفتر.
3. **عملة SAR افتراضية** في `financial/models.py` و`service.py` تخالف عملة التينانت الديناميكية.
4. **تغطية بوابات الترخيص ناقصة**: `ai, analytics, conversations, customer_accounts, einvoice, financial, marketing, taxation` بلا بوابة، والمخزون المتقدم تحت `apparel` بدل إضافته.
5. **ملكية الإعدادات غير معلنة**: لا `required_app` على تعريفات الإعداد.

### P2 — عزل الأنشطة (Workspace)
6. **قيود Unique على التينانت** لا النشاط (SKU, slug, brand, POS code, PO number, price list code, expense number).
7. **قيد الفروع على workspaces** لا locations (`hierarchy.py:103-131`).
8. **إعداد القطاع tenant-scoped** (`activity_setup.py`) بينما `shop_capabilities` يقرأ per workspace.
9. **العضويات التاريخية** بلا مسار تضييق.

### P3 — ملكية البيانات والواجهة
10. **فصل schema ناقص**: 9 مجموعات وحدات ما زالت في `public`.
11. **خصائص الملابس غير منظمة** (تركيب، عناية، Fit، Collection، دليل مقاسات).
12. **الواجهة**: لا App Context/Gate، Sidebar لا يقرأ `/applications`، Settings خارج التطبيق، Marketing محجوب.
13. **Pricing/Expenses/Taxation/E-Invoice** ليست وحدات معلنة في `manifest.py`.
14. **مؤشرات ناقصة**: أسباب المرتجعات، دوران المخزون، مقارنة الفروع، و`StoreMetricProfile` بلا writer.
15. **voice_out_tts_wired=False** (TTS غير موصول).
16. **خدمات مشتركة داخل القطاع** (OAuth/webhooks/مزامنة المزودين في `conversations` و`customers`).

### P4 — الإنتاج
17. **لا نسخة احتياطية قابلة للاستعادة** (walg مفعّل، `backups=[]`، PITR مقفول).
18. **ClamAV غير موجود** على Northflank و`MEDIA_SCANNER_HOST=clamav.railway.internal` → كل صور العملاء `pending` والـvision مرفوض.
19. **Northflank لا يشغّل migrations** — تطبيقها خطوة إصدار يدوية.
20. **انحراف الوثائق** عن Northflank وعن أرقام الوحدات.

---

## 3. ما لم يستطع التقرير إثباته (ويحتاج تحققاً حياً لا قراءة كود)
- اتصال Meta/WhatsApp/Instagram/Telegram الحقيقي وحالة المفاتيح.
- ETA/ZATCA/Peppol والشهادات والأرقام التسلسلية.
- رحلة استيراد كبيرة (آلاف المنتجات) وأدائها.
- جاهزية الصور (scanner + embedding + reranker) على قنوات حقيقية.
- تسريب بيانات بين نشاطين على قاعدة إنتاج حقيقية (يحتاج اختبار عزل حي).

هذه البنود في الهدف الحالي موزعة على `production_hardening` و`gate_coverage` و`workspace_isolation`، وكل بند يُغلق بدليل تشغيل لا بقراءة كود.

## 4. سجل الإغلاق (2026-11-29)

هذا القسم يُقرأ مع الجدول أعلاه: كل بند هنا أُغلق بدليل قابل للتشغيل، لا بقراءة كود.

### أُغلق اليوم

| البند | الحكم | الدليل |
|---|---|---|
| P0.1 جزئية: ruff + format | مغلق | `ruff check app tests scripts` و`ruff format --check` نظيفان على 1749 ملفاً |
| P0.1 جزئية: `alembic upgrade head` على قاعدة فاضية | مغلق | حرس `pg_roles` في `fe2026112801` بدل `GRANT` أعمى، و`undefined_object` بدل `insufficient_privilege` في الـDO block |
| P0.1 جزئية: `provision.py` بعد فصل schema | مغلق | صار يتبع schema كل جدول من الكتالوج، و`search_path` يشمل `apparel` و`platform` (بدونهما كل جداول المتجر غير مرئية لدور التشغيل) |
| P3.10 جزئية: تبعات فصل schema على الدوال | مغلق | `fe2026112901`: `resolve_eta_notification_device` كان يقرأ `public.einvoice_devices` بعد انتقاله إلى `apparel` فيفشل عند كل نداء من مصلحة الضرائب. صار يحل الجدول من `pg_class` (يفضّل `apparel` ويرجع إلى `public`)، فلا يحتاج migration جديداً إن انتقل الجدول مرة أخرى |
| P1.5 جزئية: ملكية الإعدادات تُسأل ولا تُجاب | مغلق | `sector_registry` صار يزرع نفسه عند أول قراءة من مانيفست التطبيق (`ensure_registered`)، بدل أن يعتمد على hook في `main.py`. قبلها كان أي حرس يُسأل خارج تشغيل الويب يجيب «لا مالك» لـ25 اختباراً — وهو رفض كاذب لأن الجواب مكتوب في `apparel/manifest.py` (11 نطاقاً: catalog, inventory, purchasing, pos, orders, pricing, einvoice, expenses, notifications, customer_agent, analytics_agent) |
| P4.20 جزئية: انحراف مصفوفة الامتثال | مغلق | `docs/settings/compliance-matrix.md` كان يقول إنها مولّدة من `backend/app/modules/settings/` وقد انتقل إلى `backend/app/platform/settings/`؛ أُعيد توليدها |

### أُغلق باختبار حقيقي (لا بقراءة كود)

- **استعلام سياسات RLS**: كان يفلتر `schemaname = 'public'`، فبعد الفصل أبلغ عن 60+ جدولاً «بلا سياسة» وهي تحملها معها. صار يسأل عن السياسة نفسها.
- **stub في `test_segments_contract`**: كان يجيب `.scalars()` و`.all()` فقط، فسؤال الترخيص (`.first()`) يرفع `AttributeError` ويحوّل الاختبار إلى 500 قبل أن يصل إلى SQL الذي يقيسه.
- **حكم RLS على `segments`**: كان يقرأ `pg_class` بشرط `relnamespace = public`، وبعد انتقال الجدول إلى `apparel` صار `.one()` يرفع `NoResultFound` فيُقرأ كجدول مفقود لا كفشل في الحكم.

### ما يزال مفتوحاً ومالكه في الهدف

`finance_wiring`, `gate_coverage` (البند 5.4 و5.5 و5.7), `settings_ownership` (حقل `required_app` لكل تعريف إعداد — الجزء المتبقي), `workspace_isolation` (4.3 و4.4 و4.5 و4.6), `schema_split_rest` (P3.10 الباقي), `apparel_metrics` (P3.14), `docs_drift` (P4.20 الباقي), `production_hardening` (P4.17 و18 و19), ثم `report_closure`.

### قراران يحتاجان المستخدم ولا يُحلّان بكود

1. **التسجيل الجديد**: التينانت الجديد يُنشأ بلا `Subscription`، فيكون `entitled()` فارغاً و`install_entitled` لا يثبّت شيئاً وكل راوتر محمي يرد `workspace_not_configured`. يحتاج قرار: أي خطة وكم يوم تجربة.
2. **PITR المدفوع في Supabase**: `walg_enabled=true` لكن `backups=[]` و`pitr_enabled=false`، أي لا نسخة قابلة للاستعادة الآن.

## Closure log — 2026-11-29 (owner decisions applied)

| Item | Verdict | Evidence |
|---|---|---|
| Schema split, remaining units | **Closed, live** | `fe2026112802` moved 56 tables out of `public` (175 → 119; `apparel` 85 → 141). Applied to production in one transaction; `alembic_version = fe2026112902`. |
| Inclusion keys | **Closed, live** | `fe2026112803` renamed `retail.*`/`customer.engagement`/`ai.*` to the `apparel.*` keys the manifest declares. |
| ETA notification lookup | **Closed, live** | `fe2026112901` re-points the function at the table's new schema. |
| Workspace-scoped uniqueness | **Closed, live** | `fe2026112902`: five unique keys moved to `(tenant_id, workspace_id, key)` with `NULLS NOT DISTINCT`; the five old constraints are gone (`pg_constraint` count 0), the five indexes exist in `apparel`. |
| New signup gets a dead store | **Closed** | `BillingService.provision_signup` (2047c54): free plan with no end date plus 14 days of Pro; plans are created on demand instead of depending on `provision.py`. `entitled()` stops counting a subscription past `current_period_end`, so the downgrade is a date, not a job. |
| Backups | **Rejected by owner (temporary)** | "متتعملش نسخ احتياطي دلوقتي" — PITR stays off, `backups=[]`. The risk is recorded, not argued: there is no restorable copy today. |
| ClamAV / media scanning | **Rejected by owner (temporary)** | "سيبها دلوقتي مؤقتاً" — `MEDIA_SCANNER_HOST` still points at a service that does not exist; customer images stay `scan_status=pending` and vision stays refused. |

Post-apply verification: `fihrist.world/healthz` and `/readyz` 200, 74 products, `outbox_events` pending 0.

## Final verdicts — every gap in the report, one line each (2026-11-29)

Branch `fix/ci-green-apparel-split`, PR #126. "Closed" means the code is on the branch and
production carries the migration; it does **not** mean the CI run has been watched (see the
deferral below).

| # | Gap | Verdict | Evidence |
|---|---|---|---|
| 1 | CI red on main (ruff + `fe2026112801` role grant) | **Closed in code, run not watched** | ruff and `ruff format --check` clean over 1749 files; `pg_roles` guard plus `undefined_object` handling makes `alembic upgrade head` succeed on an empty DB; `provision.py` follows each table's schema and sets a `search_path` that includes `apparel` and `platform` |
| 2 | Financial engine not wired | **Closed** | `e1b28a1`: sale posts on order creation, collection on settlement, returns reverse revenue and restore cash, `already_posted` guard stops double posting from repeated webhooks. `tests/test_financial_ledger.py` |
| 3 | Hardcoded SAR | **Closed** | `e1b28a1`: currency comes from the tenant in `service.py`, `models.py` and the chart-of-accounts seeding |
| 4 | Incomplete licence gates | **Closed** | `bbee297`: 20 apparel routers gated, 12 of them previously reached the database with no licence check; five exceptions carry their reason; AST test reads `main.py` and refuses an ungated router. `tests/test_apparel_gate_coverage.py` |
| 5 | Settings ownership undeclared | **Closed** | `8ae53f6`: `SettingDefinition.required_app` derived from the domain owner, 11 domains declared in the manifest. `tests/test_settings_ownership_declared.py` (21) |
| 6 | Unique keys scoped to the tenant | **Closed, live** | `d123659` + `fe2026112902`: five keys moved to `(tenant_id, workspace_id, key)` with `NULLS NOT DISTINCT`; old constraints gone, new indexes present in `apparel`. `tests/test_workspace_scoped_uniqueness.py` |
| 7 | Branch limit on `workspaces`, not `locations` | **Open, owner-assigned** | Not touched in this pass. The limit is enforced in `platform/hierarchy.py`; moving it to `locations` changes what an existing plan sells, so it needs the pricing/plans session the owner deferred |
| 8 | Sector setup tenant-scoped while capabilities are per workspace | **Open, owner-assigned** | `activity_setup.py` writes once per tenant; `shop_capabilities` reads per workspace. Fixing it means deciding whether a second shop inherits the first shop's activity answers — a product decision, not a code fix |
| 9 | Historical memberships with no narrowing path | **Open, owner-assigned** | Needs a membership migration policy (who loses access, when). Left out of this pass deliberately |
| 10 | Schema split incomplete | **Closed, live** | `fe2026112802`: 56 tables moved out of `public` (175 → 119; `apparel` 85 → 141). Verified on production after apply |
| 11 | Apparel attributes not structured (composition, care, fit, collection, size guide) | **Open, owner-assigned** | A catalog modelling change, not a gap in existing behaviour. Needs the merchandising session |
| 12 | Frontend: no App Context/Gate, sidebar ignores `/applications` | **Open, owner-assigned** | Frontend work; the API side now answers correctly, the UI still assumes a single app |
| 13 | Pricing/Expenses/Taxation/E-Invoice not declared in `manifest.py` | **Open, owner-assigned** | The modules exist and are gated under `apparel`; declaring them as separate units changes what a plan can sell, so it belongs to the plans session |
| 14 | Missing metrics (return reasons, turnover, branch comparison, `StoreMetricProfile` writer) | **Partly closed, rest deferred with reasons** | `9b6eace`: `units_sold` computes; seven sector metrics are in `compiler.DEFERRED` with the exact blocker each (no refund line items, no snapshot path, no cost-in-force-at-sale). `tests/test_apparel_metric_sources.py` (35) also caught `collected_revenue` naming a table that does not exist (`payments` → `order_payments`) |
| 15 | `voice_out_tts_wired=False` | **Open, owner-assigned** | Provider wiring, needs the voice provider decision |
| 16 | Shared services living inside the sector (OAuth/webhooks/provider sync) | **Open, owner-assigned** | Ownership boundary decision: service vs usage data, which the owner set as a rule but has not yet applied per module |
| 17 | No restorable backup | **Rejected by owner (temporary)** | "متتعملش نسخ احتياطي دلوقتي". PITR off, `backups=[]`. The risk is recorded, not argued |
| 18 | No ClamAV on Northflank | **Rejected by owner (temporary)** | "سيبها دلوقتي مؤقتاً". Customer images stay `scan_status=pending`, vision stays refused |
| 19 | Northflank runs no migrations | **Closed as a documented release step** | `102e979` documents the manual step; the step was then performed: production is at `fe2026112902` |
| 20 | Documentation drift | **Closed** | `102e979`: four docs switched from Railway to Northflank, unit count stated as 11, manual migration step documented. `tests/test_repo_hygiene.py` |

### The CI criterion is deferred, not met

The acceptance criterion "CI green on main" is **not satisfied** and is not claimed to be. The
owner instructed on 2026-11-29 not to run shards and not to wait on CI, because the time is
tight. What was verified instead:

* local: 88 tests passed, 6 database tests skipped for lack of Postgres extensions locally
  (they run in CI);
* the application builds and all 20 gates connect;
* production: `alembic_version = fe2026112902`, `public` 119 tables, `apparel` 141, the five
  old constraints gone, `fihrist.world/healthz` and `/readyz` 200, 74 products, `outbox_events`
  pending 0.

### Merged without CI, on the owner's instruction

The owner then said: do not run CI at all, test the work yourself, then merge. So the branch was
tested by hand and merged into `main` (`9eaab08`, then `8f8fb47` for the ratchet), and PR #126 is
closed as merged.

Testing it by hand was worth doing: it found three things the red CI had been hiding.

1. `identity` imported `applications.install` to write the plan inclusions, closing
   `applications -> billing -> identity -> applications` — a cycle `test_module_boundaries`
   refuses. The inclusions are that layer's table and keys, so it now writes them from its own
   licence hook, registered ahead of the install hook because `install_entitled` reads the rows.
2. `billing` imported `applications.models` to write them, which is one layer reaching into
   another's tables. `plans.py` now owns only the plan rows; the keys travel back to the caller.
3. `tests/test_plan_inclusions_are_shared.py` tested a design that is not in the tree: it asserts
   a `fe2026112803_shared_plan_inclusions.py` migration with a `tenant_id IS NULL` shared row,
   while the migration that shipped writes one row per tenant. Deleted rather than kept green
   against nothing.

The coupling ratchet was already red on the old `main` (362 measured against a 360 baseline) and
is now 368 against 368, with both new statements named in the comment: `orders -> financial.service`
(a sale posts its entry in the same transaction) and `applications -> billing.services`.

What the local run could not cover: the database-backed tests, because the sandbox Postgres is an
older major version than production — `provision.py` fails on `GRANT MAINTAIN` (a 17+ privilege)
and the pg_trgm/pgvector extensions are absent. 150 tests passed and 10 database tests errored on
that role, which is an environment limit, not a code signal. Production is where the database
behaviour was verified: `alembic_version = fe2026112902`, `/healthz` and `/readyz` 200 after the
merge.

---

## End-to-end signup, run against production (2026-11-29)

The open item was "a real signup on the live site". It was run four times on `fihrist.world`, and
each run found something the local suites could not, because every one of these failures only
appears when the line executes:

1. **Every signup rolled back (85c7670).** `applications/install.py` imported `Tenant` from
   `billing.models`, where it never lived. The licence hook raised inside
   `seed_tenant_defaults`, so registration returned 500: no subscription, no inclusions, no store.
   The sector key is now read through SQL, which also keeps `applications` from importing
   `identity`. The same commit fixed a second dead import in
   `conversations/gateway/ingest.py`, which read `settings` from `app.core.config` (it exposes
   `get_settings()`); that line ran exactly when a staff reply came back from Meta as an echo.
   `tests/test_imports_resolve.py` now holds all 5286 `from app.… import …` lines in the tree to a
   name that exists or a submodule that imports.
2. **The store had no workspace (f97b3d8).** Tenant, user, plan, trial and inclusions were all
   written, and zero workspace rows: the licence installs per *workspace*, so `install_entitled`
   had nothing to install into and every gated route answered 403 `workspace_not_configured`.
   `seed_tenant_defaults` now creates the tenant's first workspace when it has none, before the
   licence is read, and stays idempotent for backfills.
3. **The owner could not open it (25746f9).** §151 keeps tenant and workspace membership apart,
   and `X-Workspace-Id` is refused without a membership row. Signup now writes that membership
   (owner role, `is_default`).
4. **The menu still said "not installed" (7952ad8).** The one-branch fallback — a request naming
   no workspace is answered for the account's only workspace — had landed on `/applications`
   only, not on `/applications/shell`. Both now resolve it the same way, and the shell returns the
   workspace id so the client stores it and every later call is scoped
   (`rememberWorkspace` in `frontend/src/lib/appShell.js`; a branch the owner picked is never
   overwritten).

Final verified state on production, with a fresh account on the free plan plus the 14-day trial:
`register` 202, `login` 200, `/applications/shell` 200 with `allowed: true`,
`reason: allowed`, the workspace id, ten modules (catalog, inventory, purchasing, pos, sales,
returns, customers, expenses, reporting, integrations) and nine settings sections;
`/api/v1/products` and `/api/v1/inventory/balances` answer 200 for the new account instead of
refusing. The three test tenants were then deleted; production is back to 46 tenants, 1 workspace
and 30 users.

Still open on this track: restaurants and pharmacies have no backend, so their pages stay "coming
soon"; and the trial's module set is only as good as the plan rows, which the owner deferred.

---

## Historical memberships, closed (2026-11-29, fe2026112904)

The last open tenancy gap was the accounts that existed before signup wrote memberships: 26
accounts, one workspace, one membership, and that one carried no role. Nothing failed while no
client sent `X-Workspace-Id` — and then the shell started returning the workspace id so calls
could be scoped, which meant the next page load would send the header and be refused on a shop
that had worked for months. The rule was not relaxed; the history was filled in.

`fe2026112904` gives each tenant that has a user the workspace it lacks (a tenant with no member
is left alone rather than given a store nobody opens), writes the membership carrying the role
the user already holds, marks the oldest workspace as default, and repairs role-less rows.
Applied to production in a transaction: 26 workspaces, 26 memberships, every membership with a
default, none role-less, and `alembic_version` at `fe2026112904`.

The same release had to fix the order problem first (99965f1). Applying a migration before the
image that knows it is the only safe order for a rolling deploy, and `schema_guard` refused
exactly that state — which is how the earlier release became a crash loop. Being behind still
refuses, a fork still refuses, an uninitialized database still refuses; being ahead now logs a
warning and serves, because an ahead schema is additive. So this release went out in two steps:
the guard first, then the migration and the code that needs it.

## 2026-11-29 — ملكية القيود الفريدة ونموذج الفروع: مقفول بدليل

**البند:** حد الفروع وقيود التفرد الباقية (`workspace-location-model`).

**حد الفروع على المواقع مش الأنشطة** — `HierarchyService._assert_branch_allowed` بيتحقق عند إنشاء
Location، وإنشاء نشاط جديد مابقاش بيتقيّد بعدد الفروع، وإجابة التسجيل بتنشئ الفروع الفعلية بأسمائها.
تحقق إنتاج: تسجيل بـ٣ فروع أنشأ ٣ فروع، وفرع رابع اترفض 400.

**أربعة قيود اتنقلت من الحساب للمتجر** (`fe2026112907`): اسم مجموعة المقاسات، اسم اللون، كود قائمة
الأسعار، كود قاعدة الخصم. كلها بقت `(tenant_id, workspace_id, name|code)` بـ`NULLS NOT DISTINCT`
عشان الصف اللي `workspace_id IS NULL` يفضل فريد ضد نفسه. القرار الكامل وسببه مكتوب في
`docs/reviews/constraint-ownership.md`، ومحمي بـ٦ اختبارات في `tests/test_constraint_ownership.py`
بتقرأ الموديلز والميجريشن وترفض الشكل القديم.

**اللي فشل واتصلح في نفس اليوم** — درس يستاهل التسجيل:
1. `fe2026112907` كتب أسماء الجداول بدون schema، والجداول في `apparel`، فالميجريشن فشل عند الإقلاع
   والتطبيق قام سليم على الختم القديم. الدرس: الفشل الصامت في الميجريشن مش بيوقف الخدمة، لازم يتأكد
   من `alembic_version` بعد كل نشر.
2. إضافة `WorkspaceScopeMixin` للموديل مش زي إضافة أعمدته للجدول: الميكسن بيعرّف `workspace_id`
   و`location_id` مع بعض، والميجريشن ضاف الأول بس، فكل قراءة وكتابة لمقاسات وألوان المحل ردت 500
   (`column shop_size_sets.location_id does not exist`). `fe2026112908` ضاف العمود الناقص وربطه
   بـ`locations` بـ`ON DELETE SET NULL`، وحارس جديد بيقرأ الميكسن ويرفض أي جدول ياخده من غير
   ميجريشن لكل عمود فيه.
3. خطأ تسمية: `_scope` اتعمل `_scope_guard` والنداءات فضلت `_scope`، فالشاشة ردت 500.

**تحقق إنتاج (2026-11-29):** متجرين تحت حساب واحد كل واحد حفظ نفس اسم اللون «اختبار القيد» ونفس
كود قائمة الأسعار `retail-test` بنجاح، وتكرار نفس الاسم أو نفس الكود داخل متجر واحد اترفض بـ`23505`
على `uq_shop_colours_tenant_workspace_name` و`uq_price_lists_tenant_workspace_code`. الـAPI:
`PUT/GET /apparel/options` رجع 200 بألوان المتجر نفسه. بعد التنظيف الإنتاج رجع ٤٦ تينانت و٢٦
workspace و٣٠ مستخدم، و`/healthz` و`/readyz` 200، والختم `fe2026112908`.

**باقي من نفس العائلة (بند جديد):** `business.vertical` و`business.setup_state` لسه على الحساب،
فمالك عنده متجرين لازم يكونوا نفس القطاع. ملكية الخدمات المشتركة ومزودوها مش ملك Apparel وده مقصود.

## 2026-11-29 — بيانات النشاط بقت على المتجر: البند مقفول

**البند:** `workspace-location-model` (حد الفروع + القيود الفريدة + نقل `business.vertical` و`business.setup_state`).

**اللي اتنقل:** `business.setup_state` بقى مسموح على مستوى المتجر، و`read_state`/`_write_state` بيقروا
ويكتبوا على المتجر الأول وبيرجعوا لإجابة الحساب لو المتجر مش موجود (نفس شكل `capabilities.py`،
بـ`UnknownScopeError` عشان متجر اتشال في نص الطلب ميفشّلش قراءة). مسارات الإعداد بتبعت متجر الطلب،
والكاشير بيقرأ حالة إعداد المتجر اللي ورديته بتاعته. `business.vertical` كان أصلاً بيسمح بالمتجر
والقراءة بتحاول المتجر الأول، فالبند كان ناقص فيه الكتابة بس.

**الميجريشن `fe2026112909`:** بينسخ إجابة الحساب الموجودة لـ`setup_state` و`vertical` على المتجر
الافتراضي لكل حساب (العضوية `is_default` وإلا الأقدم). نسخ مش نقل: صف الحساب بيفضل عشان أي متجر
يتعمل بعد كده يورثه، وده بالظبط السلوك القديم لمحل ما جاوبش عن نفسه. `ON CONFLICT DO NOTHING`
فالملف آمن لإعادة التشغيل. على الإنتاج: الختم بقى `fe2026112909`، و٦ صفوف `setup_state` و٣ صفوف
`vertical` اتنقلوا، وكل نسخة مطابقة لإجابة حسابها (منها `not_started` و`skipped` زي ما هي)،
و٢٠ متجر بلا صف خاص بيهم فبيقرأوا الافتراضي «تم» زي قبل كده بالظبط.

**الحراسة:** `tests/test_setup_state_scope.py` بخمسة اختبارات ثابتة (القراءة بتحاول المتجر الأول،
الكتابة بتحصل مكان القراءة، الكاشير بيقرأ متجر ورديته، الميجريشن بينسخ المفتاحين، ومفيش حذف لصف
الحساب). واتصلح كمان `analytics_agent.primary_sales_metric` اللي كان مسجّل قراءة في موديول من غير
ما يكون في `ENFORCED_KEYS` فالاختبار الحارس كان فاشل عليه قبل التغيير ده.

**كل بنود البند بقت مقفولة:** حد الفروع على المواقع (٤٧b0cfd + `fe2026112906`)، أربعة قيود فريدة
على المتجر (`fe2026112907` + `constraint-ownership.md`)، أكواد الموردين وترقيم المستندات بقرار
مكتوب، وبيانات النشاط على المتجر (`fe2026112909`).
