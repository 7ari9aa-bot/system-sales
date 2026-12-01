/** رد فعل زرار المقاطعة على شاشة المكالمة.
 *
 *  الزرار كان بيبعت `interrupt` وخلاص: الشاشة ما بتقولش للمتصل إن المساعد سكت، فمش
 *  عارف إذا الضغطة وصلت ولا محتاج يدوس تاني. والقاعدة نفسها محتاجة تتصفّر في اللحظة
 *  الصح — لما المساعد يبدأ يتكلم من جديد أو مكالمة تانية تبدأ — عشان العلامة ما تلزقش
 *  على مكالمة مش بتاعتها.
 *
 *  الدالة نقية وبلا React عشان القاعدة تتست لوحدها والكومبوزر يستخدمها زي ما هي.
 */
export const INTERRUPT_EVENTS = {
  INTERRUPT: "interrupt",
  ASSISTANT_LINE: "assistant_line",
  CALL_START: "call_start",
  CALL_END: "call_end",
};

/** الحالة الجديدة لعلامة "تم إسكات المساعد".
 *
 *  - الضغط على المقاطعة بيعلّمها.
 *  - كلام المساعد من جديد معناه إن الصوت رجع، فالعلامة بتتشال.
 *  - كلام المتصل ما بيغيّرهاش: هو بيسكت المساعد ولسه بيتكلم.
 *  - بداية أو نهاية مكالمة بتصفّرها.
 */
export function afterInterrupt(current = false, event) {
  if (event === INTERRUPT_EVENTS.INTERRUPT) return true;
  if (
    event === INTERRUPT_EVENTS.ASSISTANT_LINE ||
    event === INTERRUPT_EVENTS.CALL_START ||
    event === INTERRUPT_EVENTS.CALL_END
  ) {
    return false;
  }
  return Boolean(current);
}

/** الحدث اللي سطر جديد في الترانسكريبت يمثّله للعلامة. */
export function interruptEventForLine(line) {
  return line?.role === "assistant"
    ? INTERRUPT_EVENTS.ASSISTANT_LINE
    : "user_line";
}
