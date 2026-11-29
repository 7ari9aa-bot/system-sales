/**
 * The rule this file enforces: the interface is built on what the backend actually serves.
 *
 * `docs/FUNDAMENTALS.md` §1 says no screen, field or button may exist without an endpoint
 * behind it. A wrong path is not a typo the customer forgives: it is a 404 they read as "the
 * system is broken". Three of those were live when this test was written — the categories panel
 * asking for `/catalog/categories` when the route is `/categories`, the apparel options panel
 * asking for `/catalog/apparel/options` when the route is `/apparel/options`, and a
 * resolve-by-barcode call against an endpoint that was never built.
 *
 * The lock is the backend's own OpenAPI (`desktop/openapi.lock.json`), committed on purpose so
 * this check needs no database and no server. Regenerate it when the API changes.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const here = path.dirname(fileURLToPath(import.meta.url));
const repo = path.resolve(here, "../../..");
const lock = JSON.parse(fs.readFileSync(path.join(repo, "desktop/openapi.lock.json"), "utf8"));

const norm = (p) => p.replace(/\{[^}]+\}/g, "{}");
const served = Object.keys(lock.spec.paths ?? {}).map((p) => norm(p.replace(/^\/api\/v1/, "")));

/** Every .js/.jsx file the product ships, tests excluded. */
function sourceFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...sourceFiles(full));
    else if (/\.(js|jsx)$/.test(entry.name) && !/\.test\./.test(entry.name)) out.push(full);
  }
  return out;
}

/**
 * The paths the frontend sends.
 *
 * A path is read as its static prefix: everything before the first interpolation. A template
 * that ends in `${id}` is judged by the part the backend has to recognise, which is the part
 * that can be wrong. Local string constants are substituted first, because `api(`${BASE}/x`)`
 * is a real call and must not be skipped as "unknown".
 */
export function sentPaths() {
  const paths = new Map();
  for (const file of sourceFiles(path.join(repo, "frontend/src"))) {
    const src = fs.readFileSync(file, "utf8");
    const consts = new Map();
    for (const m of src.matchAll(/(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*[`"']([^`"']*)[`"']/g)) {
      consts.set(m[1], m[2]);
    }
    for (const m of src.matchAll(/\bapi(?:Url)?\(\s*([`"'])([\s\S]*?)\1/g)) {
      let p = m[2];
      for (const [name, value] of consts) {
        if (!value.includes("$")) p = p.split("${" + name + "}").join(value);
      }
      const cut = p.indexOf("${");
      if (cut >= 0) p = p.slice(0, cut);
      p = p.split("?")[0].replace(/\/+$/, "");
      if (!p.startsWith("/") || p === "/") continue;
      if (!paths.has(p)) paths.set(p, new Set());
      paths.get(p).add(path.relative(repo, file));
    }
  }
  return paths;
}

describe("frontend <-> backend contract", () => {
  it("the lock is loaded and carries the whole API (guards a vacuous pass)", () => {
    expect(served.length).toBeGreaterThan(500);
    expect(served).toContain("/categories");
    expect(served).toContain("/apparel/options");
  });

  it("reads a real number of call sites", () => {
    expect(sentPaths().size).toBeGreaterThan(120);
  });

  it("sends no path the backend does not serve", () => {
    const orphans = [...sentPaths().entries()]
      .filter(([p]) => !served.some((route) => route === p || route.startsWith(p + "/") || p.startsWith(route.replace(/\{\}/g, "")) && route.replace(/\{\}/g, "").length > 1))
      .map(([p, files]) => `${p}  <-  ${[...files].join(", ")}`);
    expect(orphans).toEqual([]);
  });
});
