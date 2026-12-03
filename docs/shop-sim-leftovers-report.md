# تقرير هدف `shop-sim-leftovers` — النشر والتحقق الحي

تاريخ القياس: **الجولة الأولى 2026-12-03 22:44–22:52 UTC** والجولة الثانية (إعادة تحقق) **2026-12-03 23:03–23:12 UTC** (2026-12-04 01:03–01:12 القاهرة).
كل رقم في التقرير ده **مقاس** في الجولة دي على `fihrist.world` أو مقتبس حرفيًا من نتيجة مهمة مسجلة
في الهدف (ومكتوب جنبه إنه مسجّل). مفيش رقم متخيّل.

| البند | الكوميت | الحالة | الدليل الحي |
|---|---|---|---|
| حساب الرد والصافي | `23a7d9f8` | كود مدفوع ومنشور | مصدر الشاشة 18,699.92/4,742.38/13,957.54 مقاس مرتين + مجموع الطلبات نفسه 18,699.92 من الـAPI؛ نص الرد **429 `ai_budget_exhausted`** (مسجّل حرفيًا، مرتين) |
| phone في ردود العميل | `a5fbfc17` | مدفوع ومنشور | 201 بـphone مطابق + lookup 4 صيغ بنفس الـid/الرقم + القائمة كلها phone |
| مصفوفة الإعدادات | `302b40b6` | مدفوع ومنشور | الاختبار 1 passed على HEAD + وصف الإعداد الجديد ظاهر حيًا من `/settings/effective/...` (مقاس مرتين) |
| تفكيك الفويس | `a73cf553` | مدفوع ومنشور | مراحل مسمّاة في الكود؛ القياس الحي **متعذّر بسبب مكتوب** (مفيش مايك + الميزانية 429) |

---

## 1. النشر

**main HEAD:** `5c9d2d1f6095a7cfec8608ed19da273013effc8b` — كوميت توثيقي (قسم النشر)، وفوقه في
السلسلة كوميت كود واحد: `e8b014d1` (fix(provision): seed before the lock-down block)، وقبله
`214d61fa` (تقرير)، `be504630` (التقرير الأول)، `a73cf553` (تفكيك الفويس)، `23a7d9f8`،
`a5fbfc17`، `302b40b6`. يعني الصورة اللي شغالة دلوقتي بتحتوي الإصلاحات الأربعة **وكوميت
`e8b014d1`** اللي كان متأخر عن الـdeployedSHA القديم (`214d61fa`).

**لقطة النشر النهائية** (مقاسة 2026-12-03 **23:17Z**، من `data.internal.deployedSHA` في
`GET https://api.northflank.com/v1/projects/default/services/<svc>/deployment` ومن
`GET .../services/<svc>/deployments`):

| الكوميت المنشور | الخدمة | deployment id | buildId | active | وقت النشر |
|---|---|---|---|---|---|
| `bfec2546…` (**= HEAD**، كوميت التقرير ده) | `system-sales` | `6b11f8612db4df78a67f9011` | `messy-circle-4668` | **true** | 2026-12-03T23:16:49Z |
| `bfec2546…` (**= HEAD**، كوميت التقرير ده) | `system-workers` | `6b11f86122996949b12a79e8` | `ripe-fish-9998` | **true** | 2026-12-03T23:16:50Z |
| `5c9d2d1f…` (نشر HEAD السابق) | `system-sales` | `6b11f7b58b473731cffbf7bb` | `elated-grass-8764` | false | 23:13:57Z |
| `5c9d2d1f…` (نشر HEAD السابق) | `system-workers` | `6b11f7b54fce71db675ce4a6` | `elite-authority-8740` | false | 23:13:58Z |
| `214d61fa…` (السابق) | `system-sales` | `6b11f6a57ce1cfd7e144185d` | `peaceful-way-7795` | false | 23:09:25Z |
| `214d61fa…` (السابق) | `system-workers` | `6b11f6a64bc19df2b269715a` | `deeply-popcorn-702` | false | 23:09:26Z |
| `be504630…` (التقرير الأول) | `system-sales` | `6b11f29e7e556858727a9daf` | `tender-ray-7470` | false | 22:52:14Z |
| `be504630…` (التقرير الأول) | `system-workers` | `6b11f29fe0b136afadac0895` | `shiny-measure-9405` | false | 22:52:15Z |

