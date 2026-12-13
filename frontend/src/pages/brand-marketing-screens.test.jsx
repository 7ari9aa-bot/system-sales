// Brand Marketing screens + eval fixes: four new tabs inside the one
// workspace, full approval preview, per-item week decisions, Arabic
// statuses/errors, chat single-send, tab aria, 48px touch targets.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./BrandMarketing.jsx", import.meta.url), "utf8");

describe("brand marketing screens", () => {
  it("has library/brand/insights/accounts tabs in the same workspace", () => {
    for (const tab of ["library", "brand", "insights", "accounts"]) {
      expect(src).toContain(`["${tab}"`);
    }
    for (const path of [
      "/marketing/workspace/library",
      "/marketing/workspace/brand-brain",
      "/marketing/workspace/insights",
      "/marketing/workspace/accounts",
    ]) {
      expect(src).toContain(path);
    }
    expect(src).toContain('role="tablist"');
    expect(src).toContain('role="tab"');
    expect(src).toContain("aria-selected");
  });

  it("approval preview shows image/price/stock/channel/account/time/CTA", () => {
    for (const needle of [
      "p.caption", "p.price", "p.stock_count", "channelAr(t.channel)",
      "t.account_name", "p.scheduled_at", "p.cta", "t.images",
    ]) {
      expect(src).toContain(needle);
    }
    expect(src).toContain("سبب التعديل");
    expect(src).toContain("متأكد إنك هترفض البوست ده");
  });

  it("week decisions are per item and empty plans say why", () => {
    expect(src).toContain("item_decisions: itemDecisions");
    expect(src).toContain("أوافق على العنصر");
    expect(src).toContain("مش هنوافق على خطة فاضية");
  });

  it("studio is real, statuses Arabic, ambiguous warned", () => {
    expect(src).toContain('a.kind === "rendered"');
    expect(src).toContain("النتيجة مش مؤكدة");
    expect(src).toContain("ما تعيدش النشر");
    expect(src).toContain("متجدول");
    expect(src).toContain("اتنشر");
  });

  it("accounts: revocable grants + A0-A3 step-up, assistant never upgrades", () => {
    expect(src).toContain("assistant-grants");
    expect(src).toContain("step_up_confirmed: true");
    expect(src).toContain("مش قابلة للمنح");
  });

  it("chat single-send, aria-live, dir auto, honest draft promise", () => {
    expect(src).toContain("sendingRef");
    expect(src).toContain('aria-live="polite"');
    expect(src).toContain('dir="auto"');
    expect(src).toContain("طابور موافقتك");
    expect(src).toContain("اتسجل بس");
  });

  it("errors Arabic only, empty states have CTAs, touch targets 48px", () => {
    expect(src).toContain("errorAr");
    expect(src).toContain("/cashier/products/new");
    expect(src).not.toContain('href="/products/new"');
    expect(src).toContain("/settings/channels");
    expect(src).toContain("min-h-12");
    expect(src).toContain("min-w-12");
    expect(src).not.toContain("�");
  });

  it("approved posts have a scheduling path (no dead end after approval)", () => {
    expect(src).toContain("queue?status=approved");
    expect(src).toContain("/schedule`");
    expect(src).toContain("جدول البوست");
    expect(src).toContain("معتمدة ومستنية الجدولة");
    expect(src).toContain('data.mode !== "on"');
    expect(src).toContain("datetime-local");
  });
});

describe("brand marketing routing / flag-off", () => {
  it("deep-link tab comes from subpath or ?tab=, unknown falls back not 404", () => {
    expect(src).toContain("tabFromPath");
    expect(src).toContain('"brand-brain": "brand"');
  });
  it("flag-off is one clear screen with modern links, not a generic 404", () => {
    expect(src).toContain("errorStatus === 404");
    expect(src).toContain("لسه ما اتفعّلتش هنا");
    expect(src).toContain('to="/website"');
    expect(src).toContain('to="/dashboard"');
  });
});

describe("brand marketing apparel-only gate", () => {
  it("non-apparel shops get no marketing API call and no shell", () => {
    expect(src).toContain('activeApp.vertical !== "apparel"');
    expect(src).toContain("apparelOnlyBlocked");
    expect(src).toContain("if (!apparelOnlyBlocked) load()");
  });
  it("sidebar entry exists only for apparel", () => {
    const sidebar = readFileSync(
      new URL("../components/dashboard/Sidebar.jsx", import.meta.url),
      "utf8",
    );
    expect(sidebar).toContain('activeApp?.vertical === "apparel"');
    expect(sidebar).toContain('to: "/brand-marketing"');
    expect(sidebar).toContain("تسويق البراند");
  });
});
