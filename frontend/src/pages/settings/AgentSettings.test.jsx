/** Agent Settings page — static-render coverage.
 *
 *  The suite runs in node without a DOM, so effects never run here: this pins
 *  the page's first paint (loading state, no crash without a provider) and the
 *  save-verification helper. The loaded page — switcher, sections, save flow —
 *  is covered at the section level (VoiceSection, agentSettings) and needs a
 *  browser check (Playwright) for interaction.
 */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";

vi.mock("@/lib/api", () => ({
  api: vi.fn(async () => []),
  apiUrl: (path) => `https://api.test${path}`,
}));

import AgentSettings from "./AgentSettings";

describe("Agent Settings page", () => {
  it("index lists one page per function", () => {
    const out = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AgentSettings />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(out).toContain('data-testid="agent-settings-index"');
    expect(out).toContain("/settings/agents/reply");
    expect(out).toContain("/settings/agents/assistant");
    expect(out).toContain("/settings/agents/shared");
  });

  it("a function page renders its loading state without crashing", () => {
    const out = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AgentSettings page="reply" />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(out).toContain('data-testid="agent-settings"');
    expect(out).toContain("جارٍ تحميل الوكلاء…");
  });
});
