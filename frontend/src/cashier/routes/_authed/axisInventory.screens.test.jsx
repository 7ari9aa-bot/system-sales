/**
 * Axis-inventory P0 guards: supplier edit reachable, write gates on
 * purchases / supplier-returns / catalog archive / season markdown, honest
 * CSV labels, cash-return copy truth, barcode format honoured, photo retry.
 */
import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";

const FRONTEND = new URL("../../../../", import.meta.url);
const read = (rel) => readFileSync(new URL(`src/${rel}`, FRONTEND), "utf8");

describe("supplier edit is reachable", () => {
  it("row action opens the existing edit dialog, gated by inventory:write", () => {
    const columns = read("cashier/components/suppliers/supplierColumns.jsx");
    const page = read("cashier/routes/_authed/suppliers.jsx");
    expect(columns).toContain("supplier-edit-");
    expect(columns).toContain("onEdit?.(s)");
    expect(page).toContain("setEditing(supplier)");
    expect(page).toContain("canWrite,");
  });
});

describe("write gates match the server", () => {
  it("purchases gate write and pay separately (legacy inventory:write implies both)", () => {
    const page = read("cashier/routes/_authed/purchases.jsx");
    expect(page).toMatch(/mayPurchase\(access, "write"\)/);
    expect(page).toMatch(/mayPurchase\(access, "pay"\)/);
    expect(page).toContain("purchase-create-readonly");
    // Every stock action refuses on write, every money action on pay,
    // before it fires.
    expect(page.match(/refuseWrite\(\)/g).length).toBeGreaterThanOrEqual(8);
    expect(page.match(/refusePay\(\)/g).length).toBeGreaterThanOrEqual(3);
  });

  it("supplier returns gate create and accept/reject on inventory:write", () => {
    const page = read("cashier/routes/_authed/supplier-returns.jsx");
    const columns = read("cashier/components/supplier-returns/supplierReturnColumns.jsx");
    expect(page).toContain("supplier-return-create-readonly");
    expect(columns).toContain("busyId === r.id || !canWrite");
  });

  it("catalog gates add/import/archive on products:write", () => {
    const page = read("cashier/components/products/ProductsCatalogPage.jsx");
    expect(page).toMatch(/mayWrite\(access, PRODUCTS_WRITE\)/);
    expect(page).toContain("catalog-add-product-readonly");
    expect(page).toContain("disabled={!canWrite} title={writeTitle}");
  });

  it("season markdown gates on pos:override (backend ProfitGate)", () => {
    const page = read("cashier/routes/_authed/inventory.index.jsx");
    expect(page).toMatch(/mayWrite\(access, POS_OVERRIDE\)/);
    expect(page).toContain("season-markdown-readonly");
  });
});

describe("honest labels and copy", () => {
  it("CSV exports are labelled CSV, not Excel", () => {
    for (const rel of [
      "cashier/routes/_authed/purchases.jsx",
      "cashier/routes/_authed/supplier-returns.jsx",
      "cashier/routes/_authed/inventory.index.jsx",
    ]) {
      const page = read(rel);
      expect(page).toContain("تصدير ملف CSV");
      expect(page).not.toContain("تصدير ملف Excel");
    }
  });

  it("cash supplier-return copy says the money enters the drawer", () => {
    const page = read("cashier/routes/_authed/supplier-returns.jsx");
    expect(page).not.toContain("لا يدخل أي درج");
    expect(page).toContain("دخلت درج الوردية عند القبول");
  });

  it("expenses disabled button explains loading / no categories", () => {
    const page = read("cashier/routes/_authed/expenses.jsx");
    expect(page).toContain("جارٍ تحميل تصنيفات المصروفات");
    expect(page).toContain("لا توجد تصنيفات مصروفات بعد");
  });
});

describe("barcode format setting is honoured", () => {
  it("labels read print.barcode_format and pass it to the encoder", () => {
    expect(read("cashier/lib/useBarcodeFormat.js")).toContain("print.barcode_format");
    expect(read("cashier/components/labels/LabelPreviewDialog.jsx")).toContain("format={format}");
    expect(read("cashier/components/products/BarcodeLabelsDialog.jsx")).toContain("format={format}");
    const bars = read("cashier/components/ui-kit/BarcodeBars.jsx");
    expect(bars).toContain('format === "code128"');
    expect(bars).toContain('format === "upc_a"');
  });

  it("QR is offered and the label renderer honours it", () => {
    const settings = read("pages/settings/redesign/AdvancedBarcodeSettings.jsx");
    expect(settings).toContain('value: "qr"');
    expect(read("cashier/components/ui-kit/BarcodeBars.jsx")).toContain('format === "qr"');
  });
});

describe("product editor photo retry and cancel", () => {
  it("retry uses the just-created product id, cancel confirms", () => {
    const editor = read("cashier/components/products/ProductEditor.jsx");
    expect(editor).toContain("createdProductId");
    expect(editor).toContain("product?.id ?? createdProductId");
    expect(editor).toContain("window.confirm");
  });
});

describe("no-gaps ledger shell", () => {
  it("PageHero image fills the whole top banner like the old production version", () => {
    const hero = read("cashier/components/ui-kit/PageHero.jsx");
    expect(hero).toContain("h-[150px]");
    expect(hero).toContain("absolute inset-0 h-full w-full");
    expect(hero).toContain("rgba(51,50,46,0.88)");
    expect(hero).not.toContain("bg-black/60");
    expect(hero).not.toContain("sm:w-[280px]");
    expect(hero).toContain("<Image");
    
    expect(read("cashier/components/ui-kit/LedgerPage.jsx")).toContain("gap-3");
  });
});

describe("header images on every hero page", () => {
  it("every PageHero usage passes an image (HAMED: images on many pages)", () => {
    const dir = new URL("src/cashier/routes/_authed/", FRONTEND);
    const files = readdirSync(dir).filter((f) => f.endsWith(".jsx") && !f.includes(".test."));
    const heroFiles = files.filter((f) => read(`cashier/routes/_authed/${f}`).includes("<PageHero"));
    expect(heroFiles.length).toBeGreaterThanOrEqual(10);
    for (const f of heroFiles) {
      expect(read(`cashier/routes/_authed/${f}`), f).toMatch(/<PageHero[^>]*image=/s);
    }
    // Barcode is a white model page too (2026-12-24): hero image shrunk/
    // integrated in the header, no dark PageHero, no stats strip.
    const labels = read("cashier/routes/_authed/labels.jsx");
    expect(labels).toContain("src={HERO_IMAGE}");
    expect(labels).not.toContain("<PageHero");
    expect(labels).not.toContain("LedgerStats");
    // Products is a white model page (2026-12-24): its hero image is
    // shrunk/integrated light in the page itself, not the dark PageHero.
    const products = read("cashier/components/products/ProductsCatalogPage.jsx");
    expect(products).toContain("src={HERO_IMAGE}");
    expect(products).not.toContain("<PageHero");
  });
});
