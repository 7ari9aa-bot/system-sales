/**
 * المصروفات والموردين كانوا آخر شاشتين كتابة في الكاشير من غير بوابة صلاحية.
 *
 * كل زر «تسجيل مصروف» و«إضافة مورد» كان بيتفتح لأي حد، والحوار بيكمل وياخد 403 في الآخر —
 * نفس عيب F-01 اللي اتصلح في المخزون والمنتجات. الحارس ده بيمسك الرجوع: بيثبت إن الشاشتين
 * بيقروا **نفس** الكود اللي الخادم بيطلبه، وإن الزر بيتعطّل والسبب مكتوب.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const FRONTEND = new URL("../../../../", import.meta.url);
const read = (rel) => readFileSync(new URL(`src/${rel}`, FRONTEND), "utf8");

const expenses = read("cashier/routes/_authed/expenses.jsx");
const suppliers = read("cashier/routes/_authed/suppliers.jsx");
const hook = read("cashier/lib/usePermissions.js");

describe("the expenses screen honours orders:write", () => {
  it("reads the code the expense routes actually require", () => {
    const router = readFileSync(new URL("../backend/app/modules/expenses/router.py", FRONTEND), "utf8");
    expect(router).toContain('require_permission("orders:write")');
    expect(hook).toMatch(/ORDERS_WRITE = "orders:write"/);
    expect(expenses).toMatch(/mayWrite\(access, ORDERS_WRITE\)/);
  });

  it("disables the create button and names the missing permission", () => {
    expect(expenses).toMatch(/disabled=\{[^}]*!canWrite[^}]*\}/);
    expect(expenses).toContain('data-testid={canWrite ? undefined : "expense-create-readonly"}');
    // Plain Arabic, not the raw permission code (audit P1).
    expect(expenses).toContain("اطلب من صاحب المحل يفتح لك صلاحية تسجيل المصروفات");
    expect(expenses).not.toContain("«orders:write»");
  });

  it("refuses the void before it opens the dialog, not after the request", () => {
    // Voiding is inventory:write on the server (VoidCtx), not orders:write.
    expect(expenses).toMatch(/canVoid = mayWrite\(access, INVENTORY_WRITE\)/);
    const guard = expenses.indexOf('if (!canVoid)');
    expect(guard).toBeGreaterThan(-1);
    expect(guard).toBeLessThan(expenses.indexOf("setVoiding(expense)"));
  });
});

describe("the suppliers screen honours inventory:write", () => {
  it("reads the code the purchasing routes actually require", () => {
    const router = readFileSync(new URL("../backend/app/modules/purchasing/router.py", FRONTEND), "utf8");
    expect(router).toContain('require_permission("inventory:write")');
    expect(suppliers).toMatch(/mayWrite\(access, INVENTORY_WRITE\)/);
  });

  it("disables the add button and names the missing permission", () => {
    expect(suppliers).toMatch(/disabled=\{!canWrite\}/);
    expect(suppliers).toContain('data-testid={canWrite ? undefined : "supplier-create-readonly"}');
    expect(suppliers).toContain("اطلب من صاحب المحل يفتح لك صلاحية إضافة الموردين");
    expect(suppliers).not.toContain("«inventory:write»");
  });

  it("refuses a supplier payment before it is sent", () => {
    const payGuard = suppliers.indexOf('if (!mayPurchase(access, "pay")) {\n      toast.error("اطلب من صاحب المحل يفتح لك صلاحية سداد الموردين');
    expect(payGuard).toBeGreaterThan(-1);
    expect(payGuard).toBeLessThan(suppliers.indexOf("paySupplier.mutate"));
  });
});

describe("purchases and supplier returns honour inventory:write (deep-audit D-06)", () => {
  const purchases = read("cashier/routes/_authed/purchases.jsx");
  const returns = read("cashier/routes/_authed/supplier-returns.jsx");

  it("both screens read the code the purchasing routes require", () => {
    expect(purchases).toMatch(/mayPurchase\(access, "write"\)/);
    expect(purchases).toMatch(/mayPurchase\(access, "pay"\)/);
    expect(returns).toMatch(/mayWrite\(access, INVENTORY_WRITE\)/);
    expect(purchases).toContain('data-testid={canWrite ? undefined : "purchase-create-readonly"}');
    expect(returns).toContain('data-testid={canWrite ? undefined : "supplier-return-create-readonly"}');
  });

  it("money/stock decisions confirm first instead of firing on one click (D-13)", () => {
    expect(returns).toContain('setConfirming({ ret: r, action: "accept", acceptedLines: null })');
    const details = read("cashier/components/purchases/PurchaseDetailsDialog.jsx");
    expect(details).toContain('setConfirming("receive")');
    expect(details).toContain('setConfirming("cancel")');
  });

  it("supplier edit is reachable from the table (D-03)", () => {
    const columns = read("cashier/components/suppliers/supplierColumns.jsx");
    expect(columns).toContain("onEdit?.(s)");
    expect(suppliers).toContain("setEditing(supplier)");
  });
});
