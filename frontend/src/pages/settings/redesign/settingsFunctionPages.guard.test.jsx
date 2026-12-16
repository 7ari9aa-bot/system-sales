/**
 * Guard (HAMED, 2026-12-16): shop/general/account settings are independent
 * function pages with no crowding, formal Arabic only.
 *
 * - Every shop/account function has its own route and nav entry; owner-only
 *   functions are marked as such.
 * - The shop page no longer stacks folded sections (inventory/purchasing/
 *   catalog/policies/approvals/history/advanced were folds on one page).
 * - The account page no longer stacks every section on one page, and
 *   security is NOT under account: it is its own area (/settings/security,
 *   PR #378) so there is exactly one security home.
 * - No dialect fallback copy survives in the shop/account page sources:
 *   product UI text is formal Arabic (فصحى) only.
 */
import fs from "node:fs";
import path from "node:path";
import { describe, expect, test } from "vitest";
import { SHOP_FUNCTION_PAGES } from "./ShopSettings";
import { ACCOUNT_FUNCTION_PAGES } from "./AccountSettings";

const here = path.dirname(new URL(import.meta.url).pathname);
const read = (name) => fs.readFileSync(path.join(here, name), "utf8");

describe("shop function pages", () => {
  test("each function has its own independent route", () => {
    expect(SHOP_FUNCTION_PAGES.map((p) => p.to)).toEqual([
      "/settings/shop",
      "/settings/shop/hours",
      "/settings/shop/branches",
      "/settings/shop/inventory",
      "/settings/shop/purchasing",
      "/settings/shop/catalog",
      "/settings/shop/policies",
      "/settings/approvals",
      "/settings/activity",
      "/settings/registry",
      "/settings/shop/backup",
    ]);
    const ownerOnly = SHOP_FUNCTION_PAGES.filter((p) => p.ownerOnly).map((p) => p.id);
    expect(ownerOnly).toEqual(["approvals", "history", "advanced", "backup"]);
  });

  test("no folded sections crowd the shop page any more", () => {
    const shop = read("ShopSettings.jsx");
    expect(shop).not.toContain("FoldedSection");
    expect(shop).not.toContain("SettingsHomeFolds");
    expect(shop).not.toContain("PendingApprovalsSection");
  });
});

describe("account function pages", () => {
  test("account keeps profile + closure; security is its own area", () => {
    expect(ACCOUNT_FUNCTION_PAGES.map((p) => p.to)).toEqual([
      "/settings/account",
      "/settings/security",
      "/settings/account/closure",
    ]);
  });

  test("no folded sections or security forms crowd the account page", () => {
    const account = read("AccountSettings.jsx");
    expect(account).not.toContain("FoldedSection");
    expect(account).not.toContain("rd-password-current");
    expect(account).not.toContain("SignedInDevicesCard");
    expect(account).not.toContain("ApprovalPolicySection");
  });
});

describe("formal Arabic only in shop/account page copy", () => {
  const DIALECT = [
    "مش هنحفظ", "جرّب تاني", "حاول تاني", "شغالة", "اقفلها", "تشيل صورة",
    "ابعت الكود", "نزّل الأكواد", "الأكواد دي", "مش هتظهر", "الجهاز ده",
    "هترجع لشاشة", "زي ما هي", "مين غيّر", "طلبات مستنية", "مش هتتنفذ",
    "كلمة السر لازم", "رقم تليفون صحيح", "الأجهزة التانية", "هيبان مقفول",
    "تحفظ كده", "كلّم الدعم", "عشان ما نمسحش", "جرّب تاني", "اتبعت طلب",
    "مستني الاعتماد", "لسه شغالة",
  ];
  test.each([
    "ShopSettings.jsx",
    "AccountSettings.jsx",
    "SettingsHomeSections.jsx",
    "SettingsFunctionNav.jsx",
    "workingHours.js",
    "../../../components/settings/redesign/ApprovalPolicySection.jsx",
  ])("%s carries no dialect fallback copy", (file) => {
    const src = read(file);
    for (const phrase of DIALECT) {
      expect(src, `${file} still says «${phrase}»`).not.toContain(phrase);
    }
  });
});
