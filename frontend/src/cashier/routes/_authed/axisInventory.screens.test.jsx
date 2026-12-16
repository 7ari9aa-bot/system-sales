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
  it("purchases gate create/receive/cancel/pay on inventory:write", () => {
    const page = read("cashier/routes/_authed/purchases.jsx");
    expect(page).toMatch(/mayWrite\(access, INVENTORY_WRITE\)/);
    expect(page).toContain("purchase-create-readonly");
    // create / receive / cancel / pay + partial draft / partial confirm /
    // post draft receipt / cancel draft receipt: every stock-or-money
    // action on the page refuses before it fires.
    expect(page.match(/if \(!canWrite\) return refuseWrite\(\);/g)).toHaveLength(8);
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
  it("PageHero banner stays full-width, solid identity colour (P5: no generated image/gradient)", () => {
    const hero = read("cashier/components/ui-kit/PageHero.jsx");
    expect(hero).toContain("min-h-[132px]");
    expect(hero).toContain("bg-[#33302A]");
    expect(hero).toContain('text-[22px]');
    expect(hero).not.toContain("linear-gradient");
    expect(hero).not.toContain("sm:w-[280px]");
    
    expect(read("cashier/components/ui-kit/LedgerPage.jsx")).toContain("gap-3");
  });
});

describe("full-width banner on every hero page (P5)", () => {
  it("every PageHero page keeps the banner; generated images are gone except protected logs", () => {
    const dir = new URL("src/cashier/routes/_authed/", FRONTEND);
    const files = readdirSync(dir).filter((f) => f.endsWith(".jsx") && !f.includes(".test."));
    const heroFiles = files.filter((f) => read(`cashier/routes/_authed/${f}`).includes("<PageHero"));
    expect(heroFiles.length).toBeGreaterThanOrEqual(10);
    // Sales/returns/exchange logs are protected cashier screens: untouched.
    const protectedLogs = ["sales.index.jsx", "returns.log.jsx", "exchanges.log.jsx"];
    for (const f of heroFiles) {
      if (protectedLogs.includes(f)) continue;
      expect(read(`cashier/routes/_authed/${f}`), f).not.toContain("base44");
    }
    expect(read("cashier/components/labels/LabelsHero.jsx")).not.toContain("base44");
    expect(read("cashier/components/products/ProductsCatalogPage.jsx")).not.toContain("base44");
  });
});
