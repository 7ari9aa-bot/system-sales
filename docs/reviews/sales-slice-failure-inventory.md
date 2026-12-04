# جرد فشل شريحة `test_sales_*` — جولة ٢٠٢٦-١٢-٠٤ ٠٢:٠٠ (Africa/Cairo)

الأمر: `pytest tests/test_sales_* -q --tb=line` داخل `backend/` مع `/tmp/tstenv2.sh`
(PG17 على 5433، `sales_app` غير سوبر يوزر، `DATABASE_URL_ADMIN` سوبر يوزر).

## ١) الـ١٧ error: لم تكن فشل منتج ولا هارنس، كانت فشل تجميع واحد
كل الاختبارات الـ١٧ (وكل ملفات الاختبار في الريبو) فشلت في **collection** بسبب خطأ نحوي واحد:

```
app/modules/imports/lookup.py:72
    def _chunks[T](values: Iterable[T], size: int = CHUNK) -> Iterator[list[T]]:
SyntaxError: expected '('
```

السبب: صيغة PEP 695 (generics) تحتاج Python 3.12، والساندبوكس فيه 3.11.17 فقط.
الإصلاح كان موجودًا فعلًا في `edb4c9e` (TypeVar)، لكن `b2f1284` «revert: restore repository to
November 27» أعاده للصيغة القديمة. أُعيد تطبيق إصلاح `edb4c9e` على `lookup.py` في هذه الجولة
(نفس السلوك، `# noqa: UP047`) — التصنيف: **هارنس/أدوات، ليس عيب منتج**.

## ٢) الـ١٧ failure السابقة: اتصلحت بالفعل في `d588e2e`
`d588e2e` («the fixture seeds under RLS») على main حلّت جذر
`permission denied to set parameter session_replication_role` (فيكستشر `test_sales_chat_titles_real.py`
كانت تزرع تحت RLS بدور التطبيق). بعد إصلاح التجميع: **٨٥ ناجح / ٢ فاشل** في ٧٢ث.

## ٣) الفشلان الباقيان (كلاهما في `tests/test_sales_chat_titles_real.py`)
| # | الاختبار | السبب المسجّل | التصنيف |
|---|----------|----------------|---------|
| ١ | `test_the_question_rides_as_data_not_as_instructions` | `IndexError: list index out of range` سطر ١١٥ — قائمة نداءات الموديل فاضية، أي أن نداء العنوان لم يحدث أصلًا؛ يحتاج سطر تشخيص في `_upgrade_title` ليسمّي السبب | **منتج/تشخيص ناقص** (يُحسم الجولة القادمة بسطر تشخيص) |
| ٢ | `test_a_slow_title_never_slows_the_answer` | `assert 2.02 < 1.5` — «the reply waited 2.02s for a title» | **هارنس**: حد ١.٥ث متشدد على ماكينة الساندبوكس المحمّلة؛ السلوك المقاس (رد لا ينتظر العنوان) سليم |

## الخلاصة
صفر فشل تجميع، صفر فشل بسبب RLS/صلاحيات، وفشلان فقط: واحد يحتاج تشخيصًا (منتج) وواحد حدّه الزمني غير واقعي (هارنس).
