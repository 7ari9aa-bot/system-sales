# جرد وقياس بحث منتجات FIHRIST — 2026-12-12

الأساس: `main` عند `52137bc869b7e797160b75444b5028ef57f29a36` (tree `c5aebdd2`).
النطاق: جرد + مجموعة ذهبية + قياس baseline فقط. لا تنفيذ FTS/BM25/Exact جديد،
لا تثبيت/اعتماد موديلات (Qwen3-Embedding وMODA وPP-OCR قرار HAMED على Lightning)،
لا migration، لا كتابة إنتاج، كل الأعلام كما هي مقفولة.

## 1) خريطة مسارات البحث الحالية (بأدلة)

### الطبقة المشتركة: الطيّ العربي
- `backend/app/core/sql.py`: `arabic_regex()` يوسّع كل حرف لفئة إملاءات
  (ا/أ/إ/آ/ٱ، ة/ه، ي/ى/ئ، و/ؤ، ج/چ)، يشيل التشكيل والتطويل، يحوّل الأرقام
  العربية/الفارسية، الأكواد اللاتينية تتسامح مع `-`/`/`/مسافة بين أي حرفين،
  `SYNONYM_GROUPS` (beige/بيج/بيچ + ألوان مؤنثة بيضاء/سوداء/حمراء/خضراء/صفراء/زرقاء)،
  و`arabic_skeleton()` لجمع التكسير (قمصان→قمص، فساتين→فست، بناطيل→بنطل) والنسبة
  (كتانية→كتن) بشرط جمع/نسبة أو هيكل ≥4 حتى لا يندمج أحمد/محمد.
- لا يوجد: تجريد «ال» التعريف، مرادفات منتجات مصرية (جزمة/كوتشي)، مرادفات ألوان
  خارج المجموعات السبع (navy/كحلي، اوف وايت)، مرادفات مقاس بالكلام (ميديم/اكس لارج)،
  تسامح أخطاء كتابية (قميس) على هذه الطبقة.

