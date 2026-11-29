// @vitest-environment node
import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { APPAREL_SCREENS, canonicalApparelPath } from "./screens";

const frontend = path.resolve(__dirname, "../../../");
const appSource = fs.readFileSync(path.join(frontend, "src/applications/apparel/App.jsx"), "utf8");
const shellSource = fs.readFileSync(path.join(frontend, "src/applications/apparel/components/ApparelShell.jsx"), "utf8");
const rootSource = fs.readFileSync(path.join(frontend, "src/App.jsx"), "utf8");

/** The screens `App.jsx` actually mounts, read the way the router reads them. */
const mounted = [...appSource.matchAll(/<Route path="([^"]+)"/g)]
  .map((match) => match[1])
  .filter((p) => p !== "*");

describe("the application's own screens", () => {
  it("lists exactly the routes the application mounts", () => {
    expect([...APPAREL_SCREENS].sort()).toEqual([...new Set(mounted)].sort());
  });

  it("promises the canonical path only for a screen it really draws", () => {
    expect(canonicalApparelPath("/apparel/products")).toBe("/apparel/products");
    expect(canonicalApparelPath("/apparel/products/new")).toBe("/apparel/products/new");
    expect(canonicalApparelPath("/apparel/dashboard")).toBe("/apparel/dashboard");
    // شاشات مش بتاعة التطبيق: تفضل على مسارها الحقيقي بدل وعد بمسار بيقع على wildcard.
    // الحملات بقت شاشة بتملكها التطبيق بعد ما اتبنت على /marketing/campaigns.
    expect(canonicalApparelPath("/apparel/marketing")).toBe("/apparel/marketing");
    expect(canonicalApparelPath("/apparel/inbox")).toBeNull();
    expect(canonicalApparelPath("/apparel/assistant")).toBeNull();
    expect(canonicalApparelPath("/products")).toBeNull();
  });
});

describe("the application's own shell", () => {
  it("is the frame the apparel routes are mounted in, not the platform dashboard", () => {
    expect(appSource).toContain("<ApparelShell>");
    // المساران بيتركّبوا بره DashboardLayout في App.jsx الجذر.
    // المسار القانوني بيقع بين ProtectedRoute و DashboardLayout، يعني شقيق للغلاف العام مش جواه.
    const guarded = rootSource.indexOf("<Route element={<ProtectedRoute />}>");
    const apparelRoute = rootSource.indexOf('path="/apparel/*"', guarded);
    const dashboardLayout = rootSource.indexOf("<Route element={<DashboardLayout />}>");
    expect(guarded).toBeGreaterThan(0);
    expect(apparelRoute).toBeGreaterThan(guarded);
    expect(dashboardLayout).toBeGreaterThan(apparelRoute);
  });

  it("recognises the canonical work surfaces as fixed-height, like the legacy ones", () => {
    expect(shellSource).toContain("(apparel|cashier)");
    expect(shellSource).toContain("pos|returns|exchanges");
  });
});
