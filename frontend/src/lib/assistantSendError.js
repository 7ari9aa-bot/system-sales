/** اختيار نص فشل الإرسال حسب السبب الحقيقي، مش رسالة واحدة بتلوم شبكة المستخدم.
 *
 *  المعيار: Nielsen Norman، الheuristic التاسعة «Help users recognize, diagnose, and recover
 *  from errors» — «Error messages should be expressed in plain language (no error codes),
 *  precisely indicate the problem, and constructively suggest a solution.»
 *  (nngroup.com/articles/ten-usability-heuristics)
 *
 *  الواقع اللي الرسالة القديمة كانت بتخبّيه: الخادم بيرجّع 409 «assistant turn failed; retry is
 *  available» لما الدور نفسه يفشل (app/modules/ai/chat/turns.py) — يعني المشكلة عندنا، مش عند
 *  اتصال المستخدم. الرسالة هنا بتقول السبب الحقيقي وبتقول إن النص لسه محفوظ.
 */

/** مفتاح الترجمة المناسب للخطأ. دالة نقية: مدخلها الخطأ، مخرجها مفتاح. */
export function sendErrorMessageKey(error) {
  const status = Number(error?.status ?? 0);
  const code = error?.code ?? null;

  if (code === "timeout" || code === "network" || status === 0) return "salesAssistant.sendFailedNetwork";
  if (status === 409) return "salesAssistant.sendFailedTurn";
  if (status === 429) return "salesAssistant.sendFailedBudget";
  if (status === 401 || status === 403) return "salesAssistant.sendFailedPermission";
  if (status >= 500) return "salesAssistant.sendFailedServer";
  return "salesAssistant.sendFailed";
}
