/** اختيار نص فشل الإرسال حسب السبب الحقيقي، مش رسالة واحدة بتلوم شبكة المستخدم.
 *
 *  المعيار: Nielsen Norman، الheuristic التاسعة «Help users recognize, diagnose, and recover
 *  from errors» — «Error messages should be expressed in plain language (no error codes),
 *  precisely indicate the problem, and constructively suggest a solution.»
 *  (nngroup.com/articles/ten-usability-heuristics)
 *
 *  و«Error-Message Guidelines» بتاعتهم: «Take a positive tone and don't blame the user…
 *  the system must gracefully adapt and not shift blame» و«Preserve the user's input».
 *  (nngroup.com/articles/error-message-guidelines)
 *
 *  الواقع اللي الرسالة القديمة كانت بتخبّيه: الخادم بيرجّع 409 «assistant turn failed; retry is
 *  available» لما الدور نفسه يفشل (app/modules/ai/chat/turns.py) — يعني المشكلة عندنا، مش عند
 *  اتصال المستخدم. الرسالة هنا بتقول السبب الحقيقي وبتقول إن النص لسه محفوظ.
 *
 *  ولو مفيش رد أصلاً ومفيش سبب معروف، بنقول «فشل» بلا تخمين: إحنا مش عارفين إن الشبكة هي السبب.
 */

/** مفتاح الترجمة المناسب للخطأ. دالة نقية: مدخلها الخطأ، مخرجها مفتاح. */
export function sendErrorMessageKey(error) {
  const code = error?.code ?? null;
  // الكودين دول بس هما اللي بيثبتوا إن مفيش رد خالص (fetchWithTimeout في api.js).
  if (code === "timeout" || code === "network") return "salesAssistant.sendFailedNetwork";

  const status = Number(error?.status);
  if (!Number.isFinite(status) || status <= 0) return "salesAssistant.sendFailed";

  if (status === 409) return "salesAssistant.sendFailedTurn";
  if (status === 429) return "salesAssistant.sendFailedBudget";
  if (status === 401 || status === 403) return "salesAssistant.sendFailedPermission";
  if (status >= 500) return "salesAssistant.sendFailedServer";
  return "salesAssistant.sendFailed";
}
