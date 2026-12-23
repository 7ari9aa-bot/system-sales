// @vitest-environment jsdom
/** Stop-generation: while a turn streams, send becomes stop; pressing
 * it aborts the stream, shows the honest "stopped waiting" notice, and
 * never paints the abort as a send failure or hands the draft back. */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";

vi.mock("@/lib/api", () => ({
  getWorkspaceScope: () => ({}),
  apiUrl: (path) => `https://api.test${path}`,
  api: vi.fn(async (path, opts = {}) => {
    if (path === "/ai/sales-chat/threads" && opts.method === "POST") return { id: "t1" };
    return [];
  }),
}));

vi.mock("@/lib/salesChatStream", () => ({
  streamSalesChatMessage: vi.fn(
    ({ signal, onDelta }) =>
      new Promise((_resolve, reject) => {
        onDelta("جزء من الرد");
        signal.addEventListener("abort", () =>
          reject(Object.assign(new Error("aborted"), { name: "AbortError" })),
        );
      }),
  ),
}));

vi.mock("@/voice/VoiceProvider", () => ({
  useVoice: () => ({
    calling: false,
    transcript: [],
    interim: null,
    expanded: false,
    callThreadId: null,
    callError: null,
    toggleCall: () => {},
    interrupt: () => {},
    setChatHooks: () => {},
  }),
  useOptionalVoice: () => null,
}));

import SalesAssistant from "./SalesAssistant";

afterEach(cleanup);

describe("sales assistant stop-generation", () => {
  it("stop aborts the turn, shows the stopped notice, and re-enables sending", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <I18nProvider forceLang="ar">
        <QueryClientProvider client={client}>
          <MemoryRouter>
            <SalesAssistant />
          </MemoryRouter>
        </QueryClientProvider>
      </I18nProvider>,
    );
    const box = screen.getByTestId("assistant-composer-input");
    fireEvent.change(box, { target: { value: "كم مبيعات اليوم؟" } });
    fireEvent.click(screen.getByTestId("assistant-send"));

    const stop = await screen.findByTestId("assistant-stop");
    expect(stop.getAttribute("aria-label")).toBe("إيقاف توليد الرد");
    expect(screen.queryByTestId("assistant-send")).toBeNull();

    fireEvent.click(stop);

    const notice = await screen.findByTestId("assistant-stopped");
    expect(notice.textContent).toContain("توقّفت عن الانتظار");
    expect(screen.queryByTestId("assistant-send-error")).toBeNull();
    // The question was stored server-side: the draft does not come back.
    expect(screen.getByTestId("assistant-composer-input").value).toBe("");
    await waitFor(() => expect(screen.getByTestId("assistant-send")).toBeTruthy());
  });
});
