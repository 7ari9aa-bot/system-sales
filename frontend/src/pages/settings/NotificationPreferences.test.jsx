/**
 * The unified notifications page (2026-12-07): ONE surface, no personal/workspace split.
 *
 * The page keeps the person's own channels (email/push switches, in-app locked) and quiet
 * hours, and adds the store's side on the same screen: the channel masters, the event rules
 * and the digest mode. Recipients, templates, escalation clocks and the per-event channel
 * matrix are gone — they belonged to the five deleted section-16 pages.
 *
 * The page must not offer what the product cannot do. In-app is shown but locked (the bell
 * row is the record, not a preference), and the quiet window is stated in the person's own
 * zone — a window read in the wrong clock is a notification at 03:00. Both of those are
 * visible facts about the markup, so they are pinned here.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import NotificationPreferences, { channelSwitchDisabled } from "./NotificationPreferences";

const STORE_DEFS = [
  { key: "notifications.email_enabled", type: "bool", label_ar: "إشعارات البريد الإلكتروني", label_en: "Email Notifications", description_ar: "", description_en: "", default: false, enforced: true },
  { key: "notifications.push_enabled", type: "bool", label_ar: "الإشعارات الفورية (Push)", label_en: "Push Notifications", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.low_stock_alert", type: "bool", label_ar: "تنبيه نقص المخزون", label_en: "Low Stock Alert", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.order_received", type: "bool", label_ar: "تنبيه طلب جديد", label_en: "New Order Notification", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.digest_mode", type: "enum", allowed_values: ["realtime", "hourly", "daily"], label_ar: "وضع تجميع الإشعارات", label_en: "Notification Digest Mode", description_ar: "", description_en: "", default: "realtime", enforced: true },
];

let storeState;
let canWrite = true;
vi.mock("@/lib/api", () => ({
  api: vi.fn(() => Promise.resolve(null)),
}));
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => storeState,
}));
vi.mock("@/components/settings/SettingsAccessContext", () => ({
  useSettingsAccess: () => ({ canWrite }),
}));
// The sound section reads the person's own sound choices through the sound
// hook, which needs the signed-in user for the user-scoped settings read.
vi.mock("@/lib/AuthContext", () => ({ useAuth: () => ({ user: { id: "u-1" } }) }));

function baseStoreState(values) {
  return {
    defs: STORE_DEFS,
    values,
    sources: {},
    setValue: vi.fn(),
    save: vi.fn(),
    reload: vi.fn(),
    saving: false,
    dirty: true,
    loading: false,
    error: "",
    notice: "",
  };
}

const STORE_ON = {
  "notifications.email_enabled": true,
  "notifications.push_enabled": true,
  "notifications.low_stock_alert": true,
  "notifications.order_received": true,
  "notifications.digest_mode": "realtime",
};

beforeEach(() => {
  canWrite = true;
  storeState = baseStoreState({ ...STORE_ON });
});

const render = () =>
  renderToStaticMarkup(
    <I18nProvider>
      <NotificationPreferences />
    </I18nProvider>
  );

describe("NotificationPreferences (unified)", () => {
  test("the three channels are rendered, with in-app locked", () => {
    const html = render();
    expect(html).toContain('data-testid="notif-in_app"');
    expect(html).toContain('data-testid="notif-email"');
    expect(html).toContain('data-testid="notif-push"');
    // in-app is the record of what happened: switchable would be a lie.
    // The shared switch renders `disabled` before the testid, so the order
    // is not pinned — only that the in-app button carries disabled.
    const inAppButton = html.match(/<button[^>]*data-testid="notif-in_app"[^>]*>/);
    expect(inAppButton).not.toBeNull();
    expect(inAppButton[0]).toContain("disabled");
  });

  test("the quiet window is two real times, not a free-text field", () => {
    const html = render();
    expect(html).toContain('type="time"');
    expect(html).toContain('data-testid="notif-quiet-start"');
    expect(html).toContain('data-testid="notif-quiet-end"');
  });

  test("the page says which clock the window is read in", () => {
    const html = render();
    expect(html).toContain("The window is read in");
  });

  test("the page explains that in-app always arrives", () => {
    const html = render();
    expect(html).toContain("always recorded");
  });

  test("the quiet hours default is a real overnight window", () => {
    const html = render();
    expect(html).toContain('value="22:00"');
    expect(html).toContain('value="07:00"');
  });

  test("the store channel masters render on the same page", () => {
    const html = render();
    expect(html).toContain('data-testid="notif-master-email"');
    expect(html).toContain('data-testid="notif-master-push"');
    expect(html).toContain("Email Notifications");
    expect(html).toContain("Push Notifications");
  });

  test("the store event rules render on the same page", () => {
    const html = render();
    expect(html).toContain('data-testid="notif-event-low_stock"');
    expect(html).toContain('data-testid="notif-event-order_received"');
    expect(html).toContain("Low Stock Alert");
    expect(html).toContain("New Order Notification");
  });

  test("the digest mode renders on the same page", () => {
    const html = render();
    expect(html).toContain('data-testid="notif-digest"');
    expect(html).toContain("Notification Digest Mode");
  });

  test("the store side has one save button for its keys", () => {
    const html = render();
    expect(html).toContain('data-testid="notification-store-save"');
  });

  test("one surface: no personal/workspace split, no tabs", () => {
    const html = render();
    expect(html).not.toContain('role="tablist"');
    expect(html).not.toContain("Workspace notifications");
  });

  test("the store save button is disabled without the write grant", () => {
    canWrite = false;
    const html = render();
    const saveButton = html.match(/<button[^>]*data-testid="notification-store-save"[^>]*>/);
    expect(saveButton).not.toBeNull();
    expect(saveButton[0]).toContain("disabled");
  });
});

describe("channelSwitchDisabled", () => {
  test("a channel whose workspace master is off cannot move", () => {
    // Phase 2, D6: the switch used to stay enabled and save a value the
    // server would never honour — only the description changed.
    expect(
      channelSwitchDisabled({ locked: false, silent: true, busy: false, loaded: true }),
    ).toBe(true);
  });

  test("a live channel still moves", () => {
    expect(
      channelSwitchDisabled({ locked: false, silent: false, busy: false, loaded: true }),
    ).toBe(false);
  });

  test("the locked in-app row still cannot move", () => {
    expect(
      channelSwitchDisabled({ locked: true, silent: false, busy: false, loaded: true }),
    ).toBe(true);
  });

  test("a busy page and an unloaded page both hold the switches", () => {
    expect(
      channelSwitchDisabled({ locked: false, silent: false, busy: true, loaded: true }),
    ).toBe(true);
    expect(
      channelSwitchDisabled({ locked: false, silent: false, busy: false, loaded: false }),
    ).toBe(true);
  });
});
