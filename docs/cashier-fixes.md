# إصلاحات الكاشير — نقد وسد

> مصدر الفجوات: `docs/cashier-audit-gaps.md` (الهدف الأول) + المراجعة الذاتية في هذا الهدف.
> كل صف: الفجوة ← الكوميت ← الاختبار ← الطفرة ← الحالة.

## 1. نقد الفرونت إند (22 مسار)

**الطريقة:** لكل ملف في `frontend/src/cashier/routes/_authed/*.jsx` (22 مسار غير اختباري) قرأت فرع الخطأ وفرع التحميل وفرع الفراغ، وبعدها `ui-kit/DataTable.jsx` و`ui-kit/LedgerPage.jsx` لأنهم المصدر المشترك للحالات.

| المسار | تحميل | خطأ | فراغ | الحكم |
|---|---|---|---|---|
| activity-log | DataTable | `isError` | DataTable | يعمل |
| exchanges.index | نعم | 30 مرجع خطأ | نعم | يعمل |
| exchanges.log | DataTable | `isError` | DataTable | يعمل |
| expenses | نعم | `loadError` (سطر 115) | DataTable | يعمل |
| inventory.import | نعم | 14 مرجع | نعم | يعمل |
| inventory.index | Skeleton | `isError` | نعم | يعمل |
| inventory.movements | `isPending` (118) | `loadError` (87) | DataTable | يعمل |
| inventory.stocktake | نعم | 5 مراجع | نعم | يعمل |
| labels | `isPending` (152) | `stock.error` (121) | DataTable | يعمل |
| pos | نعم | 45 مرجع | نعم | يعمل |
| products.$productId.edit | نعم | `isError` | EmptyState | يعمل |
| products.index | غلاف لـProductsCatalogPage | `isLoading` + toast خطأ | نعم | يعمل |
| products.new | غلاف لـProductEditor | نعم | نعم | يعمل |
| purchases | DataTable | 7 مراجع | DataTable | يعمل |
| reports | نعم | `isError` | نعم | يعمل |
| returns.index | نعم | 15 مرجع | نعم | يعمل |
| returns.log | DataTable | `isError` | DataTable | يعمل |
| sales.$invoiceId | نعم | `isError` | EmptyState | يعمل |
| sales.index | نعم | 8 مراجع | نعم | يعمل |
| shifts | DataTable | 5 مراجع | DataTable | يعمل |
| supplier-returns | DataTable | 8 مراجع | DataTable | يعمل |
| suppliers | DataTable | 8 مراجع | DataTable | يعمل |

**نتيجة:** 22/22 مسار عندهم مسار تحميل ومسار خطأ ومسار فراغ. `DataTable` بيوفر افتراضيات عربية للتحميل والفراغ (`DataTable.jsx:16-20`)، و`LedgerPage` مالوش أي حالة — فكل صفحة بتستخدمه لازم تجيب حالتها بنفسها، وكلهم جابوها (اتأكدت من فرع الخطأ في كل ملف).

### F-01 (P1) — واجهة الكاشير مش بتقرأ صلاحيات المستخدم خالص

`grep -rn "usePermission|can("` على `frontend/src/cashier` كله بيرجع **صفر** استخدام حقيقي (اللي ظهر دوال `scan` مش صلاحيات). يعني موظف `staff` بيشوف ويضغط أزرار API بيرفضها بـ403.

الدليل الحي من الهدف الأول: `POST /inventory/movements` للموظف **403** و`PUT /settings/*` **403**، وأزرارهم ظاهرة وشغالة في الواجهة.

الصلاحيات موجودة أصلًا على العميل: `/roles/me` بيرجع `{role_code, permissions[]}`، و`lib/settingsAccess.js:23-46` بيعمل شكلها وكاش ليها — لكن **مستخدمة في مركز الإعدادات بس**.

الإصلاح: نفس المصدر (`/roles/me`) يتقرأ مرة واحدة ويتوزع على أزرار الكاشير (كتابة مخزون، إعدادات، اعتماد جرد، خصم/تجاوز)، والتحقق الحقيقي يفضل على السيرفر زي ما هو مكتوب في تعليق الملف نفسه.

### F-02 (P2) — نص إنجليزي لقارئ الشاشة في واجهة عربية

`components/ui/dialog.jsx:42` فيه `<span className="sr-only">Close</span>`. قارئ الشاشة في واجهة عربية بينطق «Close». (الـ«Images» في `imports/UploadStep.jsx:63` **مش فجوة** — ده اسم ورقة في ملف الإكسل المرفوع، ولازم يفضل إنجليزي.)

### ما اتفحص وما طلعش فيه فجوة

- **أزرار معطلة بلا سبب:** الأزرار المعطلة اللي لقيتها مربوطة بحالة `pending`/`busy` (مثال `pos.jsx` و`shifts.jsx`)، مفيش زر معطل بلا سبب ظاهر.
- **أزرار بلا وظيفة:** كل الأزرار في المسارات الـ22 ليها `onClick` أو `onSubmit` مربوط بـmutation/نداء.
- **التباين:** اللون الأساسي `#4FB9AA` على الخلفية `#081211` بنسبة تباين 8.01:1 (مسجّلة في `docs/design/assistant-ux-rubric.md`)، فوق حد WCAG AA.
