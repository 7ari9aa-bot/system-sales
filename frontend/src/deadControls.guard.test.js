/**
 * Dead-control guard (review team 1, 2026-12-08): controls that look
 * actionable must land somewhere real. Each assertion below was a live
 * dead end on main 6a41760f. Source-level, like the settings manifest
 * tests that read App.jsx — these are wiring facts, not rendering facts.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const srcRoot = path.dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(path.join(srcRoot, rel), "utf8");

describe("no dead controls (review team 1)", () => {
  it("catalog Excel import links go to the cashier import route, not the 404 /inventory/import", () => {
    const page = read("cashier/components/products/ProductsCatalogPage.jsx");
    expect(page).not.toContain('to="/inventory/import"');
    expect(page).toContain('to="/cashier/inventory/import"');
  });

  it("dashboard AI-orders card stays in the app instead of leaving for the marketing /ai page", () => {
    const pulse = read("components/dashboard/sections/BusinessPulse.jsx");
    expect(pulse).not.toContain('to="/ai"');
    expect(pulse).toContain('to="/sales-assistant"');
  });

  it("help menu items land where their labels promise", () => {
    const header = read("components/dashboard/Header.jsx");
    const items = header.match(/const HELP_ITEMS = \[([\s\S]*?)\];/)[1];
    // Shortcuts is a real dialog now (UX Part 2 #13), not a route dump:
    // the item carries no destination and selecting it opens the list.
    expect(items).toContain('id: "shortcuts", icon: Keyboard');
    expect(items).not.toContain('id: "shortcuts", to:');
    expect(header).toContain("setShortcutsOpen(true)");
    expect(header).toContain("SHORTCUTS.map");
    // Nothing dumps the user on /settings or the account-settings redirect:
    // "Support page" opens the real support page, "Contact support" lands
    // on its contact section (id="contact" in pages/fhrist/Support.jsx),
    // not a bare mailto. (The settings item itself legitimately goes to
    // /settings.)
    expect(items).not.toContain('id: "docs", to: "/settings"');
    expect(items).not.toContain("/settings/security");
    expect(items).toContain('to: "/support"');
    expect(items).toContain('to: "/support#contact"');
    expect(items).not.toContain("mailto:");
  });

  it("workspace-unavailable notice sends the owner to choose one of their apps", () => {
    const notice = read("components/dashboard/WorkspaceUnavailableNotice.jsx");
    expect(notice).not.toContain("/settings/workspace/data");
    expect(notice).toContain('to="/choose-app"');
  });

  it("billing usage link goes to the usage page, not the dropped billing/usage redirect", () => {
    const panels = read("components/settings/BillingPanels.jsx");
    expect(panels).not.toContain('to="/settings/billing/usage"');
    expect(panels).toContain('to="/settings/usage"');
  });

  it("marketing demo filter/edit buttons act instead of sitting dead (both copies)", () => {
    for (const rel of ["components/fihrist/Shared.jsx", "pages/Fihrist.jsx"]) {
      const text = read(rel);
      // No bare demo-filter / muted Edit button without a handler.
      expect(text, rel).not.toMatch(/<button className="demo-filter"[^>]*>/);
      expect(text, rel).not.toMatch(/<button className="muted">/);
    }
  });

  it("app switcher follows the dashboard language, not the marketing locale key", () => {
    const switcher = read("components/dashboard/AppSwitcher.jsx");
    // Dashboard language lives in salesos.lang via I18nProvider; fh_locale is
    // the marketing/auth key, so an English dashboard got Arabic labels here.
    expect(switcher).not.toContain("fh_locale");
    expect(switcher).toMatch(/useI18n|useOptionalLang/);
    // The switcher is a section of the profile card now (HAMED,
    // 2026-12-08), rendered as Radix menu items: the profile trigger
    // carries aria-haspopup and Radix owns Escape/close-on-select.
    // It lives in ProfileCard.jsx (Sidebar only mounts the card).
    expect(switcher).toContain("DropdownMenuItem");
    const profile = read("components/dashboard/ProfileCard.jsx");
    expect(profile.indexOf("<AppSwitcher")).toBeGreaterThan(
      profile.indexOf("<DropdownMenuContent"),
    );
    expect(profile.match(/<AppSwitcher/g)).toHaveLength(1);    const card = read("components/dashboard/ProfileCard.jsx");
    expect(card.indexOf("<AppSwitcher")).toBeGreaterThan(
      card.indexOf("<DropdownMenuContent"),
    );
    expect(card.match(/<AppSwitcher/g)).toHaveLength(1);
    expect(read("components/dashboard/Sidebar.jsx")).toContain("<ProfileCard");
  });

  it("icon-only close buttons carry an accessible name", () => {
    for (const rel of [
      "components/inbox/ChannelContactDrawer.jsx",
      "components/inbox/ChannelEmojiStickerPicker.jsx",
    ]) {
      const text = read(rel);
      // Every onClose icon button is labelled; none is a bare <X> button.
      const bare = text.match(/<button[^>]*onClick=\{onClose\}[^>]*>\s*<X/g) || [];
      for (const tag of bare) expect(tag, rel).toContain("aria-label");
    }
  });

  it("voice dismiss badge and notification demo close have a 44px hit area", () => {
    const voice = read("voice/FloatingVoiceCall.jsx");
    const dismiss = voice.match(/data-testid="floating-voice-circle-dismiss"[\s\S]*?className="([^"]+)"/)[1];
    const circle = voice.match(/data-testid="floating-voice-circle"[\s\S]*?className="([^"]+)"/)[1];
    // The real property, not one spelling of it: the badge plus its ::after
    // expansion is a >= 44x44 target, and that target does not cover the
    // circle's centre (a uniform -inset expansion did, so tapping/dragging
    // the circle hit dismiss instead). Tailwind spacing unit = 4px.
    const tokens = dismiss.split(/\s+/);
    const spacing = (token) => Number(token.match(/-([0-9]+(?:\.[0-9]+)?)$/)[1]) * 4;
    const find = (re) => tokens.find((t) => re.test(t));
    const badgeW = spacing(find(/^w-/));
    const badgeH = spacing(find(/^h-/));
    const circleW = spacing(circle.split(/\s+/).find((t) => /^w-/.test(t)));
    const circleH = spacing(circle.split(/\s+/).find((t) => /^h-/.test(t)));
    // ::after offset per side: negative (after:-top-5) expands the hit box,
    // zero/positive (after:bottom-0) does not.
    const expand = (side) => {
      const token = find(new RegExp(`^after:-?(?:${side}|inset)-`));
      if (!token) return 0;
      return token.startsWith("after:-") ? spacing(token) : -spacing(token);
    };
    // Badge position inside the circle's wrapper: -top-1/-right-1.
    const badgeTop = -spacing(find(/^-top-/));
    const badgeRight = circleW + spacing(find(/^-right-/));
    const hit = {
      left: badgeRight - badgeW - expand("left"),
      right: badgeRight + expand("right"),
      top: badgeTop - expand("top"),
      bottom: badgeTop + badgeH + expand("bottom"),
    };
    expect(hit.right - hit.left).toBeGreaterThanOrEqual(44);
    expect(hit.bottom - hit.top).toBeGreaterThanOrEqual(44);
    const centreCovered =
      hit.left <= circleW / 2 && circleW / 2 <= hit.right && hit.top <= circleH / 2 && circleH / 2 <= hit.bottom;
    expect(centreCovered).toBe(false);
    const notif = read("pages/settings/redesign/NotificationsSettings.jsx");
    expect(notif).toMatch(/aria-label=\{t\("ls\.close"\)\}[\s\S]{0,200}min-h-11/);
  });
});
