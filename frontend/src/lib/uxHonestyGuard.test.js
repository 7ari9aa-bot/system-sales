/**
 * UX honesty guard (review team 1) — prevention for the copy/flow defects
 * this round fixed, so they cannot quietly come back:
 *  - reports never render invented numbers (no hardcoded top products,
 *    retention rates, peak hours or channel shares presented as the shop's);
 *  - the owner PIN is never called the cashier's PIN (there is no
 *    per-cashier PIN in the backend);
 *  - coming-soon apps never promise an email nobody sends;
 *  - owner-facing channel copy never says Webhook/API (HAMED's rule:
 *    API keys/webhooks are never shown to the owner);
 *  - Arabic nav labels are Arabic.
 */
import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import ar from "./i18n/ar.js";

const here = dirname(fileURLToPath(import.meta.url));
const read = (rel) => readFileSync(join(here, rel), "utf8");
// Comments may explain a removal; only shipped code/copy is guarded.
const code = (rel) =>
  read(rel)
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");

describe("reports show only the shop's real numbers", () => {
  const analytics = code("../pages/Analytics.jsx");
  test("no hardcoded top products / retention / peak-hour figures", () => {
    for (const invented of [
      "قميص كتان كلاسيك",
      "41.8%",
      "aov * 2.4",
      "58%",
      "netSales * 0.55",
      "netSales * 0.35",
      "يرفع نسبة إتمام الشراء بنسبة 30%",
    ]) {
      expect(analytics).not.toContain(invented);
    }
  });
});

describe("one name per concept: the PIN belongs to the owner", () => {
  test("setup checklist + staff page + search index never say cashier PIN", () => {
    for (const rel of [
      "../pages/SetupChecklist.jsx",
      "../pages/settings/redesign/StaffSettings.jsx",
      "../pages/settings/redesign/searchEntries.shopStaff.js",
      "../components/settings/redesign/settingsSearchIndex.js",
    ]) {
      const src = code(rel);
      expect(src, rel).not.toContain("رقم الكاشير السري");
      expect(src, rel).not.toContain("ليفتح كل كاشير ورديته برقمه");
      expect(src, rel).not.toContain("يدخل برقمه السري الخاص");
    }
  });
});

describe("coming-soon honesty", () => {
  test("no launch-email promise without a notify mechanism", () => {
    expect(code("../components/auth/VerticalCardGrid.jsx")).not.toContain(
      "سنرسل لك بريداً عند الإطلاق",
    );
  });
});

describe("owner-facing channel copy is plain shop Arabic", () => {
  test("no Webhook/API jargon in the Arabic channel strings", () => {
    for (const key of [
      "channels.copyWebhook",
      "channels.terminal",
      "channels.footer",
      "channels.webhook.receiving",
      "channels.webhook.awaitingFirst",
      "channels.webhook.serverSetup",
      "settings.channels.webhook",
      "settings.channels.dataSync.desc",
    ]) {
      expect(ar[key] || "", key).not.toMatch(/webhook|الويب هوك|API|Callback|App Secret|Verify Token/i);
    }
  });
  test("Arabic nav labels contain Arabic", () => {
    for (const key of ["nav.salesAssistant", "nav.aiAnalysis"]) {
      expect(ar[key], key).toMatch(/[؀-ۿ]/);
    }
  });
});

describe("settings search jumps land on real routes", () => {
  test("no entry route still carries a literal :param placeholder", async () => {
    const { settingsSearchEntries } = await import(
      "../components/settings/redesign/settingsSearchIndex.js"
    );
    for (const entry of settingsSearchEntries) {
      expect(entry.route, entry.id).not.toContain(":");
    }
  });
});

describe("one spelling per name (settings-quality D22/D26)", () => {
  test("Arabic dictionary says إنستجرام and فهرست, never the other spellings", () => {
    const values = Object.values(ar).join("\n");
    expect(values).not.toContain("إنستغرام");
    expect(values).not.toContain("فيهرست");
    expect(values).toContain("إنستجرام");
  });
  test("channels/notifications pages carry no misspelling in shipped copy", () => {
    for (const rel of [
      "../pages/settings/redesign/ChannelsSettings.jsx",
      "../pages/settings/redesign/NotificationsSettings.jsx",
      "../pages/settings/redesign/NotificationSoundPicker.jsx",
    ]) {
      const src = code(rel);
      expect(src, rel).not.toContain("إنستغرام");
      expect(src, rel).not.toContain("فيهرست");
    }
  });
});
