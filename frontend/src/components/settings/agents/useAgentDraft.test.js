import { describe, expect, it } from "vitest";
import { createDraftStore } from "./useAgentDraft";

describe("createDraftStore — tab switches keep unsaved edits (H1)", () => {
  it("keeps one draft per agent and never resets it from the other agent's row", () => {
    const store = createDraftStore();
    const assistantRow = { name: "مساعد المتجر" };
    const replyRow = { name: "وكيل الرد" };
    // First visit seeds each draft from its own server row.
    expect(store.get("assistant", () => assistantRow.name)).toBe("مساعد المتجر");
    expect(store.get("reply", () => replyRow.name)).toBe("وكيل الرد");
    // The owner edits the assistant's name, switches to the reply tab, edits
    // there too, and switches back: both drafts are exactly what was typed.
    store.set("assistant", "مساعد المتجر الجديد");
    store.set("reply", "وكيل الرد الجديد");
    expect(store.get("assistant", () => assistantRow.name)).toBe("مساعد المتجر الجديد");
    expect(store.get("reply", () => replyRow.name)).toBe("وكيل الرد الجديد");
  });

  it("seeds a draft lazily and reports whether an agent already has one", () => {
    const store = createDraftStore();
    expect(store.has("assistant")).toBe(false);
    expect(store.get("assistant", () => "fresh")).toBe("fresh");
    expect(store.has("assistant")).toBe(true);
    // A later get with a different init never overwrites the stored draft.
    expect(store.get("assistant", () => "other")).toBe("fresh");
  });
});
