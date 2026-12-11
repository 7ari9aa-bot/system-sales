import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live6-b profile/settings guards", () => {
  it("no agent/shortcuts tiles or shortcut dialog in any profile card/menu", () => {
    const card = read("./components/dashboard/ProfileCard.jsx");
    const layout = read("./components/settings/SettingsLayout.jsx");
    for (const src of [card, layout]) {
      expect(src).not.toContain("account.card.shortcuts");
      expect(src).not.toContain("اختصارات المفاتيح");
      expect(src).not.toContain('id: "agent"');
      expect(src).not.toContain('id: "shortcuts"');
    }
    expect(card).not.toContain("PROFILE_SHORTCUTS");
    expect(card).toContain("روابط سريعة");
  });

  it("logout is not in the settings sidebar account menu", () => {
    const layout = read("./components/settings/SettingsLayout.jsx");
    expect(layout).not.toContain("LogOut");
    expect(layout).toContain('navigate("/settings/account")');
    expect(layout).toContain("collisionPadding={12}");
  });

  it("membership count is absent while closure state loads", () => {
    const src = read("./components/settings/AccountClosureCard.jsx");
    expect(src).toContain("{state != null ? (");
    expect(src).not.toContain("state?.memberships ?? 0");
  });

  it("disabled settings buttons are muted, not green", () => {
    expect(read("./components/settings/ui/SettingsButton.jsx")).toContain(
      'props.disabled && "bg-muted text-muted-foreground',
    );
  });

  it("shop: currency warning, default open week, branches consistency", () => {
    const shop = read("./pages/settings/redesign/ShopSettings.jsx");
    const hours = read("./pages/settings/redesign/workingHours.js");
    expect(shop).toContain('role="note"');
    expect(shop).toContain("rd.shop.currencyConfirm");
    expect(hours).toContain("export function defaultWeek()");
    expect(hours).toContain('open: "09:00", close: "22:00"');
    expect(shop).toContain("branches.length > 1");
  });

  it("service worker shell cache was bumped so stale profile cards purge", () => {
    expect(read("../public/sw.js")).toContain("fihrist-shell-v3");
  });
});
