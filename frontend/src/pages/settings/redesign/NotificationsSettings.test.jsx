// @vitest-environment jsdom
/**
 * Failing-first: the redesign notifications page (التنبيهات).
 *
 * Built on current main's NotificationPreferences + the prototype's sound
 * picker. What must hold:
 * - Event toggles that exist on the backend only: new WhatsApp order
 *   (notifications.order_received), low-stock alert + threshold stepper
 *   (notifications.low_stock_alert + inventory.low_stock_threshold), digest
 *   (notifications.digest_mode).
 * - NO pause-all toggle, NO "new customer message" toggle, NO "big return"
 *   toggle: none of those has a backend key, and a client-only toggle would
 *   be a dead control.
 * - Quiet hours from–to via PUT /users/me/notification-preferences.
 * - The per-channel sound picker (its own component, the REAL one — not a
 *   stub) + test buttons that show a real notification.
 * - The sound picker is server-backed: the saved `notifications.sound.*`
 *   choice loads from the server per channel, and picking a tone saves it
 *   with a single-key PUT (user scope) — no localStorage anywhere.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { I18nProvider } from "@/lib/i18n";
import { MemoryRouter } from "react-router-dom";
import NotificationsSettings, { formatQuietTime, pieceCountLabel, saveNotificationPref } from "./NotificationsSettings";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: apiMock }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { id: "u-1" } }), useOptionalAuth: () => ({ user: { id: "u-1" } }) }));
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ canWrite, access }),
}));

let registryState;
let settingsState;
let canWrite = true;
let access;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => settingsState,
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

let prefState = {
  channels: [
    { channel: "in_app", enabled: true, locked: true },
    { channel: "email", enabled: true, locked: false },
    { channel: "push", enabled: false, locked: false },
  ],
  quiet_hours: { start: "22:00", end: "07:00", active_now: false },
  workspace: {},
  timezone: "Africa/Cairo",
};

function baseRegistryState(values) {
  return {
    values,
    loading: false,
    error: "",
    savedKey: "",
    savingKey: "",
    saveKey: vi.fn(() => Promise.resolve()),
    setLocal: vi.fn(),
  };
}

function soundValues(over = {}) {
  return {
    "notifications.sound.whatsapp": "whatsapp-bubble",
    "notifications.sound.messenger": "messenger-ding",
    "notifications.sound.instagram": "instagram-ping",
    "notifications.sound.enabled": true,
    "notifications.sound.repeat_urgent": false,
    ...over,
  };
}

function baseSettingsState(values) {
  return {
    defs: [],
    values,
    sources: {},
    setValue: vi.fn(),
    save: vi.fn(),
    reload: vi.fn(),
    saving: false,
    loading: false,
    error: "",
    notice: "",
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
  canWrite = true;
  access = { roleCode: "owner", permissions: new Set(["settings:read", "settings:write"]) };
  apiMock.mockReset();
  apiMock.mockImplementation(async (path) => {
    if (path === "/users/me/notification-preferences") return prefState;
    return null;
  });
  registryState = baseRegistryState({
    "notifications.email_enabled": true,
    "notifications.push_enabled": true,
    "notifications.low_stock_alert": true,
    "notifications.order_received": true,
    "notifications.digest_mode": "realtime",
    "inventory.low_stock_threshold": 3,
  });
  settingsState = baseSettingsState(soundValues());
});

afterEach(() => {
  delete globalThis.Audio;
  cleanup();
});

const renderHtml = (section) =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <NotificationsSettings section={section} />
      </I18nProvider>
    </MemoryRouter>
  );

const renderPage = (section = "sounds") =>
  render(
    <MemoryRouter>
      <I18nProvider>
        <NotificationsSettings section={section} />
      </I18nProvider>
    </MemoryRouter>
  );

describe("NotificationsSettings (redesign)", () => {
  test("the home page is links only — no function controls crowd it", () => {
    const html = renderHtml();
    expect(html).toContain('data-testid="rd-notif-functions"');
    for (const href of ["events", "delivery", "sounds", "quiet-hours", "test"]) {
      expect(html).toContain(`href="/settings/notifications/${href}"`);
    }
    expect(html).not.toContain('data-testid="rd-notif-order_received"');
    expect(html).not.toContain('data-testid="rd-sound-picker"');
  });

  test("a member without settings:read sees personal functions, not store events", () => {
    access = { roleCode: "cashier", permissions: new Set() };
    const html = renderHtml();
    expect(html).not.toContain('href="/settings/notifications/events"');
    for (const href of ["delivery", "sounds", "quiet-hours", "test"]) {
      expect(html).toContain(`href="/settings/notifications/${href}"`);
    }
  });

  test("an unknown section falls back to the index, never a blank page", () => {
    expect(renderHtml("bogus")).toContain('data-testid="rd-notif-functions"');
  });

  test("renders the real event toggles: new WhatsApp order + low-stock", () => {
    const html = renderHtml("events");
    expect(html).toContain('data-testid="rd-notif-order_received"');
    expect(html).toContain('data-testid="rd-notif-low_stock"');
    expect(html).toContain('data-testid="rd-low-stock-threshold"');
  });

  test("renders digest mode on the events page and quiet hours on theirs", () => {
    expect(renderHtml("events")).toContain('data-testid="rd-notif-digest"');
    const quiet = renderHtml("quiet-hours");
    expect(quiet).toContain('data-testid="rd-quiet-start"');
    expect(quiet).toContain('data-testid="rd-quiet-end"');
    expect(quiet).not.toContain('data-testid="rd-notif-digest"');
  });

  test("renders the personal channels with in-app locked; sounds on their own page", () => {
    const html = renderHtml("delivery");
    expect(html).toContain('data-testid="rd-notif-email"');
    expect(html).toContain('data-testid="rd-notif-push"');
    expect(html).not.toContain('data-testid="rd-sound-picker"');
    expect(renderHtml("sounds")).toContain('data-testid="rd-sound-picker"');
  });

  test("renders the test-notification buttons", () => {
    const html = renderHtml("test");
    expect(html).toContain('data-testid="rd-test-notif-wa"');
    expect(html).toContain('data-testid="rd-test-notif-ms"');
  });

  test("NO pause-all and NO invented event toggles (no backend for them)", () => {
    const html = renderHtml("events");
    expect(html).not.toContain('data-testid="rd-pause-all"');
    expect(html).not.toContain('data-testid="rd-notif-new_message"');
    expect(html).not.toContain('data-testid="rd-notif-big_return"');
    expect(html).not.toContain('data-testid="rd-notif-eod_summary"');
  });
});

describe("the sound picker on the page (server-backed)", () => {
  test("(a) the saved server choice loads per channel", async () => {
    settingsState = baseSettingsState(
      soundValues({ "notifications.sound.whatsapp": "whatsapp-note" })
    );
    renderPage();
    await waitFor(() =>
      expect(screen.getByTestId("sound-choice-whatsapp").value).toBe("whatsapp-note")
    );
    expect(screen.getByTestId("sound-choice-whatsapp").value).not.toBe("whatsapp-bubble");
    expect(screen.getByTestId("sound-choice-messenger").value).toBe("messenger-ding");
    expect(screen.getByTestId("sound-choice-instagram").value).toBe("instagram-ping");
  });

  test("(d) each channel's default is pre-selected when nothing is saved", async () => {
    settingsState = baseSettingsState({});
    renderPage();
    await waitFor(() =>
      expect(screen.getByTestId("sound-choice-whatsapp").value).toBe("whatsapp-bubble")
    );
    expect(screen.getByTestId("sound-choice-messenger").value).toBe("messenger-ding");
    expect(screen.getByTestId("sound-choice-instagram").value).toBe("instagram-ping");
  });

  test("(b) picking a tone saves it to the server with a single-key PUT, user scope", async () => {
    renderPage();
    fireEvent.change(screen.getByTestId("sound-choice-messenger"), { target: { value: "messenger-soft-ding" } });
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith("/settings/notifications.sound.messenger", {
        method: "PUT",
        body: { value: "messenger-soft-ding", scope: "user", scope_id: "u-1" },
      })
    );
    // Tones are generated live with Web Audio (no tone files), so the
    // preview constructs no Audio element with a file URL.
    expect(audioMade).toHaveLength(0);
  });

  test("the choice is never written to localStorage", async () => {
    renderPage();
    fireEvent.change(screen.getByTestId("sound-choice-whatsapp"), { target: { value: "whatsapp-note" } });
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        "/settings/notifications.sound.whatsapp",
        expect.objectContaining({ method: "PUT" })
      )
    );
    expect(window.localStorage.getItem("fihrist:notif-sounds")).toBeNull();
  });
});

// Settings-quality D25/D26: one channels section (store master + personal in
// the same row, labelled), Arabic piece counts, one truthful timezone line.
describe("merged channels section + Arabic counts", () => {
  test("no duplicated masters section; both scopes labelled in one section", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><NotificationsSettings section="delivery" /></I18nProvider></MemoryRouter>
    );
    expect(html).not.toContain("التنبيهات العامة");
    expect(html).toContain("تنبيهات المتصفح");
    expect(html).not.toContain("إشعارات فورية");
    expect(html).toContain('data-testid="rd-notif-master-email"');
    expect(html).toContain('data-testid="rd-notif-email"');
    expect(html).toContain("للمحل بأكمله");
    expect(html).toContain("لحسابي");
  });

  test("piece counts agree in Arabic with a space (never 2قطعة)", () => {
    expect(pieceCountLabel(1, true)).toBe("قطعة واحدة");
    expect(pieceCountLabel(2, true)).toBe("قطعتان");
    expect(pieceCountLabel(5, true)).toBe("5 قطع");
    expect(pieceCountLabel(20, true)).toBe("20 قطعة");
    expect(pieceCountLabel(2, false)).toBe("2 pcs");
  });

  test("quiet times read in Arabic, never PM/AM", () => {
    expect(formatQuietTime("22:00", true)).toBe("10:00 مساءً");
    expect(formatQuietTime("07:00", true)).toBe("7:00 صباحًا");
    expect(formatQuietTime("12:30", true)).toBe("12:30 ظهرًا");
    expect(formatQuietTime("22:00", false)).toBe("10:00 PM");
  });

  test("quiet hours name one timezone, never local + UTC together", async () => {
    prefState = { ...prefState, timezone: "Africa/Cairo" };
    render(<MemoryRouter><I18nProvider forceLang="ar"><NotificationsSettings section="quiet-hours" /></I18nProvider></MemoryRouter>);
    await waitFor(() => expect(screen.getByTestId("rd-quiet-start")).toBeTruthy());
    const text = document.body.textContent;
    expect(text).toContain("توقيت القاهرة");
    expect(text).not.toContain("UTC");
    expect(text).not.toContain("بالتوقيت المحلي");
  });
});

describe("saveNotificationPref", () => {
  test("PUTs the personal preferences and returns the server answer", async () => {
    const api = vi.fn(() => Promise.resolve({ ok: true }));
    await saveNotificationPref(api, { email_enabled: false });
    expect(api).toHaveBeenCalledWith("/users/me/notification-preferences", {
      method: "PUT",
      body: { email_enabled: false },
    });
  });
});

describe("settings v2 layout + honest sound scope", () => {
  test("each function is one white bordered card on its own page; quiet hours are one line", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><NotificationsSettings section="quiet-hours" /></I18nProvider></MemoryRouter>
    );
    expect(html).toContain('data-testid="rd-notif-card-quiet"');
    expect(html).not.toContain('data-testid="rd-notif-card-events"');
    expect(html).toContain('data-testid="rd-quiet-line"');
    // One truthful line: toggle + from/to + zone together, no separate start/end rows.
    expect(html).not.toContain('data-testid="rd-quiet-start-row"');
  });

  test("per-channel sounds are WA/MS/IG only; the other three are honest", () => {
    const html = renderToStaticMarkup(
      <MemoryRouter><I18nProvider forceLang="ar"><NotificationsSettings section="sounds" /></I18nProvider></MemoryRouter>
    );
    expect(html).toContain('data-testid="rd-sounds-honest-note"');
    expect(html).toContain("فيسبوك وتيليجرام ومحادثة الموقع");
    expect(html).not.toContain('data-testid="sound-choice-facebook');
    expect(html).not.toContain('data-testid="sound-choice-telegram');
    expect(html).not.toContain('data-testid="sound-choice-webchat');
  });
});
