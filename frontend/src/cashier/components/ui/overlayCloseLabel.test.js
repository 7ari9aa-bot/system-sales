/**
 * الواجهة عربي، وقارئ الشاشة كان بينطق «Close» إنجليزي على كل زر إغلاق في كل نافذة.
 *
 * النص ده مش مرئي، فأي مراجعة بصرية بتعدّيه — واللي بيستخدم قارئ الشاشة هو اللي بيسمعه.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const files = {
  "cashier dialog": "cashier/components/ui/dialog.jsx",
  "shared dialog": "components/ui/dialog.jsx",
  "shared sheet": "components/ui/sheet.jsx",
};

const read = (rel) => readFileSync(new URL(`../../../${rel}`, import.meta.url), "utf8");

describe("overlay close buttons speak Arabic", () => {
  for (const [name, rel] of Object.entries(files)) {
    it(`${name} names its close control in Arabic`, () => {
      const src = read(rel);
      expect(src).toContain('<span className="sr-only">إغلاق</span>');
      expect(src).not.toContain('<span className="sr-only">Close</span>');
    });
  }
});
