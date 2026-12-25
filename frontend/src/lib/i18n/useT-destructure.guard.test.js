import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";

// useT()/useOptionalT() return the translator function itself.
// `const { t } = useT()` destructures a function, leaving t undefined and
// crashing the page on first render (production /cashier/sales, 2026-12-09).
test("i18n hook shape: no component destructures useT/useOptionalT", () => {
  const root = join(process.cwd(), "src");
  const offenders = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.(jsx?|tsx?)$/.test(name) && !name.includes(".test.")) {
        const src = readFileSync(path, "utf8");
        if (/const\s*\{\s*t\s*\}\s*=\s*use(Optional)?T\(\)/.test(src)) offenders.push(path);
      }
    }
  };
  walk(root);
  expect(offenders).toEqual([]);
});
