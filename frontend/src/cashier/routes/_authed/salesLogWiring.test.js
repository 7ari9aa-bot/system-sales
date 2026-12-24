import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The sales log's "كل الورديات" view mixes rows from different shifts, so each row must name
// its own shift; the copy must not pretend the list belongs to one shift; and a void must say
// up front that it needs an open drawer instead of failing after confirm.

const salesSrc = readFileSync(new URL("./sales.index.jsx", import.meta.url), "utf8");
const actionsSrc = readFileSync(
  new URL("../../components/sales/InvoiceRowActions.jsx", import.meta.url),
  "utf8",
);

describe("the all-shifts sales log", () => {
  it("shows a shift column in the all-shifts view, from each row's own session", () => {
    expect(salesSrc).toContain('header: "الوردية"');
    expect(salesSrc).toContain("shiftById.get(inv.sessionId)");
    expect(salesSrc).toContain("allMode");
  });

  it("uses neutral copy for loading, errors and the no-shifts empty state", () => {
    expect(salesSrc).toContain('loadingLabel="جارٍ تحميل الفواتير…"');
    expect(salesSrc).toContain("تعذّر تحميل الفواتير");
    expect(salesSrc).not.toContain("جارٍ تحميل فواتير الوردية");
    expect(salesSrc).not.toContain("تعذّر تحميل فواتير هذه الوردية");
    expect(salesSrc).toContain('emptyTitle={shifts.length === 0 ? "لا توجد ورديات بعد"');
    expect(salesSrc).toContain("أول ما يتفتح يوم وتتباع أول فاتورة، هتظهر هنا.");
  });

  it("disables the pending-refunds panel while no shift is open", () => {
    expect(salesSrc).toContain("readOnly={!hasOpenSession}");
  });
});

describe("the void hint", () => {
  it("the log passes the reason and the row menu disables the void entry with it", () => {
    expect(salesSrc).toContain("voidUnavailableReason");
    expect(salesSrc).toContain("إلغاء الفاتورة يحتاج وردية مفتوحة");
    expect(actionsSrc).toContain("voidUnavailableReason");
    expect(actionsSrc).toContain("Boolean(voidUnavailableReason)");
  });
});
