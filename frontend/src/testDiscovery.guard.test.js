import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Test discovery guard: Vitest only includes src/**/*.test.{js,jsx} and
// Playwright only owns e2e/*.spec.js. A test file named outside those
// patterns (a .spec.js under src, a .test.ts, a _test.js) would sit in
// the repo looking like coverage while never running — the cheapest
// kind of false confidence. Fail instead, at the moment it is added.
function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    return entry.isDirectory() ? walk(full) : [full];
  });
}

describe("test discovery", () => {
  it("every test-like file under src matches the Vitest include pattern", () => {
    const src = path.join(process.cwd(), "src");
    const offenders = walk(src)
      .map((file) => path.relative(src, file))
      .filter((rel) => /\.(test|spec)\.[a-z]+$|_test\.[a-z]+$/.test(rel))
      .filter((rel) => !/\.test\.(js|jsx)$/.test(rel));
    expect(offenders, "rename to *.test.js(x) or move to e2e/ for Playwright").toEqual([]);
  });

  it("guard tests say what they guard in their describe name", () => {
    const src = path.join(process.cwd(), "src");
    const unnamed = walk(src)
      .filter((file) => file.endsWith(".guard.test.js") || file.endsWith(".guard.test.jsx"))
      .filter((file) => !/(describe|test|it)\(\s*["'`][^"'`]{8,}["'`]/.test(readFileSync(file, "utf8")))
      .map((file) => path.relative(src, file));
    expect(unnamed, "give the guard a describe name that says what it protects").toEqual([]);
  });
});
