// Deep marketing chat surface: structured context, decision/confirmation
// cards, provenance/status cards. Source assertions in the house style of
// marketing-ux-pass.test.jsx (the page itself needs the API to render).
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./BrandMarketing.jsx", import.meta.url), "utf8");

describe("brand marketing deep chat", () => {
  it("sends screen + selected element context with every chat turn", () => {
    expect(src).toContain("context: { screen: tab, selected }");
    expect(src).toContain("اتكلم عن البوست ده");
    expect(src).toContain("selected_kind");
  });

  it("decisions and confirmations execute only from cards", () => {
    expect(src).toContain('card.kind === "decision"');
    expect(src).toContain('card.kind === "confirmation"');
    expect(src).toContain("/marketing/control/confirm");
    expect(src).toContain("confirmation_token");
    expect(src).toContain("الموافقة من كارت القرار بس");
  });

  it("renders provenance, status, clarification and navigation cards", () => {
    for (const kind of ["provenance", "status", "performance", "clarification", "navigation"]) {
      expect(src).toContain(`card.kind === "${kind}"`);
    }
    expect(src).toContain("الخلفية مولّدة بالذكاء الاصطناعي");
    expect(src).toContain("unknown_note");
  });

  it("quick actions are structured intents, Arabic-first, touch-sized", () => {
    for (const intent of ["view_status", "view_performance", "explain_provenance",
                          "request_post", "request_campaign", "request_week"]) {
      expect(src).toContain(intent);
    }
    expect(src).toContain("min-h-12");
    expect(src).toContain('aria-live="polite"');
    expect(src).not.toContain("��");
  });
});
