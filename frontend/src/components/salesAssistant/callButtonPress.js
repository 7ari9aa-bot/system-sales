/** اللي زرار المكالمة بيعمله في كل حالة، من غير React — عشان يتست لوحده.
 *
 *  الشاشة فيها إرشاد «اسمح للمايك» وبيعتمد إن الشاشة مفتوحة. الضغطة التانية على الزرار
 *  وهي شغالة كانت بتقفل الشاشة، فالإرشاد يختفي قبل ما المتصل يشوفه أو يدوس عليه: زر
 *  موجود في الكود ومستحيل الوصول له. القاعدة هنا: طالما المايك مستني إذن، الضغطة بترجّعه.
 */
export const PRESS = Object.freeze({
  OPEN: "open-screen",
  CLOSE: "close-screen",
  RESUME_MIC: "resume-mic",
});

export function callButtonAction({ calling, micPrompt }) {
  if (!calling) return PRESS.OPEN;
  // المايك معلّق من المتصفح: الضغطة هي الإذن اللي الإرشاد بيطلبه.
  if (micPrompt) return PRESS.RESUME_MIC;
  return PRESS.CLOSE;
}
