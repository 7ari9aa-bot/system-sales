import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "@/lib/i18n";
import BehaviourSection from "./BehaviourSection";

const assistant = {
  id: "a1",
  kind: "sales_intelligence",
  name: "مساعد المتجر",
  version: 3,
  autonomy: { refund: "confirm", order_change: "confirm", discount: "confirm", address_change: "confirm" },
  handoff_rules: "",
};
const reply = { ...assistant, id: "a2", kind: "customer", name: "وكيل الرد" };

const html = (props = {}) =>
  renderToStaticMarkup(
    <I18nProvider forceLang="ar">
      <BehaviourSection agent={assistant} canSave onSave={vi.fn()} {...props} />
    </I18nProvider>,
  );

describe("behaviour section", () => {
  it("hides the money-autonomy controls on the store-assistant tab and says why (H5)", () => {
    const out = html();
    expect(out).toContain("تخص وكيل الرد فقط");
    expect(out).not.toContain('id="agent-autonomy-refund"');
    expect(out).not.toContain("ينفّذ مباشرة");
    // Handoff rules still apply to the assistant.
    expect(out).toContain('id="agent-handoff"');
  });

  it("shows the autonomy selects on the reply-agent tab (H5)", () => {
    const out = html({ agent: reply });
    expect(out).toContain('id="agent-autonomy-refund"');
    expect(out).toContain('id="agent-autonomy-discount"');
    expect(out).toContain("يسأل أولاً (تأكيد)");
    expect(out).toContain("ينفّذ مباشرة");
  });

  it("links each label to its field (M5)", () => {
    const out = html({ agent: reply });
    expect(out).toContain('for="agent-autonomy-refund"');
    expect(out).toContain('for="agent-handoff"');
    expect(out).toContain('id="agent-handoff"');
  });

  it("caps the handoff rules at 5000 chars with a live counter (N2)", () => {
    const out = html({ agent: { ...assistant, handoff_rules: "x".repeat(4990) } });
    expect(out).toContain('maxLength="5000"');
    expect(out).toContain("متبقٍ 10 حرفاً");
  });
});
