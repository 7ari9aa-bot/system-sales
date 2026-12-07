/**
 * The merged notifications page (G6, phase 6): one page, channel first, then event, then when.
 *
 * The master-off rule (D6, carried from the personal page): an event toggle that cannot reach
 * anyone is disabled, not merely ignored. With no channel on, the event rules are inert — the
 * fieldset is what enforces that, so the switch itself refuses the click.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi, beforeEach } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import NotificationCenterSettings from "./NotificationCenterSettings";

const DEFS = [
  { key: "notifications.email_enabled", type: "bool", label_ar: "إشعارات البريد الإلكتروني", label_en: "Email Notifications", description_ar: "", description_en: "", default: false, enforced: true },
  { key: "notifications.push_enabled", type: "bool", label_ar: "الإشعارات الفورية (Push)", label_en: "Push Notifications", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.low_stock_alert", type: "bool", label_ar: "تنبيه نقص المخزون", label_en: "Low Stock Alert", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.order_received", type: "bool", label_ar: "تنبيه طلب جديد", label_en: "New Order Notification", description_ar: "", description_en: "", default: true, enforced: true },
  { key: "notifications.quiet_hours_start", type: "string", label_ar: "بداية ساعات الهدوء", label_en: "Quiet Hours Start", description_ar: "", description_en: "", default: "", enforced: true },
  { key: "notifications.quiet_hours_end", type: "string", label_ar: "نهاية ساعات الهدوء", label_en: "Quiet Hours End", description_ar: "", description_en: "", default: "", enforced: true },
  { key: "notifications.digest_mode", type: "enum", allowed_values: ["realtime", "hourly", "daily"], label_ar: "وضع تجميع الإشعارات", label_en: "Notification Digest Mode", description_ar: "", description_en: "", default: "realtime", enforced: true },
];

let state;
vi.mock("@/components/settings/useSettings", () => ({
  useSettings: () => state,
}));

function baseState(values) {
  return {
    defs: DEFS,
    values,
    sources: {},
    setValue: vi.fn(),
    save: vi.fn(),
    saving: false,
    dirty: false,
    loading: false,
    error: "",
    notice: "",
  };
}

const ALL_ON = {
  "notifications.email_enabled": true,
  "notifications.push_enabled": true,
  "notifications.low_stock_alert": true,
  "notifications.order_received": true,
  "notifications.quiet_hours_start": "",
  "notifications.quiet_hours_end": "",
  "notifications.digest_mode": "realtime",
};

// The personal-preferences link is a router Link, so the render needs a router.
const render = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <I18nProvider>
        <NotificationCenterSettings />
      </I18nProvider>
    </MemoryRouter>,
  );

describe("NotificationCenterSettings", () => {
  beforeEach(() => {
    state = baseState(ALL_ON);
  });

  test("renders the three groups: channels, event rules, timing", () => {
    const html = render();
    expect(html).toContain("Channels");
    expect(html).toContain("Email Notifications");
    expect(html).toContain("Push Notifications");
    expect(html).toContain("Event rules");
    expect(html).toContain("Low Stock Alert");
    expect(html).toContain("New Order Notification");
    expect(html).toContain("When they arrive");
    expect(html).toContain("Quiet Hours Start");
    expect(html).toContain("Notification Digest Mode");
  });

  test("with a channel on, the event rules are switchable", () => {
    const html = render();
    expect(html).not.toContain("<fieldset disabled");
  });

  test("with no channel on, the event rules are disabled and the page says why", () => {
    state = baseState({
      ...ALL_ON,
      "notifications.email_enabled": false,
      "notifications.push_enabled": false,
    });
    const html = render();
    expect(html).toContain("<fieldset disabled");
    expect(html).toContain("No channel is on");
  });

  test("links to the personal preferences instead of duplicating their editor", () => {
    const html = render();
    // The real personal page is /settings/notifications (App.jsx:275); the old
    // /settings/my-account/notifications address never existed and 404'd (map D8).
    expect(html).toContain('href="/settings/notifications"');
    expect(html).not.toContain("/settings/my-account/notifications");
  });

  test("the save button is disabled until something changes", () => {
    // The `disabled` attribute itself, rendered as disabled="" — not the Tailwind
    // `disabled:` variant classes every button carries in its class list.
    const saveButton = (html) => {
      const m = html.match(/<button[^>]*data-testid="notification-center-save"[^>]*>/);
      expect(m).not.toBeNull();
      return m[0];
    };
    expect(saveButton(render())).toContain('disabled=""');
    state = baseState(ALL_ON);
    state.dirty = true;
    expect(saveButton(render())).not.toContain('disabled=""');
  });
});
