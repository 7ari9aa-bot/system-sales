import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import activityLogColumns from "./activityLogColumns";
import { activityFromApi } from "@/cashier/api/activityAdapter";

// الخادم بيرجّع amount = null لوردية اتقفلت من غير عدّ نقدي (A-01). لو الخانة طبعتها
// «0.00 ج.م» يبقى الشاشة بتخترع مبلغًا صاحب المحل عمره ما كتبه.
const cell = (event) => {
  const row = activityFromApi(event);
  const column = activityLogColumns().find((c) => c.key === "amount");
  return renderToStaticMarkup(column.render(row));
};

const shift = (o = {}) => ({
  occurred_at: "2026-12-03T04:34:37Z",
  kind: "shift",
  ref_id: "s1",
  event_key: "shift:s1:close",
  doc: "إغلاق وردية",
  amount: null,
  actor_id: "u1",
  actor_name: "منى",
  detail: "closed variance=0",
  ...o,
});

describe("خانة القيمة في سجل العمليات", () => {
  it("بنتفقفل من غير عدّ نقدي بتتعرض «—» مش صفر", () => {
    const html = cell(shift());
    expect(html).toContain("—");
    expect(html).not.toContain("0.00");
  });

  it("البيع بيتعرض بالمبلغ اللي الخادم رجّعه", () => {
    const html = cell(shift({ kind: "sale", doc: "POS-2026-0020", amount: "134.99" }));
    expect(html).toContain("134.99");
    expect(html).not.toContain("—");
  });

  it("حركة المخزون بتفضل كمية قطع مش فلوس", () => {
    const html = cell(shift({ kind: "inventory", doc: "تيشيرت", amount: "3", detail: "sale / out" }));
    expect(html).toContain("3 قطعة");
    expect(html).not.toContain("ج.م");
  });
});
