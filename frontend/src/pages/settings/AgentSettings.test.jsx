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
import { AuthProvider } from "@/lib/AuthContext";
import { SettingsSaveFeedbackProvider } from "@/components/settings/redesign/SettingsSaveFeedback";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async () => []),
  apiUrl: (path) => `https://api.test${path}`,
  getTokens: () => null,
}));

import AgentSettings, { AGENT_PAGES } from "./AgentSettings";

describe("Agent Settings page", () => {
  it("hub renders its function cards immediately, without a duplicate sub-nav", () => {
    const out = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AgentSettings />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(out).toContain('data-testid="agent-settings"');
    expect(out).toContain('data-testid="agent-hub-assistant"');
    expect(out).toContain('data-testid="agent-hub-recording"');
    expect(out).not.toContain('data-testid="settings-subnav"');
    expect(out).not.toContain("جارٍ تحميل الوكلاء…");
  });

  it("each agent and tenant function has its own page, linked by the sub-nav", () => {
    expect(AGENT_PAGES.map((item) => item.to)).toEqual([
      "/settings/agents",
      "/settings/agents/assistant",
      "/settings/agents/reply",
      "/settings/agents/language",
      "/settings/agents/knowledge",
      "/settings/agents/recording",
      "/settings/agents/console",
      "/settings/agents/advanced",
      "/settings/agents/shared",
    ]);
    const out = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AgentSettings page="reply" />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(out).toContain('data-page="reply"');
    expect(out).toContain('data-testid="settings-subnav"');
    expect(out).toContain('href="/settings/agents/assistant"');
    expect(out).toContain('aria-current="page"');
  });

  it("tenant-wide function pages do not wait for the agents list", () => {
    const out = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <AuthProvider>
            <SettingsSaveFeedbackProvider>
              <AgentSettings page="language" />
            </SettingsSaveFeedbackProvider>
          </AuthProvider>
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(out).toContain('data-page="language"');
    expect(out).not.toContain("جارٍ تحميل الوكلاء…");
  });
});