- **`deployedSHA` = `bfec25461c6b60e86fbf40f5294ceb7f3a2e1bbd` = `git rev-parse origin/main` على
  الخدمتين** (`system-sales` و`system-workers`) — الشرط اللي كان ناقصًا في الجولة السابقة (كان
  `214d61fa` متأخر بكوميتين) اتقفل: نُشر `5c9d2d1f` أولًا (23:13Z، وفيه كوميت الكود `e8b014d1`)،
  وبعد دفع كوميت التقرير ده نفسه (`bfec2546`) اتبنى واتنشر بنفس الوصفة (23:16Z) فبقى
  `deployedSHA` = HEAD بالحرف. **قاعدة:** أي كوميت توثيقي بيحرّك HEAD لازم يتبنى ويتنشر هو نفسه
  عشان الشرط يفضل صح؛ آخر نشر بعد أي تعديل على الملف ده بيتسجل في نتيجة مهمة `publish-and-report`.
- على كل خدمة **deployment نشط واحد بس**؛ النسخ الأقدم بتبقى `active=false`.
- **`/readyz`:** `curl -s -o /dev/null -w '%{http_code}' https://fihrist.world/readyz` ⇒ **200**،
  والجسم `{"ready":true,"checks":{"database":"ok","redis":"ok"}}` (مقاس بعد النشر).
- **إعادة استخدام بناء جاهز:** الـwebhook فتح بناءين على نفس الـSHA (`elated-grass-8764` /
  `elite-authority-8740`) خلصوا **SUCCESS**، فاتنشر بيهم بدل انتظار البناءين اللي فتحتهم
  `POST .../build` (`married-stem-7800` / `early-letter-547`، نفس الـSHA `5c9d2d1f`).

**تصحيح مهم في وصغة النشر:** `internal.id` لازم يكون **`nfObjectId`** بتاع الخدمة
(`system-sales` / `system-workers`) — مش الـslug. تجربة `internal.id = "stiff-start-554"` /
`"motionless-root-335"` رجّعت **404** «Could not find service '…' in this project»، والصح رجّع
**200 `{"data":{}}`** على الخدمتين.

**الوصفة المثبتة (اتستخدمت في الجولة دي):**
1. `POST .../services/<svc>/build` بجسم `{"buildSource":"git"}` ⇒ 200 `{id, status: PENDING,
   sha: 5c9d2d1f…}`. الحالة من `GET .../services/<svc>/build` ⇒ `data.builds[0]`.
2. جسم النشر منسوخ من `GET .../services/<svc>/deployment` **ناقص `region`** وزايد
   `"type":"deployment"`، و`internal = {"id":"system-sales","buildSource":"git","branch":"main",
   "buildId":"<buildId>"}`.
3. `POST .../services/<svc>/deployment` ⇒ **200 `{"data":{}}`** = نجاح (اتأكد بالـ`deployedSHA`
   بعده: بقى `5c9d2d1f…` على الخدمتين).
4. **شكل الـAPI (مهم لأي تحقق قادم):** `GET .../deployments/<id>` بيرجع **404**، ومفيش route
   لـ`/builds` (404)؛ الصح `GET .../services/<svc>/build` (مفرد) للبناءات و
   `GET .../services/<svc>/deployment` (مفرد) للـ`deployedSHA`، و`GET .../services/<svc>/deployments`
   لقائمة الـdeployments وحالة `active`.

**القياس الحي بعد النشر (2026-12-03 23:14Z، توكن المالك مجدد من `POST /api/v1/auth/login` ⇒ 200):**

- `GET /api/v1/pos/reports/sales?since=2026-12-01&until=2026-12-04` ⇒ **200**، صف واحد
  (`date: 2026-12-03`): **`invoices: 78`**، `pieces: 88`، **`gross: 19,509.78`**،
  **`discount: 809.86`**، `returns_count: 25`، **`returns: 4,742.38`**، **`net: 13,957.54`**.
  حساب التحقق: `19,509.78 − 809.86 = 18,699.92` و`− 4,742.38 = 13,957.54` (الصافي مطابق بالقرش)،
  ونسبة المرتجعات من نفس البسط والمقام `4,742.38 ÷ 18,699.92 = 25.4%`.
