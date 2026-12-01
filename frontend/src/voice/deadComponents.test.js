import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** مكوّنات مسجّلة بقرار: موجودة في الشجرة، ومفيش حد بيستوردها، وده مكتوب بسبب.
 *
 *  الحارس مش بيمنع المكوّن الميت، بيمنع إنه يفضل ميت من غير قرار: أول ما حد يستورده
 *  الاختبار يفشل ويجبره يمسح السطر (بقى حي) أو يسيب القرار مكتوب.
 *  ممنوع حذف كود، فالتسجيل هنا هو البديل.
 */
export const DEAD_COMPONENTS = {
  "VoiceCallPanel.jsx": {
    decision: "left in the tree, not wired",
    reason:
      "the call screen is VoiceScreen (portalled to body); this panel was the first in-composer " +
      "version and the owner's uploaded scene replaced it. Kept because the project rule is " +
      "never to delete code, and recorded here so it cannot quietly become live code again.",
    recorded: "2026-12-01",
  },
};

const ROOT = new URL("./..", import.meta.url).pathname;

function sourceFiles(dir, found = []) {
  for (const entry of readdirSync(dir)) {
    if (["node_modules", "dist", "coverage", ".git"].includes(entry)) continue;
    const full = join(dir, entry);
    const stat = statSync(full);
    if (stat.isDirectory()) sourceFiles(full, found);
    else if (/\.(jsx?|mjs)$/.test(entry)) found.push(full);
  }
  return found;
}

describe("dead components carry a written decision", () => {
  it("records a reason and a date for every entry", () => {
    for (const [name, entry] of Object.entries(DEAD_COMPONENTS)) {
      expect(entry.reason.length, `${name} has no reason`).toBeGreaterThan(40);
      expect(entry.decision, `${name} has no decision`).toBeTruthy();
      expect(entry.recorded).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    }
  });

  it("has no importer for a component recorded as dead", () => {
    const files = sourceFiles(ROOT).filter(
      (file) => !file.endsWith("deadComponents.test.js") && !/\.test\.jsx?$/.test(file),
    );
    for (const name of Object.keys(DEAD_COMPONENTS)) {
      const stem = name.replace(/\.jsx?$/, "");
      const importers = files.filter((file) => {
        const text = readFileSync(file, "utf8");
        return new RegExp(`from\\s+["'][^"']*${stem}["']`).test(text);
      });
      // لو ظهر مستورد واحد، المكوّن بقى حي: امسح السطر أو اكتب قرار جديد.
      expect(importers.map((f) => f.replace(ROOT, ""))).toEqual([]);
    }
  });
});
