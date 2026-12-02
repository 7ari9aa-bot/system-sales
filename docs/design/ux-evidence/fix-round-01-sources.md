# مصادر إصلاح الجولة 01 — P0-1 (رسالة فشل الإرسال)

**الهدف:** `assistant-ux-eval` / المهمة `ux-fix-p0-p1`
**التاريخ:** 2026-12-02
**العيب اللي بيتصلح:** `docs/design/assistant-ux-report.md` → P0-1: الإرسال بيفشل (409 من الخادم) والواجهة بتقول «Check your connection and try again» — رسالة بتوجّه المستخدم يشخّص شبكته على خطأ من عندنا، وبالإنجليزي في واجهة عربية.

## البحث قبل التعديل: 6 مصادر واخدت منها إيه

| # | المصدر | النص المقتبس | اللي طُبِّق في الكود |
|---|---|---|---|
| 1 | Nielsen Norman — 10 Usability Heuristics, #9 «Help Users Recognize, Diagnose, and Recover from Errors» (nngroup.com/articles/ten-usability-heuristics) | «Error messages should be expressed in plain language (no error codes), precisely indicate the problem, and constructively suggest a solution.» | الرسالة مفيش فيها كود HTTP، وبتقول السبب (الرد فشل عندنا / مفيش اتصال / حد الاستخدام / صلاحية / خطأ سيرفر) وبعدها خطوة واحدة واضحة. |
| 2 | NN/G — Error-Message Guidelines, Tim Neusesser & Evan Sunwall, 14 مايو 2023 (nngroup.com/articles/error-message-guidelines) | «Take a positive tone and don't blame the user… the system must gracefully adapt and not shift blame» + «Concisely and precisely describe the issue. Generic messages such as *An error occurred* lack context.» + «Preserve the user's input.» | اتشال اللوم الصريح للشبكة؛ كل سبب ليه نصه؛ والنص بيفضل في الخانة (الكود بيرجّعه في `setDrafts`). |
| 3 | Apple Human Interface Guidelines — Alerts (developer.apple.com/design/human-interface-guidelines/alerts) | «In all alert copy, be direct, and use a neutral, approachable tone… avoid being oblique or accusatory, or masking the severity of the issue.» + «Avoid writing a title that doesn't convey useful information — like “Error” or “Error 329347 occurred”». | نبرة محايدة بلا اتهام، ومفيش «خطأ» مجرّدة: كل نص بيقول اللي حصل. |
| 4 | Material Design 3 — Dialogs guidelines (m3.material.io/components/dialogs/guidelines) | «Error messages should clearly but briefly explain the source of the error and how to fix it.» | سطر واحد قصير تحت الكومبوزر، فيه المصدر + الحل، مش فقرة. |
| 5 | WebAIM — Usable and Accessible Form Validation and Error Recovery (webaim.org/techniques/formvalidation) — تنفيذ WCAG 3.3.1 Error Identification و3.3.3 Error Suggestion | «The error message should clearly describe the errors presented and how to fix them. For example, “Course number is not valid” is not as helpful as “Course number must be a 3 digit number”.» | الرسالة بتقول الإجراء المطلوب («دوس إرسال تاني» / «جرّب لما الشبكة ترجع» / «كلّم صاحب المحل») مش بس إن فيه مشكلة. |
| 6 | Intercom — Manage Fin AI Agent's escalation guidance and rules (intercom.com/help/en/articles/12396892) | «Fin posts a brief handoff message (e.g. “Let me connect you with a teammate”) before routing» و«when it can't find an answer: Fin then adds a single escalation button after its reply» | مبدأ إن المساعد مايسيبش المستخدم في طريق مسدود: كل حالة فشل ليها خطوة تالية واحدة، ومفيش حالة بتخلص بـ«حاول تاني» بلا سبب. |

## اللي اتغيّر في الكود

الرسالة نفسها دخلت main في الكوميت `329a38fd`:

- `frontend/src/lib/assistantSendError.js`: دالة نقية `sendErrorMessageKey(error)` بتحوّل الخطأ لمفتاح ترجمة حسب السبب الحقيقي: `network/timeout` → مشكلة اتصال، `409` → الدور فشل عندنا، `429` → حد الاستخدام، `401/403` → صلاحية، `5xx` → خطأ سيرفر، وأي حاجة تانية (بما فيها خطأ مجهول بلا `status`) → النص العام بلا تخمين.
- `frontend/src/pages/SalesAssistant.jsx`: `sendError` بقى بيحمل الخطأ نفسه بدل `true`، والكومبوزر بياخد النص المترجم حسب السبب.
- `frontend/src/lib/i18n/ar.js` + `en.js`: خمس رسائل جديدة بالعربي والإنجليزي بنفس المعنى.

## اللي اتصلح في الجولة دي: اختبار كان بيثبّت الغلط

الكوميت `329a38fd` ساب `assistantSendError.test.js` بيتوقّع إن خطأ مجهول (`undefined`) يتحوّل لنص «مفيش اتصال بالسيرفر»، بينما الدالة نفسها بترجّع النص العام. يعني **main كان أحمر**: الاختبار بيثبّت نفس العيب اللي بنصلحه (اتهام الشبكة بلا دليل).

- اتأكد الفشل بتشغيل نسخة الاختبار الموجودة على main: `1 failed | 3 passed` — `expected 'salesAssistant.sendFailed' to be 'salesAssistant.sendFailedNetwork'`.
- الاختبار اتصلح: بقى فيه حالة صريحة «does not guess 'network' when there is no known cause» (`undefined`، `null`، `status: 0` بلا كود)، وحالة إن `status` ممكن توصل كنص من بروكسي.

## اللي لسه مفتوح في P0-1 (مش مغلوق بده)

1. **السبب نفسه:** الخادم بيرجّع 409 على الدور (`app/modules/ai/chat/turns.py`). الرسالة بقت صادقة، لكن الدور لسه بيفشل.
2. **إعادة المحاولة:** زرار `Retry` في فقاعة `run_failed` لسه محتاج يتأكد إنه بيستخدم نفس `idempotency_key` بدل ما يفتح دور جديد.
3. **التحقق البصري:** لسه محتاج صورة قبل/بعد من الجلسة الحقيقية (المهمة `ux-reverify`).

## التحقق المنفَّذ في الجولة دي

```
npx vitest run src/lib/assistantSendError.test.js   → 6 passed
npx eslint src/lib/assistantSendError.js src/lib/assistantSendError.test.js src/pages/SalesAssistant.jsx → بلا أخطاء
```