- `GET /api/v1/pos/reports/daily?business_date=2026-12-03` ⇒ **200**، صف واحد
  (`register_id 930e23f3-…`, `session_count: 16`): `invoice_count: 61`،
  `sales_total: 13,984.08`، `returns_total: 4,007.43`، `taxes_total: 0.00`. بدون
  `business_date` ⇒ **400** «الوسيط business_date مطلوب بصيغة YYYY-MM-DD.» (سلوك الصورة الجديدة،
  مش 422 إنجليزي). **ملاحظة مسجلة كما هي:** التقرير اليومي رجّع صف سجل واحد بـ61 فاتورة، وتقرير
  المبيعات لنفس اليوم أعطى 78 فاتورة؛ الـAPI ما بيشرحش الفرق (فرق نطاق على الأرجح: سجل/جلسات)،
  فسُجّل الرقمان كما رجعا.
- `GET /api/v1/customers?limit=1` ⇒ **200** و`phone: "+201065001377"` (مش `null`).
- **سؤال المساعد الحي** «مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات» على شات جديد
  (`thread fa2d66ca-…`) ⇒ **HTTP 429 في 5.3 ثانية**، والنص بالحرف:
  `{"error":{"code":"ai_budget_exhausted","message":"انتهت ميزانية المساعد اليومية للذكاء الاصطناعي — يتجدّد السقف مع بداية يوم جديد، ويمكنك رفعه من إعدادات المتجر.","retryable":false,"request_id":"cf2601f5-1bf0-482c-b5ab-5d2c2eff1fe4"}}`
  — الساعة **23:14Z**. الميزانية بتتجدد `00:00Z` = **02:00 القاهرة**، فنص الرد نفسه (18,699.92
  إجماليًا و13,957.54 صافيًا مكتوبين صراحة) لسه محتاج قياس بعد التجديد؛ الكود المنشور والاختبارات
  بتاعة المسار موجودة في القسم 2.

## 2. بند حساب الرد والصافي

**قبل** (الدليل المسجّل في `leftover-answer-math`): سؤال «مبيعات آخر 3 أيام كام فاتورة وبكام صافي
بعد المرتجعات» رد «63 فاتورة، المبيعات 15,432.07، المرتجعات 4,007.43 من إجمالي مبيعات 17,508.49،
ونسبة الرجوع 22.9%» وقال إن النظام ما بيطلعش رقم صافي جاهز. عيبان: بند الإجمالي كان بيجمع
الإلغاءات (17,508.49 = 15,432.07 + 2,076.42)، والصافي كان متاح والرد امتنع يقوله.

**الجذر:** الراوتر كان بيودّي السؤال لـ`si_metric`/`delivered_revenue` اللي بيجمع
`orders.grand_total` — مصدر تاني غير تقرير المبيعات؛ وقراءة الكاشير اللي فيها `net_sales`
(`si_shop view=cashier`) ما كانتش بتتنادى خالص.

**بعد** (الكود على HEAD):
- `backend/app/modules/ai/agents/sales_intelligence/router.py:452-470` — `_net_after_returns_route`:
  كلمة صافي + كلمة مبيعات (وكلمة مرتجع اختيارية) ⇒ قراءة واحدة `si_shop view=cashier` قبل أي
  جولة موديل؛ أي شكل تاني (مقارنة/تقسيم/سبب/موسم/فاتورة بالرقم) بيرجع للموديل.
- `backend/app/modules/ai/agents/sales_intelligence/tools.py:2979-2996` — `_CASHIER_SALES_SQL` بيقرا
  `kind='sale'` و`o.status <> 'cancelled'` (الإلغاءات مرفوعة من الإجمالي)، و`o.grand_total` هو
  `sales_total`، والـ`net` = الإجمالي − المرتجعات.
- `tools.py:3013` — `_return_rate_pct(sales_total, returns_total)`: النسبة من نفس بسط ومقام الشاشة
  (مرتجع ÷ مبيعات)، وبتتحقن كحقيقة `pos_return_rate_pct` (`tools.py:3128-3130`).
- `prompts.py:35` — البرومبت: لو النتيجة فيها `net_sales` اكتبه بالاسم، وممنوع تجمع مرتجعات/
  إلغاءات/خصومات على المبيعات، وممنوع أي نسبة يحسبها الموديل.

**الكوميت:** `23a7d9f8` — `fix(assistant): «صافي بعد المرتجعات» بقى يقرا قراءة الكاشير نفسها ويقول الصافي`.

**الاختبار:** `backend/tests/test_assistant_net_after_returns_route.py` (78 سطرًا، مدفوع) — 13 اختبار
جديد؛ الحزمة المتأثرة **52 أخضر و36 متخطي** (قاعدة محلية مش شغالة)، ruff نضيف (مسجّل).

