import { describe, expect, test } from "vitest";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("live5-c guards", () => {
  test("plan prices use Latin numerals", () => {
    const s = read("../../../lib/markets.js");
    expect(s).toContain("ar-EG-u-nu-latn");
    expect(s).not.toMatch(/localeAr: 'ar-[A-Z]+'/);
  });
  test("current plan option is disabled in change select", () => {
    const s = read("../../../components/settings/BillingPanels.jsx");
    expect(s).toContain("disabled={Boolean(isCurrent)}");
  });
  test("notifications settings show loading state", () => {
    const s = read("./NotificationsSettings.jsx");
    expect(s).toContain('data-testid="rd-notif-loading"');
    expect(s).toContain("store.loading || !store.loaded");
  });
});
