import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import { MemoryRouter } from "react-router-dom";
import BlockRenderer from "./BlockRenderer";

// Live 2026-12-09: «بعت بكام أمس؟» — four cards badged «اليوم», the
// fourth (net) stranded beside two empty columns of a fixed 3-column grid.
const yesterday = {
  window: "1d",
  period_start: "2026-12-08",
  period_end: "2026-12-08",
  period_reference_date: "2026-12-09",
};
const cards = [
  { type: "kpi", metric: "delivered_revenue", label: "", value: "560", unit: "EGP", ...yesterday },
  { type: "kpi", metric: "orders_placed", label: "", value: "2", unit: "count", ...yesterday },
  { type: "kpi", metric: "refund_amount", label: "", value: "110", unit: "EGP", ...yesterday },
  { type: "kpi", metric: "net_revenue", label: "", value: "450", unit: "EGP", ...yesterday },
];

const html = (blocks) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <BlockRenderer blocks={blocks} />
      </I18nProvider>
    </MemoryRouter>,
  );

describe("KPI card period badges and grid", () => {
  it("badges every card with the measured day, not today", () => {
    const out = html(cards);
    expect(out.match(/أمس · 8 ديسمبر/g)).toHaveLength(4);
    expect(out).not.toContain("اليوم");
  });

  it("lays four cards out with no empty columns beside the net card", () => {
    const out = html(cards);
    expect(out).toContain('data-testid="kpi-grid"');
    expect(out).toContain("sm:grid-cols-2");
    expect(out).toContain("xl:grid-cols-4");
    expect(out).not.toContain("xl:grid-cols-3");
  });

  it("cards link to the screen that owns the number, never dead buttons", () => {
    const out = html(cards);
    expect(out).toContain('href="/cashier/sales"');
    expect(out).toContain('href="/cashier/returns/log"');
    const stock = html([{ type: "kpi", metric: "product_available_total", label: "", value: "35", unit: "pieces" }]);
    expect(stock).toContain('href="/cashier/inventory"');
    expect(stock).toContain("المتاح من المنتج بالكامل");
  });

  it("lays three cards in one row of three and two in one row of two", () => {
    expect(html(cards.slice(0, 3))).toContain("sm:grid-cols-3");
    expect(html(cards.slice(0, 2))).toContain("sm:grid-cols-2");
    expect(html(cards.slice(0, 1))).toContain("grid-cols-1");
  });
});

describe("clarifying chips (Batch N)", () => {
  it("renders tappable chips, not the unknown-block notice", () => {
    const out = html([
      {
        type: "clarifying_chips",
        question: "تقصد أنهي واحد؟",
        chips: [
          { label: "تيشيرت أبيض", value: "أقصد تيشيرت أبيض" },
          { label: "تيشيرت أسود", value: "أقصد تيشيرت أسود" },
        ],
      },
    ]);
    expect(out).toContain("تقصد أنهي واحد؟");
    expect(out).toContain("تيشيرت أبيض");
    expect(out).toContain("تيشيرت أسود");
    expect(out).toContain("<button");
  });
});