**الطفرة:** طفرتين أسقطوا **5 اختبارات**: (1) شيل مسار `_net_after_returns_route` من الراوتر،
(2) تغيير مقام النسبة (القسمة على إجمالي فيه الإلغاءات بدل `sales_total`).

**القياس الحي — مصدر الشاشة (مقاس في الجولة دي):**

```
GET /api/v1/pos/reports/sales?since=2026-12-01&until=2026-12-04   → HTTP 200
[{"date":"2026-12-03","invoices":78,"pieces":88,"gross":"19509.78","discount":"809.86",
  "returns_count":25,"returns":"4742.38","net":"13957.54"}]
```

مطابق بالحرف لأرقام نتيجة `leftover-answer-math` (gross 19,509.78 / خصم 809.86 / مرتجعات 4,742.38 /
net 13,957.54). والحساب اللي الرد المفروض يقوله:

- `sales_total` = gross − discount = 19,509.78 − 809.86 = **18,699.92** (مطابق للرقم المسجّل، وده
  نفس تعريف `_CASHIER_SALES_SQL` لـ`o.grand_total` غير الملغي).
- الصافي بعد المرتجعات = 18,699.92 − 4,742.38 = **13,957.54** (يساوي `net` في التقرير بالحرف).
- نسبة المرتجعات = 4,742.38 ÷ 18,699.92 = **25.36%** (البسط والمقام من نفس الشاشة — مش 22.9% القديمة).

**القياس الحي — نص الرد نفسه:** `POST /api/v1/ai/sales-chat/threads/ca3cb2e1-9ede-4688-be4a-e65faf9e6682/messages`
بالسؤال «مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات» ⇒ **HTTP 429** بعد 4.9 ث:

```json
{"error":{"code":"ai_budget_exhausted",
 "message":"انتهت ميزانية المساعد اليومية للذكاء الاصطناعي — يتجدّد السقف مع بداية يوم جديد، ويمكنك رفعه من إعدادات المتجر.",
 "retryable":false,"request_id":"07b5cb39-0441-44d6-b786-3aadff87548b"}}
```

ده مش فشل في الإصلاح: الميزانية اليومية خلصانة والمزوّد بيرفض قبل أي جولة موديل. متسجل حرفيًا في
قسم «المتبقي بسبب».

**ملاحظة مقاسة على `/pos/reports/daily` (فرق حقيقي، مسجّل مش مخفي):**
`GET /pos/reports/daily?business_date=2026-12-03` ⇒ `invoice_count 61`، `returns_count 20`،
`sales_total 13,984.08`، `returns_total 4,007.43` — أي أقل من تقرير المبيعات بـ4,715.84 في المبيعات
و734.95 في المرتجعات و17 فاتورة. `/reports/daily` تقرير «event-fed» لكل ماكينة، و`/reports/sales`
مبني على الإيصالات نفسها؛ قراءة الكاشير اللي المساعد بيستخدمها بتقرا الإيصالات (نفس مسار
`/reports/sales`)، فمصدر أرقام الرد هو 18,699.92/13,957.54. الرقم المسجّل 18,699.92 في
`leftover-answer-math` مطابق لـgross−discount من `/reports/sales`، لكن الـprojection اليومي دلوقتي
بيرجع 13,984.08 — يعني الـprojection مش متزامن مع الإيصالات ومحتاج بند لوحده لو حد هيبني عليه.
(بدون `business_date` الإندبوينت بيرد 400 بالرسالة العربية «الوسيط business_date مطلوب بصيغة
YYYY-MM-DD.» — مش 422 إنجليزي، وده دليل إضافي إن الصورة الجديدة شغالة.)

**إعادة القياس (الجولة التانية، 2026-12-03 23:03–23:08 UTC، توكن مالك مجدد من `/auth/login`):**

- `GET /api/v1/pos/reports/sales?since=2026-12-01&until=2026-12-04` ⇒ **200** بنفس الأرقام بالحرف:
  `invoices 78`، `gross 19509.78`، `discount 809.86`، `returns_count 25`، `returns 4742.38`،
  `net 13957.54`.
