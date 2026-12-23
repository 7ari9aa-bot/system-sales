// @vitest-environment jsdom
/** Stop-generation in the marketing chat: send becomes stop while a
 * turn runs; pressing it aborts the request, marks the bubble
 * "stopped waiting" (not failed), shows no error banner, and the
 * composer can send again. */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import BrandMarketingChat from "./BrandMarketingChat";

afterEach(cleanup);

describe("brand marketing chat stop-generation", () => {
  it("stop aborts the turn and re-enables the composer", async () => {
    const client = {
      listThreads: vi.fn(async () => ({ threads: [], brainConfigured: true, mode: "on" })),
      listMessages: vi.fn(async () => ({ messages: [], hasMore: false })),
      createThread: vi.fn(async () => ({ id: "t1", title: null, status: "active" })),
      sendMessage: vi.fn(
        (_threadId, { signal }) =>
          new Promise((_resolve, reject) => {
            signal.addEventListener("abort", () =>
              reject(Object.assign(new Error("aborted"), { name: "AbortError" })),
            );
          }),
      ),
    };
    render(<BrandMarketingChat mode="on" client={client} />);
    const box = await screen.findByTestId("bm-composer-input");
    await waitFor(() => expect(box.disabled).toBe(false));
    fireEvent.change(box, { target: { value: "جهز منشور للجواكت" } });
    fireEvent.click(screen.getByTestId("bm-composer-send"));

    const stop = await screen.findByTestId("bm-composer-stop");
    expect(stop.getAttribute("aria-label")).toBe("إيقاف توليد الرد");
    expect(screen.queryByTestId("bm-composer-send")).toBeNull();

    fireEvent.click(stop);

    const stopped = await screen.findByTestId("bm-message-stopped");
    expect(stopped.textContent).toContain("توقّفت عن الانتظار");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("bm-message-retry")).toBeNull();
    await waitFor(() => expect(screen.getByTestId("bm-composer-send")).toBeTruthy());
    expect(client.sendMessage.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
  });
});
