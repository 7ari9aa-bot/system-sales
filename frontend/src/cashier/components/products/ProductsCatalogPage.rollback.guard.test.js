import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

// HAMED 2026-12-25: products returns to its pre-void-fix state
// (baseline 93f4bf54c, before PR #519). The white fill-screen model
// page and the sidebar orb dock must not creep back onto it; the
// fill shell stays scoped to the approved pages.
describe("products page rollback guard", () => {
  const page = read("./ProductsCatalogPage.jsx");
  const layout = read("../../../components/dashboard/DashboardLayout.jsx");
  const sidebar = read("../../../components/dashboard/Sidebar.jsx");

  it("page is the original hero catalog, not the white-fill model", () => {
    expect(page).toContain("PageHero");
    expect(page).toContain("bg-muted");
    expect(page).not.toContain("--products-shell-offset");
    expect(page).not.toContain("catalog.variantsCount");
  });

  it("shell keeps the pre-fix gutter geometry on products only", () => {
    expect(layout).toContain('const isProductsPage = pathname === "/cashier/products"');
    expect(layout).toContain("md:pr-24 lg:py-8 lg:pl-8 lg:pr-24 lg:pb-28");
    expect(sidebar).toContain('pathname !== "/cashier/products"');
  });
});
