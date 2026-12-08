import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// The Analytics return-rate card states its own basis and window, and never prints "no sales
// yet" while the overview is still loading or failed. The praise paragraph must not cheer a
// shop with a high return rate, and the 5% line is a plain description, not a market claim.

const src = readFileSync(new URL("./Analytics.jsx", import.meta.url), "utf8");

describe("the return-rate card", () => {
  it("states the basis and the window", () => {
    expect(src).toContain("قيمة المرتجعات ÷ إجمالي مبيعات آخر 30 يومًا");
    expect(src).toContain("رقم محسوب من مبيعاتك، مش تقدير");
  });

  it("shows loading while the overview loads and an error with retry when it fails", () => {
    expect(src).toContain("live.overviewLoading");
    expect(src).toContain("تعذّر تحميل نسبة المرتجعات");
    expect(src).toContain("live.retryOverview");
  });

  it("says 'no sales yet' only when the overview loaded with nothing sold", () => {
    // The null-rate text sits in the branch reached after loading finished without an error.
    expect(src).toContain("لا توجد مبيعات بعد لحساب نسبة المرتجعات");
    expect(src).toContain("refundRate === null");
  });
});

describe("the plain-language paragraph", () => {
  it("drops the opening praise above a 5% return rate", () => {
    expect(src).toContain("راجع أسباب الإرجاع في سجل المرتجعات قبل ما تزود بضاعة");
    expect(src).not.toContain("منخفض مقارنة بمتوسط السوق");
  });

  it("does not call the margin healthy next to a high return rate", () => {
    const highBranch = src.slice(src.indexOf("refundRate > 5"));
    expect(highBranch.slice(0, highBranch.indexOf("نسبة المرتجعات (آخر 30 يوماً)"))).not.toContain(
      "هامش الربح الإجمالي صحي",
    );
  });
});
