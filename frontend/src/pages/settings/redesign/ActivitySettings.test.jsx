/**
 * Failing-first: Advanced — activity (سجل النشاط).
 *
 * The ONE allowed standalone read-only page (owner-only): a plain-language
 * log of settings changes from GET /settings/history (tenant + workspace
 * trails merged — the tenant trail is what POST /settings/bulk writes;
 * reading the workspace trail alone showed an empty log after real
 * changes, the 2026-12-08 browse finding).
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import ActivitySettings, {
  activitySentence,
  loadActivity,
  humanizeHistoryValue,
} from "./ActivitySettings";

let roleCode = "owner";
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn((path) => {
    if (String(path).startsWith("/settings/history")) {
      return Promise.resolve([
        {
          id: "h1",
          key: "taxation.vat_rate",
          old_value: "0.15",
          new_value: "0.14",
          action: "set",
          changed_by: "u1",
          created_at: "2026-12-01T10:00:00Z",
        },
      ]);
    }
    if (String(path).startsWith("/settings/definitions")) {
      return Promise.resolve([
        { key: "taxation.vat_rate", label_ar: "نسبة الضريبة", label_en: "VAT rate" },
      ]);
    }
    return Promise.resolve(null);
  }),
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ access: { roleCode }, canWrite: true }),
}));

beforeEach(() => {
  roleCode = "owner";
});

const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <ActivitySettings />
      </I18nProvider>
    </MemoryRouter>
  );

describe("activitySentence", () => {
  test("says what changed, from what to what, in plain words", () => {
    const text = activitySentence(
      { key: "taxation.vat_rate", old_value: "0.15", new_value: "0.14", action: "set" },
      "نسبة الضريبة"
    );
    expect(text).toMatch(/نسبة الضريبة/);
    expect(text).toMatch(/0\.15/);
    expect(text).toMatch(/0\.14/);
  });

  test("a reset says the change was reverted to the default", () => {
    const text = activitySentence(
      { key: "print.barcode_format", old_value: "ean13", new_value: null, action: "reset" },
      "صيغة الباركود"
    );
    expect(text).toMatch(/رجّع|revert|default/i);
  });

  test("an unknown key never renders blank or raw English — Arabic fallback label", () => {
    const text = activitySentence(
      { key: "some.unknown_key", old_value: "a", new_value: "b", action: "set" },
      null
    );
    expect(text).toContain("إعداد في النظام");
    expect(text).not.toContain("some.unknown_key");
  });
});

describe("humanizeHistoryValue", () => {
  test("booleans read as words, null reads as empty", () => {
    expect(humanizeHistoryValue(true)).toMatch(/مفعّل|on/i);
    expect(humanizeHistoryValue(false)).toMatch(/متوقف|off/i);
    expect(humanizeHistoryValue(null)).toBe("—");
    expect(humanizeHistoryValue("14")).toBe("14");
    expect(humanizeHistoryValue(0.699999988079071)).toBe("0.7");
  });
});

describe("loadActivity", () => {
  test("names the actor when the server provides one", () => {
    const text = activitySentence(
      { key: "print.barcode_format", old_value: "code128", new_value: "ean13", action: "set", changed_by_name: "حامد" },
      "صيغة الباركود"
    );
    expect(text).toContain("حامد");
    expect(text).toContain("ean13");
  });

  test("reads GET /settings/history (limit 50), not the workspace-only trail", async () => {
    const api = vi.fn(() => Promise.resolve([]));
    await loadActivity(api);
    expect(api).toHaveBeenCalledWith("/settings/history?limit=50");
  });
});

describe("ActivitySettings (redesign)", () => {
  test("renders the activity list region", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-activity-list"');
  });

  test("a non-owner sees the owner-only note, not the log", () => {
    roleCode = "cashier";
    const html = render();
    expect(html).not.toContain('data-testid="rd-activity-list"');
    expect(html).toMatch(/للمالك فقط|owner only/i);
  });
});
