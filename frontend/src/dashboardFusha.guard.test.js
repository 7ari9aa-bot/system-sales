import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { colloquialStrings } from "../scripts/msa-audit.mjs";

// HAMED (2026-12-16): every dashboard page is reviewed as if it were the
// only page, and product copy is formal Arabic only. This guard locks the
// sweep in: dashboard surfaces (inbox and cashier designs are out of this
// round's scope, as are the public marketing pages) must carry no
// colloquial UI strings. «يعني» is formal Arabic, so the audit's hit on
// «ماذا يعني هذا الرقم؟» is the one allowed false positive.
const ROOTS = [
  "src/pages/brandMarketing",
  "src/pages/settings",
  "src/apparel",
  "src/components/dashboard",
  "src/components/analytics",
  "src/products",
];
const FILES = [
  "src/pages/Home.jsx",
  "src/pages/Customers.jsx",
  "src/pages/Analytics.jsx",
  "src/pages/AnalyticsDetail.jsx",
  "src/pages/analyticsShared.jsx",
  "src/pages/Notifications.jsx",
  "src/pages/SalesAssistant.jsx",
  "src/pages/OwnerConsole.jsx",
  "src/pages/Websites.jsx",
  "src/pages/DraftCarts.jsx",
  "src/pages/DraftCheckout.jsx",
  "src/pages/SetupChecklist.jsx",
  "src/pages/ChooseApp.jsx",
  "src/pages/NewApp.jsx",
];

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) walk(path, out);
    else if (/\.jsx?$/.test(entry) && !/\.test\./.test(entry)) out.push(path);
  }
  return out;
}

describe("dashboard formal-Arabic guard", () => {
  it("no colloquial UI strings on dashboard surfaces", () => {
    const files = [...FILES, ...ROOTS.flatMap((root) => walk(root))];
    const offenders = [];
    for (const file of files) {
      const hits = colloquialStrings(readFileSync(file, "utf8")).filter(
        (hit) => hit !== "ماذا يعني هذا الرقم؟" && hit !== "مين غير", // search synonym, never rendered
      );
      if (hits.length) offenders.push(`${file}: ${hits.join(" | ")}`);
    }
    expect(offenders).toEqual([]);
  });
});
