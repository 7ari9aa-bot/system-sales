import { describe, expect, it } from "vitest";

import { sendErrorMessageKey } from "./assistantSendError";

/** المعيار: NN/G heuristic #9 — الرسالة تقول المشكلة بالظبط بلغة عادية وتقترح حل،
 *  فممنوع رسالة واحدة بتلوم شبكة المستخدم على خطأ سيرفر. */
describe("sendErrorMessageKey", () => {
  it("blames the server, not the user's connection, when the turn failed with 409", () => {
    const key = sendErrorMessageKey({ status: 409, code: "conflict", message: "assistant turn failed; retry is available" });
    expect(key).toBe("salesAssistant.sendFailedTurn");
    expect(key).not.toBe("salesAssistant.sendFailedNetwork");
  });

  it("uses the network wording only when the request really got no response", () => {
    expect(sendErrorMessageKey({ status: 0, code: "network" })).toBe("salesAssistant.sendFailedNetwork");
    expect(sendErrorMessageKey({ status: 0, code: "timeout" })).toBe("salesAssistant.sendFailedNetwork");
  });

  it("does not guess 'network' when there is no known cause", () => {
    // undefined أو status 0 بلا كود = إحنا مش عارفين، فنقول فشل بلا اتهام للشبكة.
    expect(sendErrorMessageKey(undefined)).toBe("salesAssistant.sendFailed");
    expect(sendErrorMessageKey(null)).toBe("salesAssistant.sendFailed");
    expect(sendErrorMessageKey({ status: 0 })).toBe("salesAssistant.sendFailed");
  });

  it("separates budget, permission and server failures", () => {
    expect(sendErrorMessageKey({ status: 429 })).toBe("salesAssistant.sendFailedBudget");
    expect(sendErrorMessageKey({ status: 403 })).toBe("salesAssistant.sendFailedPermission");
    expect(sendErrorMessageKey({ status: 401 })).toBe("salesAssistant.sendFailedPermission");
    expect(sendErrorMessageKey({ status: 500 })).toBe("salesAssistant.sendFailedServer");
    expect(sendErrorMessageKey({ status: 502 })).toBe("salesAssistant.sendFailedServer");
  });

  it("falls back to the plain wording for anything it does not recognise", () => {
    expect(sendErrorMessageKey({ status: 422 })).toBe("salesAssistant.sendFailed");
  });

  it("accepts a status that arrives as a string, the way a proxy may send it", () => {
    expect(sendErrorMessageKey({ status: "409" })).toBe("salesAssistant.sendFailedTurn");
  });
});