### الأسطح المستهلكة
| السطح | الدليل | الدلالات | الترتيب |
|---|---|---|---|
| البحث العام | `core/search.py:PostgresSearch.search` + `operations/routers/search.py:global_search` (`GET /search`)، واجهة `frontend/src/components/dashboard/GlobalSearch.jsx` | token-AND، matched-variant (كلمة تطابق variant بلون/مقاس/SKU/باركود تصبح variant-scoped ولا يشهد لها العنوان)، active فقط، snippet بالمتغيرات المطابقة فقط. العملاء: FTS `search_ts @@ websearch_to_tsquery('simple')` + ILIKE + هاتف. **المنتجات لا تستخدم FTS إطلاقًا** رغم وجود العمود والفهرس | rank: عبارة كاملة 0، كل الكلمات بالعنوان 1، variant واحد يطابق الكل 2، مختلط 3، ثم العنوان |
| صفحة المنتجات | `catalog/routers/products.py:products_page` (`GET /products/page`) → `catalog/services/products.py:search_products/_product_filters` | نفس قاعدة matched-variant؛ فلاتر status/category/brand/season/material (season/material مطابقة label دقيقة case/space-insensitive). **بدون فلتر status ترجع draft/archived أيضًا** (تباين عن البحث العام). لا فلتر سعر/مخزون/فرع | newest افتراضيًا (لا صلة بحثية) |
| مخزون/فروع | `pos/stock_view.py:StockViewService._stock_query/list_stock` + `variant_token_condition` | نفس القاعدة على مستوى variant؛ فلاتر size/color (مطابقة دقيقة على مفاتيح size/مقاس/المقاس وcolor/colour/لون/اللون)، season/material، status in/low/out، warehouse يضيّق رصيد الفرع ولا يجمع الفروع. يستبعد archived فقط (**draft يظهر**) | title, sku |
| شبكة الكاشير | `pos/service.py:PosService.browse` | نفس `variant_token_condition`، active فقط، نطاق فئات البروفايل، مخزون فرع الريجستر | `created_at ASC` — **لا exact-first**: بحث SKU كامل لا يقدّم صاحبه |
| مسح الباركود | `pos/service.py:PosService.scan` → `catalog/services/identifiers.py:resolve_identifier` | مطابقة دقيقة (tenant+type+value)، barcode العام يجرب ean/gtin/upc، تنظيف أرقام عربية وzero-padding ورفض check-digit الخاطئ. هذا هو الـexact الوحيد الكامل | نتيجة واحدة أو لا شيء |
| مساعد التاجر (SI) | `ai/agents/sales_intelligence/tools.py:_si_product_detail` + `_name_tokens/_name_matches/_scoped_option_values`، و`_si_stock_status` | token-AND لكن **كل token يطابق variant مختلفًا** (EXISTS مستقل لكل كلمة) فينكسر matched-variant؛ `option_values::text` يطابق **مفاتيح** JSON («color» يطابق الكل)؛ لا بحث باركود/identifiers؛ يجرد «ال»؛ `_name_tokens` يسقط مقاس حرف واحد (M)؛ يشمل material/category/brand. المخزون in-memory بـ`_name_matches` | active ثم title |
| وكيل العملاء | `ai/agents/customer/tools/catalog.py:_search_catalog` | **OR لكل كلمة** (عكس باقي الأسطح) + ترتيب بعدد الكلمات المطابقة؛ أذرع: FTS `search_ts @@ plainto_tsquery('simple')`، ILIKE خام/منزوع أول حرف/حرفين، pg_trgm `%` بعتبة 0.2 على العنوان وكلماته. **لا `arabic_regex`** (لا طيّ/مرادفات/جمع تكسير)، **لا باركود/identifiers**، attributes/option_values containment، بوابات show_prices/show_stock/show_out_of_stock | عدد الكلمات ثم title |
| بحث الصورة | `ai/agents/customer/vision/retrieval.py:retrieve_candidates` + `indexer.py:index_product_images/sweep_unindexed_product_images` | pgvector cosine top-30 → أفضل صورة/منتج → cap 10، مقيد tenant+model+model_version، فهرسة idempotent بـunique(image,model,version) وsweep ساعي | مسافة cosine |
| واجهة الكاشير المحلية | `frontend/src/cashier/lib/searchText.js:foldText/foldedIncludes` | مرآة جزئية: طيّ حروف/أرقام/تشكيل + beige فقط. **لا ألوان مؤنثة، لا جمع تكسير، لا مرادفات** — تباين مقاس بالذهبية (fe-gendered/fe-plural) | — |
| فهرسة خارجية | `core/search_indexer.py:SearchIndexerService` | منفذ SearchIndexPort اختياري لأحداث product/customer؛ غير مفعّل افتراضيًا (لا محرك خارجي) | — |

### السكيما والفهارس
- `catalog/models.py:Product`: title/slug/description/attributes JSONB/season/material
  (نص حر)/status؛ `search_ts` عمود GENERATED tsvector('simple', title وزن A +
  description وزن B) — **لا يشمل variant titles/SKU/options/material/category/brand**.
  فهارس: `uq_products_tenant_slug`، `ix_products_tenant_status`،
  `ix_products_tenant_season/material` (partial)، `ix_products_search_ts` GIN
  (migration `b2e3d4f5a6c7`)، `ix_products_title_trgm` GIN trgm (`fe2026101714`).
- `ProductVariant`: sku (unique لكل tenant)، title، option_values JSONB، price،
  is_active؛ `ix_product_variants_tenant_product`، `ix_product_variants_title_trgm`.
  **لا فهرس على option_values (GIN) ولا على sku بحثيًا** — بحث `~*` على
  sku/option values/identifiers مسح متسلسل بطبيعته (regex غير قابل للفهرسة هنا).
