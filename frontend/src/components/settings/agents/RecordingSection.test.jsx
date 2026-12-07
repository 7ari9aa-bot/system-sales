// @vitest-environment jsdom
/** G9 — Recording & retention block on /settings/agents.
 *
 *  Drives the REAL block through the settings API (mocked at the fetch edge only):
 *  the mode must say exactly what it does — including that the consent mode records
 *  nothing today — the retention window must clamp to what the server accepts, and
 *  save must send only the changed keys to /settings/bulk.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import RecordingSection, { coerceRetentionDays } from "./RecordingSection";

vi.setConfig({ testTimeout: 60000 });

const calls = vi.hoisted(() => ({ bulk: [] }));

vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path, opts) => {
    if (path.startsWith("/settings/definitions")) {
      return [
        {
          key: "voice.recording_mode",
          domain: "voice",
          type: "enum",
          default: "off",
          allowed_values: ["off", "with_notice", "with_consent"],
          apply_mode: "validated",
        },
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
        "voice.recording_mode": { value: "off" },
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

describe("recording mode (G9) — the mode must say what it does", () => {
  it("loads with recording off and the off explainer", async () => {
    renderBlock();
    expect(await screen.findByTestId("agent-recording")).toBeTruthy();
    expect(screen.getByRole("radio", { name: "مغلق" }).getAttribute("aria-checked")).toBe("true");
    expect(screen.getByTestId("agent-recording-mode-explainer").textContent).toContain(
      "لا تُسجَّل أي مكالمة هاتفية",
    );
    expect(screen.getByLabelText("مدة الاحتفاظ بنصوص المكالمات الصوتية").value).toBe("30");
  });

  it("says the consent mode records nothing today — no capture path exists yet", async () => {
    renderBlock();
    await screen.findByTestId("agent-recording");
    fireEvent.click(screen.getByRole("radio", { name: "بعد موافقة" }));
    expect(screen.getByTestId("agent-recording-mode-explainer").textContent).toContain(
      "لا تُسجَّل أي مكالمة بهذا الوضع حالياً",
    );
  });

  it("says the notice mode announces the recording to the caller", async () => {
    renderBlock();
    await screen.findByTestId("agent-recording");
    fireEvent.click(screen.getByRole("radio", { name: "مع إشعار" }));
    expect(screen.getByTestId("agent-recording-mode-explainer").textContent).toContain(
      "يُعلَن للمتصل في بداية المكالمة",
    );
  });

  it("says plainly that no phone line exists yet and web calls are never audio-recorded", async () => {
    renderBlock();
    await screen.findByTestId("agent-recording");
    expect(screen.getByText(/لا يوجد خط هاتف وارد مهيّأ/).textContent).toContain("لا يوجد خط هاتف");
    expect(screen.getByText(/مكالمات الويب الصوتية لا تُسجَّل صوتياً أبداً/).textContent).toContain("مكالمات الويب");
  });

  it("saves only the changed key to /settings/bulk", async () => {
    renderBlock();
    await screen.findByTestId("agent-recording");
    fireEvent.click(screen.getByRole("radio", { name: "مع إشعار" }));
    fireEvent.click(screen.getByText("حفظ"));
    await screen.findByTestId("agent-recording-saved");
    expect(calls.bulk).toHaveLength(1);
    expect(calls.bulk[0].settings).toEqual({ "voice.recording_mode": "with_notice" });
    expect(calls.bulk[0].scope).toBe("tenant");
  });
});

describe("retention window (G9) — clamped to what the server accepts", () => {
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
    fireEvent.click(screen.getByText("حفظ"));
    await screen.findByTestId("agent-recording-saved");
    expect(calls.bulk[0].settings).toEqual({ "voice.transcript_retention_days": 365 });
  });
});
