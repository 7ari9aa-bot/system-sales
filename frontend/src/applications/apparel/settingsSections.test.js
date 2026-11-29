import { describe, expect, it } from "vitest";
import { apparelSettingsRows } from "@/applications/apparel/settingsSections";

describe("apparel settings rows", () => {
  it("returns null while the server has not answered", () => {
    expect(apparelSettingsRows(undefined)).toBeNull();
    expect(apparelSettingsRows(null)).toBeNull();
  });

  it("joins a server slug with the label and the page the Settings Center draws", () => {
    const rows = apparelSettingsRows(["store", "catalog", "purchasing"]);
    expect(rows.map((row) => row.slug)).toEqual(["store", "catalog", "purchasing"]);
    for (const row of rows) {
      expect(row.labelKey).toMatch(/^settings\.nav\./);
      expect(row.to).toMatch(/^\/settings\//);
    }
  });

  it("drops a slug with no page instead of drawing a dead link", () => {
    expect(apparelSettingsRows(["catalog", "not-a-section"])).toEqual([
      expect.objectContaining({ slug: "catalog" }),
    ]);
  });

  it("keeps an empty answer empty rather than opening everything", () => {
    expect(apparelSettingsRows([])).toEqual([]);
  });
});
