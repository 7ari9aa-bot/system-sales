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
    expect(expenses).toContain("orders:write");
  });

  it("refuses the void before it opens the dialog, not after the request", () => {
    const guard = expenses.indexOf('if (!canWrite)');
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
    expect(suppliers).toContain("inventory:write");
  });

  it("refuses a supplier payment before it is sent", () => {
    const payGuard = suppliers.indexOf('if (!canWrite) {\n      toast.error("سداد المورد');
    expect(payGuard).toBeGreaterThan(-1);
    expect(payGuard).toBeLessThan(suppliers.indexOf("paySupplier.mutate"));
  });
});
