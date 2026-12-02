import { describe, expect, it } from "vitest";
import {
  MOVEMENTS_PAGE,
  fetchAllMovements,
  movementsFromApi,
  movementsQuery,
  reasonLabel,
} from "./movementsAdapter";

const row = (over = {}) => ({
  id: "m", variant_id: "v1", warehouse_id: "w1", direction: "in", quantity: 5, reason: "purchase",
  reference_type: null, reference_id: null, balance_after: 5, created_at: "2026-10-21T02:00:00+00:00", ...over,
});

describe("movementsFromApi", () => {
  it("shows who made a movement, and null (never a guess) when nobody was recorded", () => {
    const [named, anonymous] = movementsFromApi([
      row({ id: "2", actor_user_id: "u1", actor_name: "منى" }),
      row({ id: "1", actor_user_id: null, actor_name: null }),
    ]);
    expect(named.staff).toBe("منى");
    expect(anonymous.staff).toBeNull();
  });

  it("treats a removed user (id kept, no name) as unknown, not blank text", () => {
    const [m] = movementsFromApi([row({ actor_user_id: "gone", actor_name: "" })]);
    expect(m.staff).toBeNull();
  });

  it("signs in and out", () => {
    const [out, inn] = movementsFromApi([row({ id: "2", direction: "out", quantity: 2, reason: "sale", balance_after: 3 }), row({ id: "1" })]);
    expect(out).toMatchObject({ delta: -2, qtyIn: 0, qtyOut: 2, balance: 3 });
    expect(inn).toMatchObject({ delta: 5, qtyIn: 5, qtyOut: 0 });
  });

  it("a reservation row is availability only: no stock moved and no balance shown", () => {
    const [h] = movementsFromApi([row({ direction: "hold", reason: "reservation", quantity: 3, balance_after: 9 })]);
    expect(h).toMatchObject({ availabilityOnly: true, delta: 0, qtyIn: 0, qtyOut: 0, balance: null });
  });

  it("a stocktake adjust is the NEW COUNT; its effect is the change from the previous balance", () => {
    const rows = [
      row({ id: "3", direction: "adjust", quantity: 7, reason: "adjustment", balance_after: 7 }),
      row({ id: "2", direction: "out", quantity: 2, reason: "sale", balance_after: 10 }),
      row({ id: "1", direction: "in", quantity: 12, balance_after: 12 }),
    ];
    const adj = movementsFromApi(rows)[0];
    expect(adj).toMatchObject({ isCount: true, counted: 7, delta: -3, qtyOut: 3, balance: 7 });
  });

  it("an adjust that raises the stock shows as incoming", () => {
    const rows = [row({ id: "2", direction: "adjust", quantity: 20, reason: "adjustment", balance_after: 20 }), row({ id: "1", balance_after: 5 })];
    expect(movementsFromApi(rows)[0]).toMatchObject({ delta: 15, qtyIn: 15 });
  });

  it("an adjust whose previous row is outside the loaded window is unknown, never guessed", () => {
    const [a] = movementsFromApi([row({ direction: "adjust", quantity: 7, reason: "adjustment", balance_after: 7 })]);
    expect(a.delta).toBeNull();
    expect(a.qtyIn).toBe(0);
    expect(a.qtyOut).toBe(0);
  });

  it("reservation rows in between do not become the 'previous balance' of an adjust", () => {
    const rows = [
      row({ id: "3", direction: "adjust", quantity: 4, reason: "adjustment", balance_after: 4 }),
      row({ id: "2", direction: "hold", reason: "reservation", quantity: 1, balance_after: 99 }),
      row({ id: "1", balance_after: 10 }),
    ];
    expect(movementsFromApi(rows)[0].delta).toBe(-6);
  });

  it("keeps different stock positions apart", () => {
    const rows = [
      row({ id: "3", direction: "adjust", quantity: 4, reason: "adjustment", balance_after: 4, warehouse_id: "w1" }),
      row({ id: "2", balance_after: 100, warehouse_id: "w2" }),
      row({ id: "1", balance_after: 10, warehouse_id: "w1" }),
    ];
    expect(movementsFromApi(rows)[0].delta).toBe(-6);
  });

  it("is empty for nothing", () => {
    expect(movementsFromApi(undefined)).toEqual([]);
  });
});

