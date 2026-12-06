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

describe("createDraftStore — dirty tracking (N1)", () => {
  it("is clean on seed, dirty on edit, clean again after a save", () => {
    const store = createDraftStore();
    expect(store.get("assistant", () => "مساعد المتجر")).toBe("مساعد المتجر");
    expect(store.isDirty("assistant")).toBe(false);
    store.set("assistant", "مساعد المتجر الجديد");
    expect(store.isDirty("assistant")).toBe(true);
    store.markSaved("assistant");
    expect(store.isDirty("assistant")).toBe(false);
  });

  it("is clean again when the edit is undone back to the seeded value", () => {
    const store = createDraftStore();
    store.get("assistant", () => "x");
    store.set("assistant", "y");
    expect(store.isDirty("assistant")).toBe(true);
    store.set("assistant", "x");
    expect(store.isDirty("assistant")).toBe(false);
  });

  it("compares objects by value, not by reference", () => {
    const store = createDraftStore();
    store.get("assistant", () => ({ tone_preset: "friendly", nickname: "" }));
    store.set("assistant", { tone_preset: "friendly", nickname: "" });
    expect(store.isDirty("assistant")).toBe(false);
    store.set("assistant", { tone_preset: "friendly", nickname: "بوب" });
    expect(store.isDirty("assistant")).toBe(true);
  });

  it("keeps dirtiness per agent: one agent's edit does not dirty the other", () => {
    const store = createDraftStore();
    store.get("assistant", () => "a");
    store.get("reply", () => "b");
    store.set("assistant", "a2");
    expect(store.isDirty("assistant")).toBe(true);
    expect(store.isDirty("reply")).toBe(false);
    expect(store.isDirty("missing")).toBe(false);
  });
});
