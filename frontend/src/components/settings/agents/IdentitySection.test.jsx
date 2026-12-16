import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import IdentitySection from "./IdentitySection";

const agent = { id: "a1", kind: "sales_intelligence", name: "مساعد المتجر", version: 3 };

const html = (props = {}) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider forceLang="ar">
        <IdentitySection agent={agent} canSave onSave={vi.fn()} {...props} />
      </I18nProvider>
    </MemoryRouter>,
  );

describe("identity section", () => {
  it("links the name label to its field (M5)", () => {
    const out = html();
    expect(out).toContain('for="agent-name"');
    expect(out).toContain('id="agent-name"');
  });

  it("points at the dialect section on this page (settings v2)", () => {
    const out = html();
    expect(out).toContain("اللهجة إعداد للمتجر بأكمله");
    expect(out).toContain('href="#agent-dialect"');
  });

  it("blocks an empty name with a message instead of silently restoring the old one (L3)", () => {
    const out = html({ agent: { ...agent, name: "" } });
    expect(out).toContain("الاسم مطلوب");
    expect(out).not.toContain(">حفظ<");
  });

  it("shows the translated kind label while the name is still the English registry default", () => {
    // UX pass 2026-12-06, bug 3: a fresh tenant's agent is seeded as
    // "Sales Intelligence Agent" and the Arabic UI showed it untranslated.
    const out = html({ agent: { ...agent, name: "Sales Intelligence Agent" } });
    expect(out).toContain('value="مساعد المتجر"');
    expect(out).not.toContain("Sales Intelligence Agent");
  });

  it("shows the reply agent's translated label for its registry default", () => {
    const out = html({
      agent: { id: "a2", kind: "customer", name: "Customer Service Agent", version: 1 },
    });
    expect(out).toContain('value="وكيل الرد"');
    expect(out).not.toContain("Customer Service Agent");
  });

  it("keeps a name the owner chose, translated or not", () => {
    const out = html({ agent: { ...agent, name: "My Assistant" } });
    expect(out).toContain('value="My Assistant"');
  });
});
