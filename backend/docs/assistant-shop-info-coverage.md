# تغطية معلومات المتجر في المساعد — جرد مقاس بالأداة والسطر

الملف ده بيجاوب سؤال واحد: **كل مجموعة بيانات في المتجر، المساعد بيوصلها بأداة قراءة ولا لأ؟**
كل صف مكتوب بدليل من الكود (ملف:سطر) وحالة: `مغطى` أو `ناقص`.

النمط المستخدم في الجرد مش من الرأي: أدوات قراءة قليلة وعالية القيمة بأسماء صريحة بدل أدوات
متعددة متداخلة، وتوصيف كل أداة يوصف اللي **مش** موجود فيها كمان (Anthropic، *Writing effective
tools for AI agents*، anthropic.com/research/writing-tools-for-agents)، ومحاور القياس/الأبعاد
تُعرَّف مرة واحدة في طبقة معنى بدل ما تتكرر في كل أداة (Cube، *What is a semantic layer*،
cube.dev/articles/what-is-a-semantic-layer). الصفوف اللي تحت بتتقاس على الأساس ده.

## الأدوات الموجودة

| الأداة | بتقرا إيه | الدليل |
|---|---|---|
| `si_metric` | 5 مقاييس قابلة للحساب: `collected_revenue`, `delivered_revenue`, `orders_placed`, `shipped_orders`, `refund_amount` | `app/modules/ai/agents/sales_intelligence/tools.py:122` |
| `si_shop` | 11 قراءة: `products`, `stock`, `inventory_health`, `cashier`, `order`, `customer`, `top_customers`, `settings`, `branches`, `refunds`, `drawer` | نفس الملف، `_SHOP_VIEWS` |
| `si_finance` | `profit`, `expenses`, `purchasing`, `suppliers` (بصلاحية `finance:read` أو `purchasing:read`) | سطر 724 |
| `si_activity` | حركة المحل بمرور الوقت (view + نافذة) | سطر 680 |
| `si_data_status` | وجود البيانات: مصدر، عدد، أول وآخر يوم — بلا أي مبلغ | `_DATA_SOURCES` سطر 846 |

## الجرد

| # | مجموعة البيانات | الأداة اللي بتقراها | الحالة |
|---|---|---|---|
| 1 | منتجات وأصناف (الأكثر مبيعًا) | `si_shop(view=products)` | مغطى |
| 2 | مقاسات وألوان (تركيبات المنتج) | `si_shop(view=stock)` بيرجّع صفوف التركيبات | مغطى جزئيًا: القراءة موجودة، والتقسيم بالمقاس/اللون في المبيعات مش موجود |
| 3 | مخزون ورصيد | `si_shop(view=stock)` + `inventory_health` | مغطى |
| 4 | رصيد لكل فرع/مخزن | `si_shop(view=branches)` بصلاحية `inventory:read` | مغطى (اتضاف): صف لكل مخزن بـon_hand/reserved/quarantined/available وإجمالي مقاس في الأداة — `tests/assistant/test_shop_branches_view.py` |
| 5 | مبيعات (فواتير) | `si_shop(view=cashier)` + `si_metric(orders_placed)` | مغطى |
| 6 | أصناف مبيعة | `si_shop(view=products)` و`view=order` | مغطى |
| 7 | مرتجعات | `si_shop(view=refunds)` بصلاحية `finance:read` + `si_metric(refund_amount)` | مغطى (اتضاف): سطر لكل مرتجع بالصنف والمبلغ والسبب والحالة، وتقسيم بالسبب والحالة، ونسبة إرجاع مقاسة على مبيعات نفس النافذة — `tests/assistant/test_shop_refunds_view.py` |
| 8 | زبائن وسجلاتهم | `si_shop(view=customer, top_customers)` | مغطى |
| 9 | ورديات وخزنة | `si_shop(view=cashier)` للورديات + `si_shop(view=drawer)` بصلاحية `finance:read` لعدّ الخزنة | مغطى (اتضاف): لكل وردية مقفولة المتوقع والمعدود والفرق والسبب وهل حد اعتمده، وإجمالي النواقص والزيادات منفصلين (مش صافي)، وتقسيم لكل كاشير ولكل طريقة دفع، والوردية اللي بلا عدّ بتتقال صريحة إن خزنتها مجهولة — `tests/assistant/test_shop_drawer_view.py`. الدفتر كان بيسجّل العدّ أصلًا (`pos_sessions.counted_cash/expected_cash/variance`) وكانت القراءة هي الناقصة، ووصف `cashier` اللي كان بيقول «مفيش عدّ ولا فرق» اتصلح |
| 10 | موردين وفواتير شراء | `si_finance(report=purchasing)` للفواتير + `si_finance(report=suppliers)` بصلاحية `purchasing:read` لسجل المورد | مغطى (اتضاف): اسم وشركة وجهة اتصال وتليفون ومدينة وحالة (نشط/متوقف)، والرصيد المستحق بنفس معادلة كشف المورد، وآخر شراء وعدد الأوامر المستلمة، وبحث بالاسم أو التليفون، وتنبيه لسجل بلا تليفون ولمورد متوقف عليه رصيد — `tests/assistant/test_suppliers_report.py` |
| 11 | إعدادات المحل وسياساته | `si_shop(view=settings)` بصلاحية `settings:read` | مغطى (اتضاف): قيمة كل مفتاح في ريجستري الإعدادات مع `is_default`، ومفاتيح SECRET متشالة والقيم الحساسة مقفولة على `settings:read_sensitive` — `tests/assistant/test_shop_settings_view.py` |
| 12 | فروع ومخازن | `si_shop(view=branches)` | مغطى (اتضاف، نفس بند 4) |