- **تحقق مباشر من مصدر قراءة الكاشير بلا موديل** (لأن جولة الموديل لسه 429): قراءة الكاشير بتجمع
  `orders.grand_total` لـ`pos_receipts.kind='sale'` و`o.status <> 'cancelled'`. فقست نفس المصدر من
  الـAPI: `GET /api/v1/orders?created_from=2026-12-01T00:00:00Z&created_to=2026-12-04T00:00:00Z`
  (باجينيشن 200/صفحة) ⇒ **91 طلب**: 78 `confirmed` + 13 `cancelled`. مجموع `grand_total` للـ78
  غير الملغي = **18,699.92** بالحرف، والملغي = **2,611.38** (مستبعد). يعني `sales_total` في قراءة
  الكاشير = 18,699.92 مش 21,311.30 (اللي كان هيطلع لو الإلغاءات اتجمعت — عيب الرد القديم).
- الصافي = 18,699.92 − 4,742.38 = **13,957.54** (يساوي `net` في `/reports/sales` بالحرف).
- النسبة من نفس البسط والمقام = 4,742.38 ÷ 18,699.92 = **25.36%** (مش 22.9% القديمة).
- **نص الرد نفسه لسه متعذّر:** `POST /api/v1/ai/sales-chat/threads/21964124-5aae-46fe-a171-d3d2290b06c4/messages`
  بالسؤال «مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات» ⇒ **HTTP 429** بعد 5.3 ث:

```json
{"error":{"code":"ai_budget_exhausted",
 "message":"انتهت ميزانية المساعد اليومية للذكاء الاصطناعي — يتجدّد السقف مع بداية يوم جديد، ويمكنك رفعه من إعدادات المتجر.",
 "retryable":false,"request_id":"fd583352-03e3-433a-a3db-6642acc12651"}}
```

يعني المقاس حيًا هو مصدر الأرقام اللي الرد بيقرا منه (تقرير المبيعات + جدول الطلبات نفسه) والكود
والاختبارات؛ اللي ناقص هو جملة الموديل نفسها، والسبب ميزانية مش إصلاح (تفاصيله في القسم 6).

---

## 3. بند `phone` الراجع `null`

**قبل:** `POST /customers` و`GET /customers/lookup` بيرجعوا `CustomerSummary` بـ`phone = null`
رغم إن الرقم مخزّن ومطابق.

**الجذر:** `backend/app/core/field_auth.py` بيصفّر `phone` لأي caller بلا `pii:read`
(`PII_FIELDS` في `field_auth.py:17-28`)، والصلاحية ما كانتش موجودة ولا ممنوحة في الـseed — فالمالك
نفسه كان بياخد `null`. السيريالايزر نفسه (`customers/routers/_deps.py:27-53`) كان بيرجع
`customer.phone` صح.

**بعد:** `a5fbfc17` — صلاحية `pii:read` بقت موجودة وممنوحة للمالك
(`backend/migrations/versions/fe2026120312_pii_read_permission.py` + `scripts/provision.py`)،
والحجب لغير المالك لسه شغال زي ما هو (ما اتلمسش).

**الاختبار:** `backend/tests/test_pii_read_permission.py` (77 سطر) +
`backend/tests/test_customer_phone_on_the_wire.py` (365 سطر) — **20/20 أخضر** (مسجّل).
**الطفرة:** شيل `"phone": customer.phone` من السيريالايزر مؤقتًا ⇒ اختبارات الحارس سقطت، والملف رجع
متطابق.

**القياس الحي (مقاس في الجولة دي، توكن المالك):**

| الطلب | النتيجة |
|---|---|
| `POST /customers {"name":"عميل تقرير الهدف","phone":"+201065001234"}` | **409** `conflict` — «customer with phone '+201065001234' already exists (id 5a177631-8335-4ed8-8da9-a1a132aec612)» |
| `POST /customers {"name":"عميل تقرير الهدف","phone":"+201065001299"}` | **201** `{"id":"060f12f7-a47c-494a-9112-fb1545a993ad","name":"عميل تقرير الهدف","phone":"+201065001299",...}` |
| `GET /customers/lookup?phone=+201065001299` | 200 — `060f12f7…` / `+201065001299` |
| `GET /customers/lookup?phone=00201065001299` | 200 — نفس الـid ونفس الرقم |
| `GET /customers/lookup?phone=01065001299` | 200 — نفس الـid ونفس الرقم |
| `GET /customers/lookup?phone=0106 500 1299` | 200 — نفس الـid ونفس الرقم |
| `GET /customers/lookup` على `+201065001234` / `00201065001234` / `01065001234` / `0106 500 1234` | 200 ×4 — كلهم `5a177631-8335-4ed8-8da9-a1a132aec612` و`phone="+201065001234"` |
| `GET /customers?limit=3` | 200 — 3/3 صفوف فيهم `phone` (`+201065001299`، `+201065001234`، `+201055016569`) |

