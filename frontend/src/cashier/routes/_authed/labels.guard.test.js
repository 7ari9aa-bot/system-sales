import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (rel) => readFileSync(new URL(`../../${rel}`, import.meta.url), "utf8");

// Barcode page 100% (2026-12-24): simplified shape, server handoff
// quantities, exact preview geometry. These guards fail if the page
// regresses to ordered quantities or the old cluttered chrome.
describe("barcode page contract", () => {
  const page = read("routes/_authed/labels.jsx");
  const preview = read("components/labels/LabelPreviewDialog.jsx");
  const filters = read("components/labels/LabelFilters.jsx");

  it("pulls quantities from the server handoff, never ordered qty", () => {
    expect(page).toContain("useBarcodeLabels");
    expect(page).toContain("countsFromBarcodeLabels");
    expect(page).not.toContain("countsFromOrder");
    expect(page).toContain('"partially_received"');
  });

  it("is the simplified white model page", () => {
    expect(page).toContain("bg-white");
    expect(page).not.toContain("LedgerStats");
    expect(page).not.toContain("PageHero");
    expect(filters).not.toContain("quickFill");
    expect(filters).toContain("sourceInvoice");
  });

  it("empty category list is a stated, disabled state, not a blank void", () => {
    expect(filters).toContain("noCategories");
    expect(filters).toContain("disabled={noCategories}");
    expect(filters).toContain("lbl.noCategoriesHint");
    // controls share the card width instead of packing to one side
    expect(filters).not.toContain("sm:max-w-md");
    expect(filters).not.toContain("sm:max-w-sm");
  });

  it("preview uses exact label aspect geometry", () => {
    expect(preview).toContain("LABEL_GEOMETRY");
    expect(preview).toContain("aspectRatio");
  });

  it("missing barcodes have an assign path, permission-gated", () => {
    expect(page).toContain("useAssignMissingBarcodes");
    expect(page).toContain("PRODUCTS_WRITE");
  });
});