## اللي ناقص وترتيبه

1. ~~**إعدادات المحل وسياساته**~~ — اتقفل: `si_shop(view=settings)`.
2. ~~**فروع ومخازن + رصيد لكل فرع**~~ — اتقفل: `si_shop(view=branches)`، والفلتر بالفرع في قراءة المخزون لسه على مستوى المحل (الشاشة بس اللي فيها فلتر).
3. ~~**تفصيل المرتجعات**~~ — اتقفل: `si_shop(view=refunds)`.
4. ~~**سجل الموردين**~~ — اتقفل: `si_finance(report=suppliers)`.
5. ~~**عدّ الخزنة والفرق**~~ — اتقفل: `si_shop(view=drawer)`. الدفتر كان بيسجّل العدّ من زمان، الناقص كان القراءة. بكده كل بنود الجرد الخمسة مقفولة.

كل بند من دول بيتقفل بقراءة مضافة + اختبار على القاعدة الحقيقية يفشل قبل الإضافة وينجح بعدها.

## عيوب إنتاج اتكشفت واتصلحت وأنا بضيف القراءات

- **حارس خطوات التقدّم كان أحمر على main من ساعة ما اتضاف view الإعدادات.** `tests/test_chat_progress_steps.py`
  بيتأكد إن كل قراءة في مخطط الأداة ليها خطوة بالعربي، و`settings` و`branches` و`refunds` اتضافوا
  للأداة من غير خطوة، فالمالك كان بيشوف نقط بتحرك بس من غير جملة تقول بيعمل إيه. اتصلح: خطوة
  «بقرا إعدادات المحل» و«بشوف المرتجعات»، و`branches` على خطوة المخزون، و`suppliers` على خطوة
  المشتريات. الحارس كان أحمر قبل الإصلاح (اتأكدت بـgit stash) وأخضر بعده.
- **`available` في قراءة المخزون كان يطرح المحجوز وينسى المحتجز للفحص.** `inventory/models.py` بيقول
  القاعدة مرة واحدة: `available = on_hand - quarantined - reserved`، لأن الوحدات المحتجزَة موجودة
  فعليًا ومش قابلة للبيع. الاستعلام طبّق نصها، فأي فرع فيه بضاعة محتجزة كان بيقول عنها متاحة
  وكل إجابة «متاح كام؟» مبالغ فيها بعدد المحتجز. الاتنين (المخزون والفروع) بقوا على القاعدة،
  والطفرة (إرجاع الطرح القديم) بتسقّط اختبارين.