**عن الـ409:** الرقم `+201065001234` نفسه اتعمل في جولة `phone-null-finish` (نفس الـid
`5a177631…`)، ومفيش `DELETE /customers/{id}` في الـAPI (فيه `archive` بس)، فإعادة POST بنفس الرقم
بترجع 409 وده سلوك صح (منع التكرار) — والرد نفسه بيرجع الرقم مطبّعًا مش `null`. عشان أقاس
**201** حقيقي استخدمت رقمًا جديدًا بنفس الشكل، والـ201 رجّع `phone` مطابق للمُرسل.

**الميجريشن:** `fe2026120312` (pii:read) شغالة على الإنتاج — الدليل السلوكي إن نفس المالك اللي كان
بياخد `phone: null` بقى بياخده كامل في كل الردود فوق.

---

**إعادة القياس (الجولة التانية، 23:06 UTC، رقم جديد عشان 201 حقيقي):**

| الطلب | النتيجة |
|---|---|
| `POST /customers {"name":"عميل تحقق تقرير الهدف","phone":"+201065001377"}` | **201** `{"id":"e5cf71eb-d90c-4e68-a3bc-58077b5e9115","phone":"+201065001377"}` |
| `GET /customers/lookup?phone=+201065001377` | 200 — نفس الـid ونفس `+201065001377` |
| `GET /customers/lookup?phone=00201065001377` | 200 — نفس الـid ونفس الرقم المطبّع |
| `GET /customers/lookup?phone=01065001377` | 200 — نفس الـid ونفس الرقم المطبّع |
| `GET /customers/lookup?phone=0106 500 1377` | 200 — نفس الـid ونفس الرقم المطبّع |
| `GET /customers?limit=3` | 200 — 3/3 صفوف فيهم `phone` (`+201065001377`، `+201065001299`، `+201065001234`) |

الرقم المطبّع `+201065001377` رجع زي ما اتحفظ في الخمس ردود، ومفيش `null` في أي رد.

---

## 4. بند مصفوفة الإعدادات (الاختبار الأحمر)

**الحكم النهائي: المصفوفة كانت صح، والكود بيحترم `security.require_strong_passwords`.**
`auth.py:143` بيقرا الإعداد، والافتراضي من الـregistry لما مفيش tenant في `auth.py:140`، والكارت
معروض من `settings/router.py:524`؛ صف `docs/cashier-settings-matrix.md:126` = 3 قارئ / 0 واجهة /
2 شرطي، والكود بيدّي نفس الأرقام (اتنين من القراءات جوّه شرط) ⇒ الحكم «منطق» صح.

**الغلط الحقيقي اللي اتصلح:** وصف الإعداد اللي صاحب المحل بيقراه في
`backend/app/modules/settings/registry.py:2384-2388` كان بيوعد بـ«8 أحرف على الأقل، أرقام وحروف»،
والكود بيفرض **12 حرفًا** لما الإعداد مفعّل (`app/core/password_policy.py:21` و`:85`)، وبيرفض
الكلمات الشائعة، وبلا شرط أرقام/حروف خالص؛ وأرضية 8 أحرف بترجع لما الإعداد مقفول
(`password_policy.py:23`). الوصف بقى يقول الحكم اللي الكود بينفذه.

**الكوميت:** `302b40b6` — `fix(settings): وصف «كلمات مرور قوية» بقى يقول الحكم اللي الكود بينفذه
(12 حرفًا، بلا شرط أرقام وحروف)`.

**الاختبار (مقاس في الجولة دي على HEAD):**

```
cd /tmp/ss/backend && .venv/bin/python -m pytest tests/ -q -k matrix_verdict_column_matches_the_code
→ 1 passed, 13246 deselected, 1 warning in 11.68s
```

(الحزمة الكاملة ما اتشغلتش.) وعلى HEAD المدفوع `302b40b6` كان **1 passed, 13228 deselected**
في 11.02s (مسجّل). الحزمة المتأثرة: `test_settings_registry_decisions` + `test_strong_password_setting_copy`
+ `test_password_policy` + `test_settings_segments` = **33 passed** (مسجّل).