describe("labels and query", () => {
  it("labels known reasons and passes an unknown one through", () => {
    expect(reasonLabel("sale")).toBe("بيع");
    expect(reasonLabel("weird")).toBe("weird");
  });
  it("sends only a known reason and a bounded limit", () => {
    const q = new URLSearchParams(movementsQuery({ variantId: "v1", reason: "nope", limit: 99999 }));
    expect(q.get("variant_id")).toBe("v1");
    expect(q.has("reason")).toBe(false);
    expect(q.get("limit")).toBe("500");
  });
  it("sends offset only when there is one, so page one stays the plain query", () => {
    expect(new URLSearchParams(movementsQuery({})).has("offset")).toBe(false);
    expect(new URLSearchParams(movementsQuery({ offset: 0 })).has("offset")).toBe(false);
    expect(new URLSearchParams(movementsQuery({ offset: 500 })).get("offset")).toBe("500");
  });
  it("scopes the ledger to the branch the grid is filtered to", () => {
    const q = new URLSearchParams(movementsQuery({ variantId: "v1", warehouseId: "w2" }));
    expect(q.get("warehouse_id")).toBe("w2");
    expect(q.get("variant_id")).toBe("v1");
  });
  it("leaves the branch out when the whole shop is shown", () => {
    expect(new URLSearchParams(movementsQuery({ variantId: "v1" })).has("warehouse_id")).toBe(false);
    expect(new URLSearchParams(movementsQuery({ warehouseId: "" })).has("warehouse_id")).toBe(false);
  });
});

describe("fetchAllMovements — the whole ledger, not the newest window", () => {
  const row = (n) => ({ id: `m${n}`, variant_id: "v1", reason: "sale" });

  it("walks every page and stops at the first short one", async () => {
    const full = Array.from({ length: MOVEMENTS_PAGE }, (_, i) => row(i));
    const pages = [full, [row(9001), row(9002)]];
    const seen = [];
    const all = await fetchAllMovements(async (query) => {
      seen.push(new URLSearchParams(query).get("offset"));
      return pages[seen.length - 1];
    });
    // Both pages are kept, in order: the tail is not dropped for being short.
    expect(all).toHaveLength(MOVEMENTS_PAGE + 2);
    expect(all[all.length - 1].id).toBe("m9002");
    // First page carries no offset, the second asks for the second window.
    expect(seen).toEqual([null, String(MOVEMENTS_PAGE)]);
  });

  it("stops on an empty page instead of asking forever", async () => {
    let calls = 0;
    const all = await fetchAllMovements(async () => {
      calls += 1;
      return [];
    });
    expect(all).toEqual([]);
    expect(calls).toBe(1);
  });

  it("carries the reason into every page, so pages are windows of the same filter", async () => {
    const reasons = [];
    await fetchAllMovements(
      async (query) => {
        reasons.push(new URLSearchParams(query).get("reason"));
        return [];
      },
      { reason: "sale" },
    );
    expect(reasons).toEqual(["sale"]);
  });

  it("refuses to loop past the page ceiling and says so", async () => {
    await expect(
      fetchAllMovements(async () => Array.from({ length: MOVEMENTS_PAGE }, (_, i) => row(i))),
    ).rejects.toThrow(/لا ينتهي/);
  });

  it("treats a non-array answer as the end, not as rows", async () => {
    const all = await fetchAllMovements(async () => null);
    expect(all).toEqual([]);
  });
});

import { describeMovements as _describe, movementTotals as _totals } from "./movementsAdapter";

describe("describeMovements / movementTotals", () => {
  const rows = [
    { id: "1", variantId: "v1", availabilityOnly: false, qtyIn: 5, qtyOut: 0, docId: "d1", docType: "purchase" },
    { id: "2", variantId: "v1", availabilityOnly: true, qtyIn: 0, qtyOut: 0, docId: "r1", docType: "reservation" },
    { id: "3", variantId: "gone", availabilityOnly: false, qtyIn: 0, qtyOut: 2, docId: "d1", docType: "sale" },
    { id: "4", variantId: "v1", availabilityOnly: false, qtyIn: 0, qtyOut: 1, docId: null, docType: null },
  ];
  const variants = new Map([["v1", { productName: "قميص", color: "أسود", size: "M", sku: "SH-1" }]]);
  const out = _describe(rows, variants);

  it("drops availability-only rows and names the variant", () => {
    expect(out.map((m) => m.id)).toEqual(["1", "3", "4"]);
    expect(out[0]).toMatchObject({ productName: "قميص", color: "أسود", size: "M", sku: "SH-1" });
  });
  it("keeps a movement whose variant left the stock list", () => {
    expect(out[1].productName).toBe("منتج غير معروض");
    expect(out[1].sku).toBe("");
  });
  it("shows a dash when there is no source document", () => {
    expect(out[2].doc).toBe("—");
  });
  it("totals in/out and counts distinct documents once", () => {
    expect(_totals(out)).toEqual({ in: 5, out: 3, docs: 1 });
  });
});
