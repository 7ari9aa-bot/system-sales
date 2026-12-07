// @vitest-environment jsdom
/**
 * The sound picker on the notifications page.
 *
 * Grouped by channel, each group's tones listed with its ★ default
 * pre-selected and labelled as the channel default. Tapping a tone plays it
 * in place AND saves it at once — the personal side of this page saves per
 * switch, and sounds are a personal preference. The master switch and the
 * repeat switch save the same way, immediately.
 */
import React from "react";
import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import NotificationPreferences from "./NotificationPreferences";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { id: "u-1" } }) }));

let settingsState;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => settingsState,
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ canWrite: true }),
}));

const FAKE_TONES = [
  { id: "whatsapp-bubble", channel: "whatsapp", name_ar: "فقاعة", name_en: "Bubble", default: true, file: "whatsapp-bubble.mp3", duration_s: 0.5, licence: "", source: "" },
  { id: "whatsapp-note", channel: "whatsapp", name_ar: "نغمة", name_en: "Note", default: false, file: "whatsapp-note.mp3", duration_s: 0.7, licence: "", source: "" },
  { id: "messenger-ding", channel: "messenger", name_ar: "رنة", name_en: "Ding", default: true, file: "messenger-ding.mp3", duration_s: 0.6, licence: "", source: "" },
  { id: "messenger-soft-ding", channel: "messenger", name_ar: "رنة هادئة", name_en: "Soft ding", default: false, file: "messenger-soft-ding.mp3", duration_s: 0.4, licence: "", source: "" },
  { id: "instagram-ping", channel: "instagram", name_ar: "رنين", name_en: "Ping", default: true, file: "instagram-ping.mp3", duration_s: 0.5, licence: "", source: "" },
  { id: "instagram-soft-pop", channel: "instagram", name_ar: "نقرة هادئة", name_en: "Soft pop", default: false, file: "instagram-soft-pop.mp3", duration_s: 0.4, licence: "", source: "" },
  { id: "shared-quiet-chime", channel: "shared", name_ar: "رنين هادئ", name_en: "Quiet chime", default: false, file: "shared-quiet-chime.mp3", duration_s: 0.8, licence: "", source: "" },
];
vi.mock("@/lib/soundAssets", () => ({
  loadSoundLibrary: () => ({
    tones: FAKE_TONES,
    urlForTone: (tone) => `https://cdn.test/${tone.id}.mp3`,
  }),
}));