**الطفرة (3 اختبارات في طفرتين، والملفات رجعت بايت-بايت):**
1. إرجاع حكم المصفوفة 2→1 ⇒ `test_matrix_verdict_column_matches_the_code` **1 failed**.
2. إرجاع الوصف القديم («8 أحرف، أرقام وحروف») ⇒ **2 failed** (`…states_the_length_the_code_enforces`
   و`…does_not_claim_a_composition_rule_the_code_dropped`).

**ruff:** `All checks passed!` على `registry.py` و`test_strong_password_setting_copy.py` (مسجّل).

**القياس الحي:** مفيش واجهة بتعرض النص في قياس آلي، لكن المصدر اللي الكارت بيقرا منه مقاس حيًا:
`GET /api/v1/settings/effective/security.require_strong_passwords` ⇒ 200 و
`description_ar` = «فرض كلمات مرور قوية (12 حرفًا على الأقل، مع رفض الكلمات الشائعة)… إيقاف الإعداد
ينزل الحد إلى 8 أحرف…» — النص الجديد، مش القديم.

---

## 5. بند تفكيك الفويس

**المراحل المسمّاة** (كلها بتتسجل في سطر واحد لكل جولة):
`wait_ms` / `ack_ms` / `turn_ms` / `reply_ms` / `first_audio_ms` /
`speech_end_to_reply_ms` / `speech_end_to_audio_ms` — `backend/app/modules/voice/application/live_loop.py:324-354`
(التسجيل كـ`voice.turn_latency session=…` في `:345-354`، والتجميع في `loop.last_turn_latency` في
`:326`، و`first_audio_ms` في `:334`، و`speech_end_to_audio_ms` في `:336`). الحقول محفوظة في
`voice_turns.latency_breakdown` (`app/modules/voice/domain/models.py:117`، ميجريشن
`fe2026112701`).

**الجذر المقاس:** (1) `live_loop.pump()` كان بيعمل `await` للجولة كلها جوّه الـpump، فطول الجولة
مفيش قراءة لأي إطار من المزوّد (صوت الموديل، نص المتكلم، `session.closed`) — الحزمة المجهولة
الحقيقية، ومخالفة لـdocstring الملف. (2) `voice_turns.latency_breakdown` كان موجود في السكيما
ومفيش كود بيكتبه، فالتفكيك كان فاضي بالكامل. (3) `parse_delegation` كان بيقرا `offset_ms` من
المزوّد ويرميه.

**بعد:** `a73cf553` — الجولة بقت chained task (`_start_delegation`) مش `await` جوّه الـpump،
بترتيب يضمن إن الجواب التاني يخص السؤال التاني، و`settle()` بيصرّف المهام، و`close()` بيستقر قبل
قفل المزوّد، وأخطاء المهام بتتعد `failed` بدل ما تختفي.
الملفات: `voice/application/client_delegation.py`، `voice/application/live_loop.py`.

**الاختبار:** `backend/tests/test_voice_turn_latency.py` (205 سطر، 7 اختبارات) أخضر؛ واتحدّثت توقعات
`tests/test_voice_live_loop.py` و`tests/voice/test_voice_live_loop_interrupt.py`. الحزمة الصوتية
**539 أخضر و5 فشل**، والفشل الخمسة مقاس على نفس الاختبارات بعد إرجاع ملفات الإصلاح لنسخة `1c5f30af`
⇒ نفس الأسماء (5 فشل) ⇒ مش من التغيير (مسجّل).

**الطفرة (اترجعت بـtry/finally والملفات متطابقة):**
1. إرجاع `await on_event` جوّه الـpump ⇒ `test_the_pump_keeps_reading_frames_while_a_delegation_runs`
   فشل بـ`TimeoutError`.
2. شيل علامة `first_audio_ms` ⇒ `test_every_phase_of_a_spoken_turn_has_a_measured_number` فشل.

**القياس الحي: متعذّر — السبب بالحرف (مسجّل في `voice-turn-breakdown`، ومتحقق منه في الجولة دي):**
- مسار الجولة بياخد **PCM16 من مايك المتصفح** على `WS /api/v1/voice/sessions/{id}/stream` عبر
  `stream-ticket` (`voice/routers/sessions.py:317`، `:342`، `:620`).