- `ProductIdentifier`: (tenant,type,value) unique + `ix_product_identifiers_tenant_type_value`
  (`fd2026100402`) — يدعم الـexact scan؛ بحث fragment بـ`~*` لا يستخدمه.
- pgvector: `product_embeddings` (صورة) + HNSW على knowledge_items/memories فقط
  (`b8c9d0e1f2a3`). **لا embedding نصي للمنتج، لا BM25، لا دمج موحد** (مؤكد بالجرد).
- FTS موجود لكن مستهلكه الوحيد فعليًا: عملاء البحث العام + وكيل العملاء.
  trgm مستهلكه الوحيد: وكيل العملاء.

## 2) المجموعة الذهبية
- `backend/tests/golden/product_search_golden.json`: بذرة 15 منتجًا (13 لمستأجر A +
  كناري B بنفس العنوان/SKU/الباركود ومنتج كناري فريد) و82 حالة مصنفة:
  أسماء، طيّ عربي، مرادفات/ألوان مؤنثة، جمع تكسير، نسبة خامة، مرادفات منتج،
  أخطاء كتابية، SKU/باركود (دقيق/جزئي/أرقام عربية/فواصل)، مقاس/لون/خامة/موسم،
  مخزون/فرع/توفر، سعر، matched-variant وعدم تطابق لون×مقاس، عزل مستأجر،
  archived/draft/بلا متغيرات، حقن regex/LIKE، وواجهة الكاشير ووكيل العملاء وSI.
  `expected_*` هو السلوك المرغوب؛ `known_gap=true` فجوة مقاسة حاليًا.
- `backend/tests/golden/product_search_harness.py`: محاكاة characterization نقية
  لدلالات الأسطح الحالية باستخدام `arabic_regex` الحقيقي — ليست كود بحث إنتاجي
  ولا تنفيذًا جديدًا. أسطح DB-only (customer_agent/SI) تُسجل غير منفذة.
- `backend/tests/test_product_search_golden.py`: بوابة characterization — المعروف
  الجيد يمر، والفجوة المعروفة يجب أن تظل فاشلة حتى تُحدّث الذهبية مع الإصلاح.
- `backend/tests/test_product_search_golden_db.py`: نفس البذرة على الخدمات الحقيقية
  (catalog/global/stock/scan + كناري) — يحتاج Postgres وREQUIRE_DB=1.
- `backend/scripts/dev/product_search_baseline.py`: قياس قابل إعادة التشغيل.

## 3) قياس baseline (منفذ فعليًا محليًا)
تشغيل: `python3 backend/scripts/dev/product_search_baseline.py --json`
- 82 حالة: 76 منفذة بالمحاكاة، 6 DB-only غير منفذة
  (cust-or-partial, cust-typo-trgm, cust-barcode, si-cross-variant,
  si-option-key, si-size-one-char).
- معروف جيد: **58/58**. فجوات معروفة ما زالت فاشلة: **18/18** (بالتصميم).
- مقابل السلوك المرغوب (شامل الفجوات): precision ‏0.8554، recall ‏0.7717، F1 ‏0.8114.
- زمن المحاكاة: p50 ‏0.42ms، p95 ‏1.08ms للحالة — **زمن harness بالذاكرة، ليس زمن Postgres**.
- اصطناعيًا بتكرار البذرة إلى 5200 منتج/8800 variant: p50 ‏~220–280ms للحالة
  بالمحاكاة البايثونية — مؤشر على كلفة regex-scan خطيًا، لا قياس DB.
- **لم ينفذ**: أي قياس Postgres فعلي (لا Postgres/pytest/sqlalchemy في هذه البيئة،
  ولم يُثبّت شيء)، ولا FTS/trgm/SI حيًا، ولا p50/p95 قاعدة بيانات. اختبار DB
  مكتوب للـCI ولم يُشغّل هنا؛ احتمال يحتاج ضبط GUC عند بذر مستأجر B تحت RLS.

