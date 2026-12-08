import { describe, expect, it, vi } from "vitest";
vi.setConfig({ testTimeout: 20000 });
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

// Prevention (Review Team 3): /ai became the PUBLIC assistant page (F20) and
// the cashier lives under /cashier/*. Internal dashboard links to "/ai" eject
// the owner onto marketing; "/inventory/import" matches no route (404).
const SRC = new URL("..", import.meta.url).pathname;
function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}
describe("internal links stay inside the app", () => {
  it("no dashboard/cashier link targets /ai or bare /inventory/*", () => {
    const bad = [];
    for (const file of walk(SRC)) {
      if (!/\.(js|jsx)$/.test(file) || /\.test\./.test(file)) continue;
      const rel = file.replace(SRC, "");
      if (/^(pages\/fhrist|pages\/Fihrist|lib\/blog|content)\//.test(rel) || rel === "App.jsx") continue;
      const src = readFileSync(file, "utf8");
      for (const m of src.matchAll(/(?:to|href)\s*=\s*["'](\/ai|\/inventory\/[^"']*)["']/g)) {
        bad.push(`${rel}: ${m[1]}`);
      }
    }
    expect(bad).toEqual([]);
  });
});