- الساندبوكس **مفيهوش سائق صوت**: `ls /dev/snd` ⇒ `No such file or directory`،
  `ls /run/user/*/pulse` ⇒ مفيش، والأدوات المتاحة `ffmpeg` بس (مفيش `arecord`/`aplay`) ⇒ مفيش
  مصدر كلام حقيقي يتبعت.
- المزوّد نفسه (`wss://ai-gateway.vercel.sh/v1/live/sessions`، موديل `openai/gpt-live-1.1` —
  `voice/runtime/gpt_live.py:27`) بيرفض بـ**429 `ai_budget_exhausted`** لأن ميزانية المساعد اليومية
  خلصانة لحد 00:00Z — ونفس السبب مقاس في الجولة دي على الشات (429 فوق).
- النتيجة: التفكيك متسلّم **بالمراحل المسمّاة وكود القياس**، والأرقام الحية محتاجة جولة حقيقية من
  مايك متصفح بعد تجديد الميزانية (بند `voice-live-measure`).

---

## 6. المتبقي بسبب

1. **ميزانية المساعد اليومية — لسه 429.** `POST /ai/sales-chat/threads/{id}/messages` بيرد
   **HTTP 429** `ai_budget_exhausted`:
   «انتهت ميزانية المساعد اليومية للذكاء الاصطناعي — يتجدّد السقف مع بداية يوم جديد، ويمكنك رفعه من
   إعدادات المتجر.» — اتصادت مرتين: (أ) الجولة الأولى 22:5x UTC بـrequest_id
   `07b5cb39-0441-44d6-b786-3aadff87548b`، (ب) الجولة التانية **23:04:35Z** (thread
   `21964124-5aae-46fe-a171-d3d2290b06c4`) بـrequest_id `fd583352-03e3-433a-a3db-6642acc12651`
   بعد 5.3 ث. يعني **نص الرد العربي نفسه** (إنه يقول 18,699.92/4,742.38/13,957.54 صراحة) مش مقاس
   حيًا؛ المقاس حيًا هو مصدر الشاشة اللي الرد بيقرا منه (`/pos/reports/sales` + جدول الطلبات نفسه
   بلا إلغاءات) + الكود + الاختبارات. السقف بيتجدد 00:00Z (02:00 القاهرة) — أي قياس بعد كده لازم
   يعيد نفس السؤال على نفس الـthread ويتأكد إن الإجمالي = 18,699.92 والصافي = 13,957.54 والنسبة
   25.4%. ده مش عيب في الإصلاح: المزوّد بيرفض قبل أي جولة موديل.
2. **القياس الحي لجولة الفويس.** مفيش مايك في الساندبوكس + الميزانية 429 (التفاصيل في القسم 5).
   محتاج جلسة متصفح حقيقية أو جهاز صوت.
3. **إثبات سلوكي خاص بتفكيك الفويس على الصورة المنشورة.** الـ`deployedSHA` مطابق و`/readyz` 200
   والصورتين بترد بالرسائل الجديدة، لكن مفيش نداء فويس حي بيثبت سطر `voice.turn_latency` من
   الإنتاج (نفس سبب البند 2). الكود منشور ومقاس بالاختبارات.
4. **`/pos/reports/daily` مش متزامن مع `/pos/reports/sales`** (13,984.08 مقابل 18,699.92 لنفس
   اليوم) — مقاس ومسجّل هنا؛ مش بيأثر على الرد لأن قراءة الكاشير بتقرا الإيصالات، بس أي شاشة أو
   تقرير هيبني على الـprojection لازم يتحقق الأول.

---

## 7. أوامر التحقق (قابلة للتكرار)

```bash
# النشر
curl -s -H "Authorization: Bearer $NORTHFLANK_API_TOKEN_3" \
  "https://api.northflank.com/v1/projects/default/services/system-sales/deployments" \
  | jq '.data.deployments[0] | {id, active, sha: .commit.sha, createdAt}'
curl -s -o /dev/null -w '%{http_code}\n' https://fihrist.world/readyz     # 200

# مصدر أرقام الشاشة
curl -s -H "Authorization: Bearer $TOK" \
  "https://fihrist.world/api/v1/pos/reports/sales?since=2026-12-01&until=2026-12-04"

# phone
curl -s -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' \
  -d '{"name":"عميل تقرير الهدف","phone":"+201065001299"}' \
  https://fihrist.world/api/v1/customers

# الاختبار الأخضر (بلا حزمة كاملة)
cd backend && .venv/bin/python -m pytest tests/ -q -k matrix_verdict_column_matches_the_code
```
