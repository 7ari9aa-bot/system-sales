// @vitest-environment jsdom
/** G9 — Transcript retention block on /settings/agents.
 *
 *  Drives the REAL block through the settings API (mocked at the fetch edge only):
 *  the retention window must clamp to what the server accepts, save must send
 *  only the changed keys to /settings/bulk, and the block must say plainly
 *  that web calls are never audio-recorded.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import RecordingSection, { coerceRetentionDays } from "./RecordingSection";

vi.setConfig({ testTimeout: 60000 });

const calls = vi.hoisted(() => ({ bulk: [] }));

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async (path, opts) => {
    if (path.startsWith("/settings/definitions")) {
      return [
        {
          key: "voice.transcript_retention_days",
          domain: "voice",
          type: "number",
          default: 30,
          min_value: 0,
          max_value: 365,
          apply_mode: "validated",
        },
      ];
    }
    if (path.startsWith("/settings/effective")) {
      return {
        "voice.transcript_retention_days": { value: 30 },
      };
    }
    if (path.startsWith("/settings/change-requests")) return [];
    if (path === "/settings/bulk") {
      calls.bulk.push(opts?.body);
      return {};
    }
    throw new Error(`unexpected api call: ${path}`);
  }),
  apiUrl: (path) => `https://api.test${path}`,
}));

afterEach(() => {
  cleanup();
  calls.bulk.length = 0;
});

const renderBlock = () =>
  render(
    <I18nProvider forceLang="ar">
      <RecordingSection onDirtyChange={vi.fn()} />
    </I18nProvider>,
  );

describe("retention window (G9) — clamped to what the server accepts", () => {
  it("loads the stored window and says web calls are never audio-recorded", async () => {
    renderBlock();
    expect(await screen.findByTestId("agent-recording")).toBeTruthy();
    expect(screen.getByLabelText("مدة الاحتفاظ بنصوص المكالمات الصوتية").value).toBe("30");
    expect(screen.getByText(/مكالمات الويب الصوتية لا تُسجَّل صوتياً أبداً/).textContent).toContain("مكالمات الويب");
  });

  it("clamps above the max and below the min, and treats empty as keep-forever", () => {
    expect(coerceRetentionDays(400)).toBe(365);
    expect(coerceRetentionDays(365)).toBe(365);
    expect(coerceRetentionDays(30)).toBe(30);
    expect(coerceRetentionDays(-5)).toBe(0);
    expect(coerceRetentionDays("")).toBe(0);
    expect(coerceRetentionDays("abc")).toBe(0);
    expect(coerceRetentionDays(null)).toBe(0);
  });

  it("sends the clamped window, not the typed one", async () => {
    renderBlock();
    await screen.findByTestId("agent-recording");
    const input = screen.getByLabelText("مدة الاحتفاظ بنصوص المكالمات الصوتية");
    fireEvent.change(input, { target: { value: "400" } });
    await screen.findByTestId("agent-recording-saved", {}, { timeout: 3000 });
    expect(calls.bulk).toHaveLength(1);
    expect(calls.bulk[0].settings).toEqual({ "voice.transcript_retention_days": 365 });
    expect(calls.bulk[0].scope).toBe("tenant");
  });
});
