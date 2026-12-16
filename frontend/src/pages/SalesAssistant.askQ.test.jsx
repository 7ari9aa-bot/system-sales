// @vitest-environment jsdom
/** «اسأل عن هذا الرقم» hand-off: /sales-assistant?q=<question> prefills the composer
 *  (never auto-sends), clears the param so a refresh does not re-ask, and
 *  works when q arrives while the page is already mounted. */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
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

afterEach(cleanup);

function Probe() {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <span data-testid="probe-search">{location.search}</span>
      <button
        type="button"
        data-testid="probe-ask-again"
        onClick={() => navigate("/sales-assistant?q=" + encodeURIComponent("طب والمرتجعات؟"))}
      >
        ask again
      </button>
    </>
  );
}

function renderPage(entry) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <I18nProvider forceLang="ar">
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[entry]}>
          <SalesAssistant />
          <Probe />
        </MemoryRouter>
      </QueryClientProvider>
    </I18nProvider>,
  );
}

describe("assistant ?q= hand-off", () => {
  it("prefills + focuses on mount, clears q, and does not send", async () => {
    const q = "ليه صافي مبيعاتي نزل في آخر ٣٠ يوم؟";
    renderPage(`/sales-assistant?q=${encodeURIComponent(q)}`);
    const input = await screen.findByTestId("assistant-composer-input");
    await waitFor(() => expect(input.value).toBe(q));
    await waitFor(() => expect(screen.getByTestId("probe-search").textContent).toBe(""));
    expect(document.activeElement).toBe(input);
    // Prefill only: no outgoing turn was created.
    expect(screen.queryByTestId("user-message")).toBeNull();
    expect(screen.getByTestId("assistant-empty")).toBeTruthy();
  });

  it("consumes a q that arrives while already mounted", async () => {
    renderPage("/sales-assistant");
    const input = await screen.findByTestId("assistant-composer-input");
    expect(input.value).toBe("");
    fireEvent.click(screen.getByTestId("probe-ask-again"));
    await waitFor(() => expect(input.value).toBe("طب والمرتجعات؟"));
    await waitFor(() => expect(screen.getByTestId("probe-search").textContent).toBe(""));
  });

  it("no q, no prefill (refresh after consume does not re-ask)", async () => {
    renderPage("/sales-assistant");
    const input = await screen.findByTestId("assistant-composer-input");
    expect(input.value).toBe("");
  });
});
