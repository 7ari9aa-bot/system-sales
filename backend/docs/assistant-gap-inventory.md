# جرد ثغرات وفجوات المساعد — الطبقة الكاملة (باك إند + فرونت + مزوّد الصوت)

المستند ده هو أساس هدف `assistant-gap-audit`. كل بند فيه معرّف ثابت، خطورة، **دليل مقروء من الكود**
(ملف:سطر أو نتيجة grep مقاسة)، الأثر على صاحب المحل، والمعالجة. البنود المتقفلة من جولات سابقة
مسجّلة بكوميتها عشان مايتعادش شغلها.

## الطريقة: التصنيف مش من دماغي

| المصدر | اللي أخدته |
|---|---|
| OWASP GenAI — LLM01 Prompt Injection، LLM06 Excessive Agency، LLM02 Sensitive Information Disclosure، LLM10 Unbounded Consumption (genai.owasp.org/llm-top-10) | محاور الجرد: حقن من بيانات المحل، سلطة زايدة للأداة، تسريب بيانات، استهلاك بلا حد |
| NIST AI 600-1 — Generative AI Profile (nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf) | 12 خطر للـGenAI: confabulation، data privacy، information integrity، value chain — منها بند «الأرقام المخترعة» و«الردود اللي بتقول رقم غلط بثقة» |
| Anthropic — zero trust for AI agents / least privilege (permit.io/blog/zero-trust-for-ai-agents-anthropic-guide-highlights) | كل أداة تاخد أقل سلطة تكفي مهمتها، وكل قراءة تتحقق من جديد مش تثق في سياق سابق |
| Supabase / Postgres RLS (AWS SaaS Lens isolation patterns) | العزل قرار على مسار القراءة (فلتر أو RLS)، ومفتاح العزل لازم يكون موجود في الاستعلام نفسه |

## الحصيلة

| الخطورة | مفتوح | متقفل قبل كده | الإجمالي |
|---|---|---|---|
| P0 | **0** | 3 | 3 |
| P1 | **5** | 2 | 7 |
| P2 | **5** | 0 | 5 |
| **الإجمالي** | **10** | **5** | **15** |

## P0 — صفر مفتوح

| # | البند | الحالة | الدليل |
|---|---|---|---|
| P0-1 | بوابة `analytics:read` كانت غايبة عن مسارات الشات: `AnalyticsAICtx` كان فيه `Depends` مرتين على `Annotated` واحد وفاستابي بيحتفظ بواحد، فأي مستخدم مسجّل في محل باقته فيها AI كان يقدر يصرف من ميزانية الموديل بلا الصلاحية | **متقفل** `d70a2d3c` | `app/modules/ai/routers/_deps.py` — بوابة واحدة مدمجة، والاختبار بيسقّطها لو رجعت |
| P0-2 | `_si_metric` مكانش بيفحص صلاحية: مقاييس الفلوس (`delivered_revenue`, `collected_revenue`, `refund_amount`) كانت مقروءة بلا `finance:read` | **متقفل** `31c6819a` + `fe2026112710` | `app/modules/ai/agents/sales_intelligence/tools.py:145-170` |
| P0-3 | مسار بدء جلسة الفويس كان بيفحص `analytics:read` بس مش `CanUseAI`، فمحل بلا استحقاق AI كان بيستهلك ميزانية | **متقفل** | `app/modules/voice/routers/sessions.py` + `app/modules/ai/routers/_deps.py:require_ai_entitlement` |

## P1 — خمسة مفتوحة

### A-01 — قراءات المساعد كلها على مستوى الحساب: `workspace_id` مش موجود في أي استعلام تحليلات
- **الدليل (بالغياب، مقاس):** `grep -rc workspace_id app/modules/analytics/service.py` → **0**،
  و`grep -rn workspace_id app/modules/analytics/` → **صفر نتيجة** في الموديول كله.
