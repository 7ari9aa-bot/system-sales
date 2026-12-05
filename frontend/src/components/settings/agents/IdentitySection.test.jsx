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

  it("says where language and dialect are set, with a link to the AI console (M6)", () => {
    const out = html();
    expect(out).toContain("اللغة واللهجة تُضبطان من وحدة تحكم الذكاء الاصطناعي");
    expect(out).toContain('href="/settings/ai"');
  });

  it("blocks an empty name with a message instead of silently restoring the old one (L3)", () => {
    const out = html({ agent: { ...agent, name: "" } });
    expect(out).toContain("الاسم مطلوب");
    expect(out).toContain("disabled");
  });
});
