import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("crash root guards", () => {
  it("SW runtime-caches hashed assets and awaits shell puts", () => {
    const sw = read("../public/sw.js");
    expect(sw).toContain("fihrist-assets-v1");
    expect(sw).toContain('url.pathname.startsWith("/assets/")');
    expect(sw).toContain("cache.put(SHELL_URL, copy)).then(() => response)");
  });
  it("heal guard is per chunk and clears shell caches", () => {
    const b = read("./components/GuardianErrorBoundary.jsx");
    expect(b).toContain("chunk === lastChunk");
    expect(b).toContain('startsWith("fihrist-shell-")');
    const html = read("../index.html");
    expect(html).toContain("parts[1]===asset");
  });
  it("GET network failures retry once (backend restart window)", () => {
    expect(read("./lib/api.js")).toContain("netRetry");
  });
});