- **الأثر:** محل عنده نشاطين (ملابس + توزيع) على نفس الحساب: تبديل النشاط في الواجهة **مش بيغيّر
  رقم واحد**. الصف `both-06` في مصفوفة السيناريوهات بيقيسها: مساحة إسكندرية نشطة والطلب بياخد
  **3.0** (إجمالي الحساب) بدل **1.0** (طلبات النشاط). ده تسريب أرقام بين أنشطة تحت نفس الحساب.
- **المعالجة:** `workspace_id` يتحط على مسار القراءة (فلتر في الاستعلام، مش في الطبقة اللي فوقه)،
  والصف يتحول من `xfail` لأخضر. محمي حاليًا بـ`xfail(strict=True)` في `tests/assistant/test_both_scenarios.py`.

### A-02 — `si_why` بيرجّع أصفار في كل الحقول رغم إن الحقائق نفسها صح
- **الدليل:** `app/modules/ai/agents/sales_intelligence/tools.py:638` (`_si_why`). القياس من جولة
  سابقة: تغيّر **0.00**، مساهمة الطلبات **0.00**، مساهمة متوسط الفاتورة **0.00** — والحقائق
  المحسوبة مباشرة بتطلع **2 أوراق و500 ج النهاردة مقابل 2 و1900 قبلها**، أي متوسط فاتورة **-1400**.
- **الأثر:** سؤال «المبيعات نزلت ليه؟» بيرد إن مفيش تغيير على نزول حقيقي. ده أخطر نوع عند
  NIST AI 600-1 (confabulation + information integrity): رقم مقاس بيتبني على صفر غلط.
- **المعالجة:** العرض بيقرا نفس الحقائق اللي بتتحسب (اختبار بيثبت الرقم -1400 من متوسط السلة لوحده).

### A-03 — 19 وحدة فويس مسجّلة dead: مبنية ومختبرة وصفر مستدعي
- **الدليل:** `tests/test_no_dead_modules.py:90-109` — `customer_context`, `hardening`,
  `inbound_calls`, `merchant_intelligence`, `omnichannel`, `turn_orchestrator`, `domain.calls`,
  `domain.channels`, `domain.contracts`, `domain.metrics`, `domain.recording`, `domain.resilience`,
  `domain.routing`, `runtime.livekit_sip`, `runtime.providers`, `runtime.recovery`,
  `security.channel_identity`, `security.data_egress`, `security.identity_verification`.
- **الأثر:** الكود بيقول إن عندنا توجيه مكالمات وOmnichannel وتسجيل وتسريب بيانات محكوم، ومفيش
  حاجة منه شغالة. أي مراجعة أو ميزة بتفترضه بتفترض حاجة مش موجودة، والحارس بيمرّها كـ«معلوم».
- **المعالجة:** لكل وحدة قرار واحد من اتنين: **تتوصل** (لو المساعد محتاجها فعلًا) أو **تتشال من
  السجل بقرار مكتوب** إنها قدرة مش مطلوبة لمحل ملابس (قاعدة المستخدم: ممنوع نبني قدرات مش محتاجة).
  ممنوع حذف الكود.

### A-04 — التقسيم بالمقاس أو اللون مستحيل، وهو أول سؤال في محل ملابس
- **الدليل:** `tools.py:3580` (`_split_table`) بيبني الجدول من `compiler._BREAKDOWN_STATEMENTS`،
  والمسارات الموجودة هي القناة والمنتج والمحافظة والناقل بس. المقاس واللون بيتقروا في المخزون
  (`si_shop view=stock`) مش في المبيعات.
- **الأثر:** «بعت كام مقاس M الشهر ده؟» مش سؤال بيتجاوب، وهو جوهر شغل الملابس.
- **المعالجة:** breakdown على `order_items.option_values` (مقاس/لون) في الـcompiler، مع اختبار
  على القاعدة إن مجموع الأجزاء = الإجمالي بالقرش.

### A-05 — أخطاء مبلوعة في مسار حل الموديل: `except Exception: pass`
- **الدليل:** `app/modules/ai/runtime.py:900` و`:1394` — الاتنين `except Exception: pass`، الأول
  حوالين `AgentRegistry.get_or_none` وحل الـalias، والتاني في حل البرومبت.
