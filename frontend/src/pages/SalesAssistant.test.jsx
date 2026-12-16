/** M8: the assistant page links to Agent Settings — one tap, no URL to memorise.
 *
 *  Static render only (node, no DOM): the page's queries return empty lists
 *  and the voice is idle, which is enough to pin the sidebar link. The live
 *  call and the chat itself are covered at the component level.
 */
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async () => []),
  apiUrl: (path) => `https://api.test${path}`,
}));

vi.mock("@/voice/VoiceProvider", () => ({
  useVoice: () => ({
    calling: false,
    callState: "idle",
    callError: null,
    transcript: [],
    interim: null,
    interrupted: false,
    expanded: false,
    muted: false,
    toggleMute: () => {},
    inactivePrompt: false,
    clearInactivePrompt: () => {},
    liveSince: null,
    callThreadId: null,
    micPrompt: false,
    micError: "",
    meter: null,
    toggleCall: () => {},
    endCall: () => {},
    interrupt: () => {},
    resumeMic: async () => false,
    setChatHooks: () => {},
  }),
  useOptionalVoice: () => null,
}));

import SalesAssistant from "./SalesAssistant";

describe("sales assistant page — agent settings link (M8)", () => {
  it("links the sidebar to /settings/agents in the owner's words", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const out = renderToStaticMarkup(
      <I18nProvider forceLang="ar">
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <SalesAssistant />
          </MemoryRouter>
        </QueryClientProvider>
      </I18nProvider>,
    );
    expect(out).toContain('data-testid="assistant-agent-settings-link"');
    expect(out).toContain('href="/settings/agents"');
    expect(out).toContain("إعدادات الوكيل");
  });
});
