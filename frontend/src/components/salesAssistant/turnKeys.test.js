import { describe, expect, it } from "vitest";
import { createTurnKeys } from "./turnKeys";

describe("createTurnKeys", () => {
  it("gives a retried question the same key", () => {
    // مفتاح جديد مع كل محاولة = السيرفر يحسب turn تاني ويتخصم مرتين.
    const keys = createTurnKeys();
    const first = keys.keyFor({ threadId: "t1", content: "مبيعات النهاردة" });
    const retry = keys.keyFor({ threadId: "t1", content: "مبيعات النهاردة" });

    expect(retry).toBe(first);
  });

  it("gives a new key after the answer arrived", () => {
    const keys = createTurnKeys();
    const first = keys.keyFor({ threadId: "t1", content: "مبيعات النهاردة" });
    keys.release({ threadId: "t1", content: "مبيعات النهاردة" });

    // نفس السؤال بعد ما اترد عليه سؤال جديد فعلاً
    expect(keys.keyFor({ threadId: "t1", content: "مبيعات النهاردة" })).not.toBe(first);
    expect(keys.size).toBe(1);
  });

  it("keeps threads and questions apart", () => {
    const keys = createTurnKeys();
    const a = keys.keyFor({ threadId: "t1", content: "س" });
    const b = keys.keyFor({ threadId: "t2", content: "س" });
    const c = keys.keyFor({ threadId: "t1", content: "ص" });

    expect(new Set([a, b, c]).size).toBe(3);
  });

  it("works for a question asked before the thread exists", () => {
    const keys = createTurnKeys();
    const first = keys.keyFor({ threadId: null, content: "ابدأ" });

    expect(first.startsWith("new:")).toBe(true);
    expect(keys.keyFor({ threadId: null, content: "ابدأ" })).toBe(first);
  });

  it("releases a new-thread key after it moves to the created thread", () => {
    const keys = createTurnKeys();
    const first = keys.keyFor({ threadId: null, content: "ابدأ" });
    keys.move({ fromThreadId: null, toThreadId: "t9", content: "ابدأ" });
    keys.release({ threadId: "t9", content: "ابدأ" });
    expect(keys.size).toBe(0);
    expect(keys.keyFor({ threadId: null, content: "ابدأ" })).not.toBe(first);
  });
});
