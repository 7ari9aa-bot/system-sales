import { describe, expect, it } from "vitest";
import { createIntentStore, fingerprint } from "./intentStore";

const counter = () => {
  let n = 0;
  return () => ({ key: `pos-${String(++n).padStart(8, "0")}` });
};

describe("fingerprint", () => {
  it("ignores key order but sees every value", () => {
    expect(fingerprint({ a: 1, b: [1, 2] })).toBe(fingerprint({ b: [1, 2], a: 1 }));
    expect(fingerprint({ a: 1 })).not.toBe(fingerprint({ a: 2 }));
    expect(fingerprint({ a: [1, 2] })).not.toBe(fingerprint({ a: [2, 1] })); // line order matters
    expect(fingerprint({ a: "1" })).not.toBe(fingerprint({ a: 1 }));
  });
  it("handles null, undefined and nesting", () => {
    expect(fingerprint(null)).toBe("null");
    expect(fingerprint(undefined)).toBe("undefined");
    expect(fingerprint({ a: { b: { c: [{ d: 1 }] } } })).toBe(fingerprint({ a: { b: { c: [{ d: 1 }] } } }));
  });
});

describe("intent store", () => {
  it("the same content again reuses the key (a retry after a lost response must replay)", () => {
    const s = createIntentStore(counter());
    const a = s.take("create", { amount: "5.00" });
    expect(s.take("create", { amount: "5.00" })).toBe(a);
    expect(s.take("create", { amount: "5.00" })).toBe(a);
  });
  it("changed content gets a NEW key (the user fixed something: a new intention)", () => {
    const s = createIntentStore(counter());
    const a = s.take("create", { amount: "5.00" });
    const b = s.take("create", { amount: "6.00" });
    expect(b.key).not.toBe(a.key);
  });
  it("after fixing and failing again with the ORIGINAL content, it is a new intent too (no stale replay)", () => {
    const s = createIntentStore(counter());
    const a = s.take("create", { n: 1 });
    s.take("create", { n: 2 });
    expect(s.take("create", { n: 1 }).key).not.toBe(a.key);
  });
  it("a success forgets the key, so the next deliberate action starts fresh", () => {
    const s = createIntentStore(counter());
    const a = s.take("create", { n: 1 });
    s.done("create");
    expect(s.take("create", { n: 1 }).key).not.toBe(a.key);
    expect(s.size()).toBe(1);
  });
  it("slots are independent", () => {
    const s = createIntentStore(counter());
    const a = s.take("pay:1", { x: 1 });
    const b = s.take("pay:2", { x: 1 });
    expect(a.key).not.toBe(b.key);
    s.done("pay:1");
    expect(s.take("pay:2", { x: 1 })).toBe(b);
  });
  it("a call with no body (receive / cancel) still keeps one key per slot", () => {
    const s = createIntentStore(counter());
    const a = s.take("receive:1", undefined);
    expect(s.take("receive:1", undefined)).toBe(a);
  });
});

describe("intent store across a page reload", () => {
  const fakeStorage = () => {
    const map = new Map();
    return {
      get length() {
        return map.size;
      },
      key: (i) => [...map.keys()][i] ?? null,
      getItem: (k) => map.get(k) ?? null,
      setItem: (k, v) => map.set(k, String(v)),
      removeItem: (k) => map.delete(k),
    };
  };

  it("the same purchase re-sent after a reload reuses the key (no duplicate order)", () => {
    const storage = fakeStorage();
    const make = counter();
    const before = createIntentStore(make, storage);
    const a = before.take("create", { payload: { supplier_id: "s1", total: "100.00" } });
    // Reload: a brand-new store, same tab storage.
    const after = createIntentStore(make, storage);
    const b = after.take("create", { payload: { supplier_id: "s1", total: "100.00" } });
    expect(b.key).toBe(a.key);
  });

  it("changed content after a reload is a new intention, and the old key is gone", () => {
    const storage = fakeStorage();
    const make = counter();
    const before = createIntentStore(make, storage);
    const a = before.take("create", { n: 1 });
    const after = createIntentStore(make, storage);
    const b = after.take("create", { n: 2 });
    expect(b.key).not.toBe(a.key);
    // Going back to the original content must not resurrect the superseded key.
    expect(after.take("create", { n: 1 }).key).not.toBe(a.key);
  });

  it("a success forgets the persisted key too", () => {
    const storage = fakeStorage();
    const make = counter();
    const before = createIntentStore(make, storage);
    const a = before.take("create", { n: 1 });
    before.done("create");
    const after = createIntentStore(make, storage);
    expect(after.take("create", { n: 1 }).key).not.toBe(a.key);
  });
});
