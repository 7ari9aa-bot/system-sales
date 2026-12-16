/** قاعدة رد فعل زرار المقاطعة: الضغطة بتتعلّم، والمساعد لما يتكلم تاني بتتشال. */
import { describe, expect, it } from "vitest";

import {
  INTERRUPT_EVENTS,
  afterInterrupt,
  interruptEventForLine,
} from "./interruptFeedback";

describe("afterInterrupt", () => {
  it("الضغط على المقاطعة بيعلّم الشاشة إن المساعد سكت", () => {
    expect(afterInterrupt(false, INTERRUPT_EVENTS.INTERRUPT)).toBe(true);
    expect(afterInterrupt(true, INTERRUPT_EVENTS.INTERRUPT)).toBe(true);
  });

  it("كلام المساعد من جديد معناه إن الصوت رجع فالعلامة بتتشال", () => {
    expect(afterInterrupt(true, INTERRUPT_EVENTS.ASSISTANT_LINE)).toBe(false);
  });

  it("كلام المتصل ما بيغيّرش العلامة: هو اللي سكّت المساعد ولسه بيتكلم", () => {
    expect(afterInterrupt(true, "user_line")).toBe(true);
    expect(afterInterrupt(false, "user_line")).toBe(false);
  });

  it("مكالمة جديدة أو انتهاء مكالمة بيصفّر العلامة", () => {
    expect(afterInterrupt(true, INTERRUPT_EVENTS.CALL_START)).toBe(false);
    expect(afterInterrupt(true, INTERRUPT_EVENTS.CALL_END)).toBe(false);
  });

  it("حدث غير معروف بيسيب الحالة زي ما هي", () => {
    expect(afterInterrupt(true, "something_else")).toBe(true);
    expect(afterInterrupt(false, "something_else")).toBe(false);
  });
});

describe("interruptEventForLine", () => {
  it("سطر المساعد هو الحدث اللي بيشيل العلامة، وسطر المتصل مش هو", () => {
    expect(interruptEventForLine({ role: "assistant", text: "أيوه" })).toBe(
      INTERRUPT_EVENTS.ASSISTANT_LINE
    );
    expect(interruptEventForLine({ role: "user", text: "لحظة" })).toBe("user_line");
    expect(interruptEventForLine(null)).toBe("user_line");
  });
});