## 4) فجوات مرتبة بالأثر (لفرق التنفيذ)
1. **مقاس حرف واحد يطابق داخل SKU** (مقاس فعليًا: «رمادي L» يرجع قميص رمادي M لأن
   L داخل `SH-LIN-GRY-M`؛ «قميص L» يطابق المتغيرات الأربعة). يكسر matched-variant
   في أهم سؤال محل. يحتاج قاعدة exact/word-boundary لتوكنات المقاس واللون على
   option_values بدل substring على SKU — عند فريق Exact/الدمج.
2. **تباين دلالات الأسطح**: وكيل العملاء OR بلا طيّ عربي ولا باركود؛ SI يكسر
   matched-variant ويطابق مفاتيح JSON ويسقط مقاس M؛ الكتالوج يرجع archived/draft
   بلا فلتر بينما العام active فقط والمخزون يظهر draft؛ واجهة الكاشير بلا مؤنث/جمع.
   الدمج الموحد يجب أن يوحد العقد قبل أي محرك.
3. **لا exact-first خارج المسح**: SKU/باركود كامل في الكاشير/الكتالوج ترتيبه
   created_at/newest؛ fragment يخلط منتجات. عند فريق Exact.
4. **«ال» التعريف** لا تُجرّد على أسطح matched (القميص لا يجد قميص) بينما SI يجردها.
5. **مرادفات مصرية غائبة**: جزمة/كوتشي، navy/كحلي، اوف وايت، cotton/قطن،
   ميديم/اكس لارج، موسم بالكلام (صيفي≠SS26). مصدرها يجب أن يكون بيانات/إعداد
   محل قابلًا للتحرير لا قوالب ثابتة (قاعدة عدم الترقيع).
6. **أخطاء كتابية**: قميس/فستن لا تجد شيئًا إلا عند وكيل العملاء (trgm). تعميم
   trgm/FTS على باقي الأسطح عند فريق FTS/BM25 مع قياس الذهبية قبل/بعد.
7. **لا فلتر سعر** في أي سطح بحث (الذهبية تسجل الدلالات المرغوبة)، ولا فلتر
   مخزون/فرع في الكتالوج/العام (موجود بالمخزون فقط).
8. **أداء**: `~*` على sku/option_values/identifiers بلا فهارس داعمة؛
   `search_ts` لا يشمل variants/options/material؛ trgm على العناوين فقط.
   أي خطة فهرسة تقاس على الذهبية + EXPLAIN على بيانات بحجم حقيقي في CI/بيئة اختبار.
9. **embedding نصي منتج وBM25 ودمج موحد**: غير موجودة (مؤكد) — تنتظر قرار/تثبيت
   HAMED للموديلات؛ الذهبية جاهزة كمعيار قبول لها (recall على مرادفات/أخطاء
   دون كسر matched-variant وعزل المستأجر وexact).

## 5) توصيات للفرق الأخرى
- فريق Exact: ابدأوا بفجوة 1 و3؛ حالات القبول `mv-grey-l-mismatch`,
  `mv-shirt-l-variants`, `sku-fragment`, `barcode-*`.
- فريق FTS/BM25: وحّدوا عقد الأسطح أولًا (فجوة 2)، ثم وسّعوا `search_ts` أو
  وثيقة بحث تشمل variant/options/material/category، وقيسوا قبل/بعد بالذهبية؛
  لا تكسروا matched-variant بدمج OR.
- فريق Embedding: حالات القبول الصعبة `syn-*`, `typo-*`, `definite-article*`؛
  العزل والـexact بوابات صلبة لا تُدمج بالتشابه.
- الكل: أي إصلاح لفجوة يقلب `known_gap` في نفس التغيير؛ الاختبار مصمم ليفشل
  عند إصلاح صامت بلا تحديث الذهبية والتقرير.
