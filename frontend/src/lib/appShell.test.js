import { describe, expect, it } from "vitest";
import { shellNavGroups } from "@/lib/appShell";

const SHELL = {
  application: "apparel",
  title_ar: "FIHRIST للملابس",
  modules: [
    {
      key: "catalog",
      title_ar: "المنتجات والتصنيفات",
      application: "apparel",
      application_title_ar: "FIHRIST للملابس",
      routes: [
        { path: "/apparel/products", title_ar: "المنتجات", legacy_path: "/products" },
        { path: "/apparel/products/new", title_ar: "منتج جديد", legacy_path: "/products/new" },
      ],
    },
    {
      key: "purchasing",
      title_ar: "المشتريات والموردون",
      application: "apparel.purchasing",
      application_title_ar: "المشتريات والموردون",
      routes: [{ path: "/apparel/purchases", title_ar: "المشتريات", legacy_path: "/supply-chain" }],
    },
    {
      key: "integrations",
      title_ar: "التكاملات",
      application: "apparel.customers",
      application_title_ar: "العملاء والرسائل",
      routes: [
        { path: "/apparel/inbox", title_ar: "صندوق الرسائل", legacy_path: "/inbox" },
        { path: "/apparel/marketing", title_ar: "الحملات", legacy_path: "/marketing/*" },
      ],
    },
  ],
};

describe("shellNavGroups", () => {
  it("keeps one heading per bought application, in shell order", () => {
    const groups = shellNavGroups(SHELL);
    expect(groups.map((group) => group.key)).toEqual([
      "apparel",
      "apparel.purchasing",
      "apparel.customers",
    ]);
    expect(groups[0].title).toBe("FIHRIST للملابس");
    expect(groups[1].title).toBe("المشتريات والموردون");
  });

  it("routes a menu item to the path the running frontend serves", () => {
    const groups = shellNavGroups(SHELL);
    expect(groups[0].items[0]).toMatchObject({ to: "/products", label: "المنتجات" });
    expect(groups[1].items[0].to).toBe("/supply-chain");
  });

  it("leaves out a screen that does not exist yet", () => {
    const groups = shellNavGroups(SHELL);
    const inbox = groups.find((group) => group.key === "apparel.customers");
    expect(inbox.items.map((item) => item.to)).toEqual(["/inbox"]);
  });

  it("returns nothing rather than guessing when the shell is empty", () => {
    expect(shellNavGroups(null)).toEqual([]);
    expect(shellNavGroups({})).toEqual([]);
    expect(shellNavGroups({ modules: [] })).toEqual([]);
  });

  it("drops a group whose modules carry no screens", () => {
    const groups = shellNavGroups({
      modules: [{ key: "ai", application: "apparel.ai_support", routes: [] }],
    });
    expect(groups).toEqual([]);
  });
});