- **الأثر:** أي فشل في تسجيل الوكيل أو الـalias بيتحول بصمت لـ`"fast"` أو لبرومبت افتراضي، فالرد
  بيطلع بموديل أو تعليمات مش اللي اتقررت، ومفيش أثر في اللوج يفسّر ليه.
- **المعالجة:** `logger.warning` بسبب الفشل + الاسم المطلوب، والرجوع للافتراضي يفضل لكن **معلن**.

## P2 — خمسة مفتوحة

| # | البند | الدليل | الأثر | المعالجة |
|---|---|---|---|---|
| A-06 | `find_order` بيرجّع مطابقات فضفاضة مع الفاتورة المطلوبة (سؤال عن 1042 رجّع 4 صفوف) | `tools.py:2755` (`_si_find_order`) | وعد «الفاتورة دي وبس» مش متحقق، والمالك بيشوف فواتير مش بتاعته | مطابقة أولوية: رقم مطابق تمامًا → تليفون → اسم، والأول بس مع `alternatives` |
| A-07 | `WebSocketDisconnect` مبلوع بلا أثر في `voice/routers/sessions.py:726` | نفس السطر | قطع اتصال مش بيتسجل، فمش عارفين مكالمة قاطعت ولا قفلت عادي | تسجيل السبب (`media_lost` مقابل `ended`) — موجود في مسار تاني، يوحّد |
| A-08 | `net_sales` بيشاور على `net_revenue` المشتق | `semantic_type` للمقياس | قراءة صوتية واحدة لصافي المبيعات مش ممكنة (بيحتاج قراءتين) | مقياس مستقل `net_sales = sales - returns` |
| A-09 | ألوان شاشة الفويس مخترعة في الكود بدل `theme.css` | `frontend/src/voice/VoiceScreen.jsx:202` — `bg-[linear-gradient(180deg,#0e1b1a_0%,#0b1514_45%,#081211_100%)]` | مخالف لقاعدة المستخدم الصريحة (ألوان من theme.css بعد تحويل oklch)، والدرجة البنية الدافية القديمة رجعت | تحويل قيم oklch من `theme.css` لـhex مرة واحدة ووضعها كـtokens |
| A-10 | `merchant_intelligence` (303 سطر) و`domain.recording` مبنية بلا مستدعي، فقرار «نسجل المكالمة ولا لأ» مش موجود في الإنتاج | جزء من A-03 (نفس السجل) | قرار خصوصية بيتقال إنه متخذ ومفيش كود بياخده | قرار مكتوب: تتشال من السجل لأنها قدرة مش مطلوبة، أو تتوصل بقرار صاحب المحل |

## اللي اتأكدت منه ومش ثغرة (مسجّل عشان مايتفتحش تاني)

- **بوابات المسارات:** كل مسار في `app/modules/ai/routers/sales.py` عليه `AnalyticsCtx` أو
  `AnalyticsAICtx` (السطور 54، 95، 128، 170، 182، 200، 208، 213، 223، 229، 267، 306)، والفويس
  عليه البوابة نفسها.
- **الصلاحية لكل قراءة في `si_shop`:** كل view ليه صلاحيته في `_SHOP_VIEWS` (`tools.py:769-790`)،
  والفلوس على `finance:read`، والإعدادات على `settings:read` مع فصل `settings:read_sensitive`.
- **سقف مدة المكالمة موجود:** `app/modules/voice/application/limits.py:29` — `MAX_CALL_DURATION =
  timedelta(hours=1)`، ومربوط بالـlease في `session_manager.py:370`.
- **قفل الدور الواحد:** القفل الاستشاري على الـthread موجود في مسار الإرسال (اتأكد باختبار
  `test_ai_chat_sequence_contention.py` بأسلوب «طرف يمسك القفل ويثبت إن التاني معلّق»).