const STORE_DEFS = [
  { key: "notifications.email_enabled", type: "bool", label_ar: "إشعارات البريد الإلكتروني", label_en: "Email Notifications", description_ar: "", description_en: "", default: false, enforced: true },
  { key: "notifications.push_enabled", type: "bool", label_ar: "الإشعارات الفورية (Push)", label_en: "Push Notifications", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.low_stock_alert", type: "bool", label_ar: "تنبيه نقص المخزون", label_en: "Low Stock Alert", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.order_received", type: "bool", label_ar: "تنبيه طلب جديد", label_en: "New Order Notification", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.digest_mode", type: "enum", allowed_values: ["realtime", "hourly", "daily"], label_ar: "وضع تجميع الإشعارات", label_en: "Notification Digest Mode", description_ar: "", description_en: "", default: "realtime", enforced: true },
];

const PREFS = {
  channels: [
    { channel: "in_app", label_key: "notif.channel.inApp", enabled: true, locked: true },
    { channel: "email", label_key: "notif.channel.email", enabled: true, locked: false },
    { channel: "push", label_key: "notif.channel.push", enabled: false, locked: false },
  ],
  quiet_hours: { start: "22:00", end: "07:00", active_now: false },
  timezone: "Africa/Cairo",
  workspace: {},
};

function soundValues(over = {}) {
  return {
    "notifications.email_enabled": true,
    "notifications.push_enabled": true,
    "notifications.low_stock_alert": true,
    "notifications.order_received": true,
    "notifications.digest_mode": "realtime",
    "notifications.sound.whatsapp": "whatsapp-bubble",
    "notifications.sound.messenger": "messenger-ding",
    "notifications.sound.instagram": "instagram-ping",
    "notifications.sound.enabled": true,
    "notifications.sound.repeat_urgent": false,
    ...over,
  };
}

let audioMade;
class FakeAudio {
  constructor(src) { this.src = src; audioMade.push(this); }
  play() { this.played = true; return Promise.resolve(); }
}

beforeEach(() => {
  audioMade = [];
  globalThis.Audio = FakeAudio;
  apiMock.mockReset();
  apiMock.mockImplementation(async (path) => {
    if (path === "/users/me/notification-preferences") return PREFS;
    return { key: path, value: null };
  });
  settingsState = {
    defs: STORE_DEFS,
    values: soundValues(),
    sources: {},
    setValue: vi.fn(),
    save: vi.fn(),
    reload: vi.fn(),
    saving: false,
    loading: false,
    error: "",
    notice: "",
  };
});

afterEach(() => {
  delete globalThis.Audio;
  cleanup();
});

const renderPage = () =>
  render(
    <I18nProvider>
      <NotificationPreferences />
    </I18nProvider>,
  );

describe("the sound picker", () => {
  test("the three channel groups render with their tones", () => {
    renderPage();
    for (const tone of FAKE_TONES) {
      expect(screen.getByTestId(`notif-sound-${tone.channel}-${tone.id}`)).toBeTruthy();
    }
  });

  test("each channel's default is pre-selected and labelled as the channel default", () => {
    renderPage();
    for (const [channel, id] of [["whatsapp", "whatsapp-bubble"], ["messenger", "messenger-ding"], ["instagram", "instagram-ping"]]) {
      const row = screen.getByTestId(`notif-sound-${channel}-${id}`);
      expect(row.getAttribute("aria-checked")).toBe("true");
      expect(row.textContent).toContain("★");
    }
    expect(screen.getByTestId("notif-sound-whatsapp-whatsapp-note").getAttribute("aria-checked")).toBe("false");
  });

  test("tapping a tone previews it in place and saves it immediately", async () => {
    renderPage();
    fireEvent.click(screen.getByTestId("notif-sound-whatsapp-whatsapp-note"));
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/whatsapp-note.mp3");
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/settings/notifications.sound.whatsapp", {
        method: "PUT",
        body: { value: "whatsapp-note", scope: "user", scope_id: "u-1" },
      }),
    );
  });

  test("the chosen sound is restored on the next visit", () => {
    settingsState = { ...settingsState, values: soundValues({ "notifications.sound.whatsapp": "whatsapp-note" }) };
    renderPage();
    expect(screen.getByTestId("notif-sound-whatsapp-whatsapp-note").getAttribute("aria-checked")).toBe("true");
    expect(screen.getByTestId("notif-sound-whatsapp-whatsapp-bubble").getAttribute("aria-checked")).toBe("false");
  });

  test("the master switch saves immediately, per switch", async () => {
    renderPage();
    fireEvent.click(screen.getByTestId("notif-sound-enabled"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/settings/notifications.sound.enabled", {
        method: "PUT",
        body: { value: false, scope: "user", scope_id: "u-1" },
      }),
    );
  });

  test("the repeat-until-acknowledged switch saves immediately", async () => {
    renderPage();
    fireEvent.click(screen.getByTestId("notif-sound-repeat_urgent"));
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/settings/notifications.sound.repeat_urgent", {
        method: "PUT",
        body: { value: true, scope: "user", scope_id: "u-1" },
      }),
    );
  });

  test("the shared quiet chime is shown once, as the fallback for channel-less events", () => {
    renderPage();
    const row = screen.getByTestId("notif-sound-shared-shared-quiet-chime");
    expect(row).toBeTruthy();
    fireEvent.click(row);
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/shared-quiet-chime.mp3");
    // The fallback is not a choice: tapping it previews only, it saves nothing.
    expect(apiMock.mock.calls.filter(([p]) => String(p).startsWith("/settings/"))).toHaveLength(0);
  });

  test("preview still works when the master switch is off — otherwise the choice cannot be heard", () => {
    settingsState = { ...settingsState, values: soundValues({ "notifications.sound.enabled": false }) };
    renderPage();
    fireEvent.click(screen.getByTestId("notif-sound-messenger-messenger-soft-ding"));
    expect(audioMade).toHaveLength(1);
    expect(audioMade[0].src).toBe("https://cdn.test/messenger-soft-ding.mp3");
  });
});
