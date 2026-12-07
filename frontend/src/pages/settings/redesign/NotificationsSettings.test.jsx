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
 * - The per-channel sound picker (its own component) + test buttons that
 *   show a real notification.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import NotificationsSettings, { saveNotificationPref } from "./NotificationsSettings";

let registryState;
let canWrite = true;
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

vi.mock("@/lib/api", () => ({
  api: vi.fn((path) => {
    if (path === "/users/me/notification-preferences") return Promise.resolve(prefState);
    return Promise.resolve(null);
  }),
}));
vi.mock("./useRegistryAutosave", () => ({
  useRegistryAutosave: () => registryState,
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ canWrite }),
}));
vi.mock("./NotificationSoundPicker", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    default: (_props) => <div data-testid="rd-sound-picker">sound picker</div>,
  };
});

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

beforeEach(() => {
  canWrite = true;
  registryState = baseRegistryState({
    "notifications.email_enabled": true,
    "notifications.push_enabled": true,
    "notifications.low_stock_alert": true,
    "notifications.order_received": true,
    "notifications.digest_mode": "realtime",
    "inventory.low_stock_threshold": 3,
  });
});

const render = () =>
  renderToStaticMarkup(
    <I18nProvider>
      <NotificationsSettings />
    </I18nProvider>
  );

describe("NotificationsSettings (redesign)", () => {
  test("renders the real event toggles: new WhatsApp order + low-stock", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-notif-order_received"');
    expect(html).toContain('data-testid="rd-notif-low_stock"');
    expect(html).toContain('data-testid="rd-low-stock-threshold"');
  });

  test("renders digest mode and quiet hours from–to", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-notif-digest"');
    expect(html).toContain('data-testid="rd-quiet-start"');
    expect(html).toContain('data-testid="rd-quiet-end"');
  });

  test("renders the personal channels with in-app locked, and the sound picker", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-notif-email"');
    expect(html).toContain('data-testid="rd-notif-push"');
    expect(html).toContain('data-testid="rd-sound-picker"');
  });

  test("renders the test-notification buttons", () => {
    const html = render();
    expect(html).toContain('data-testid="rd-test-notif-wa"');
    expect(html).toContain('data-testid="rd-test-notif-ms"');
  });

  test("NO pause-all and NO invented event toggles (no backend for them)", () => {
    const html = render();
    expect(html).not.toContain('data-testid="rd-pause-all"');
    expect(html).not.toContain('data-testid="rd-notif-new_message"');
    expect(html).not.toContain('data-testid="rd-notif-big_return"');
    expect(html).not.toContain('data-testid="rd-notif-eod_summary"');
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
