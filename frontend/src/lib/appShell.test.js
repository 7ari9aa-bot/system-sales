import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { getWorkspaceScope, setWorkspaceScope } from "@/lib/api";
import { shellHasModule, shellModuleCards, shellNavGroups, rememberWorkspace } from "@/lib/appShell";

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

  it("opens a screen on the application's own path when the application draws it", () => {
    const groups = shellNavGroups(SHELL);
    // الشاشة اللي التطبيق بيرسمها بتفتح على /apparel، مش على مسارها القديم.
    expect(groups[0].items[0]).toMatchObject({ to: "/apparel/products", label: "المنتجات" });
    expect(groups[0].items[1].to).toBe("/apparel/products/new");
    expect(groups[1].items[0].to).toBe("/apparel/purchases");
  });

  it("keeps the address the page really lives on when the application does not draw it", () => {
    // صندوق الرسائل مش شاشة بتملكها التطبيق فيفضل على مساره الحقيقي، والحملات بقت شاشة
    // بيملكها التطبيق بعد ما اتبنت على /marketing/campaigns فبتفضل على /apparel/marketing.
    const groups = shellNavGroups(SHELL);
    const integrations = groups.find((group) => group.key === "apparel.customers");
    expect(integrations.items.map((item) => item.to)).toEqual(["/inbox", "/apparel/marketing"]);
  });

  it("leaves out a screen that does not exist yet", () => {
    const groups = shellNavGroups(SHELL);
    const inbox = groups.find((group) => group.key === "apparel.customers");
    expect(inbox.items.map((item) => item.to)).toEqual(["/inbox", "/apparel/marketing"]);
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

describe("shellModuleCards", () => {
  it("gives one card per module, pointing at its first real screen", () => {
    const cards = shellModuleCards(SHELL);
    expect(cards[0]).toMatchObject({
      key: "catalog",
      title: "المنتجات والتصنيفات",
      to: "/apparel/products",
      screens: 2,
    });
    expect(cards.map((card) => card.key)).toEqual(["catalog", "purchasing", "integrations"]);
  });

  it("never sends the owner to a wildcard route", () => {
    const cards = shellModuleCards({
      modules: [
        {
          key: "ai",
          title_ar: "المساعد",
          routes: [
            { path: "/ai/*", title_ar: "المساعد" },
            { path: "/ai/chat", title_ar: "المحادثة", legacy_path: "/sales-assistant" },
          ],
        },
      ],
    });
    expect(cards).toHaveLength(1);
    expect(cards[0].to).toBe("/sales-assistant");
  });

  it("skips a module whose every screen is a wildcard", () => {
    const cards = shellModuleCards({
      modules: [{ key: "ai", title_ar: "المساعد", routes: [{ path: "/ai/*" }] }],
    });
    expect(cards).toEqual([]);
  });

  it("answers in English when the interface is English", () => {
    const cards = shellModuleCards(
      { modules: [{ key: "catalog", title_ar: "المنتجات", title_en: "Catalog", routes: [{ path: "/p" }] }] },
      "en",
    );
    expect(cards[0].title).toBe("Catalog");
  });

  it("draws nothing while the shell is unknown", () => {
    expect(shellModuleCards(null)).toEqual([]);
    expect(shellModuleCards({})).toEqual([]);
  });
});

describe("shellHasModule", () => {
  it("answers yes, no, and not-known-yet differently", () => {
    expect(shellHasModule(SHELL, "catalog")).toBe(true);
    expect(shellHasModule(SHELL, "inventory")).toBe(false);
    // Unknown is not denial: the dashboard must not empty itself before the answer lands.
    expect(shellHasModule(null, "inventory")).toBeNull();
    expect(shellHasModule({}, "inventory")).toBeNull();
  });
});

describe("rememberWorkspace", () => {
  // The scope lives in localStorage, so these tests bring their own storage: this file runs
  // without a DOM and the point here is the rule, not the browser.
  const store = new Map();
  beforeAll(() => {
    globalThis.window = {
      localStorage: {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
        removeItem: (k) => store.delete(k),
        clear: () => store.clear(),
      },
    };
  });
  afterAll(() => {
    delete globalThis.window;
  });
  beforeEach(() => store.clear());

  it("stores the shop the server answered for", () => {
    rememberWorkspace({ workspace_id: "ws-1" });
    expect(getWorkspaceScope().workspaceId).toBe("ws-1");
  });

  it("never overwrites a branch the owner picked", () => {
    setWorkspaceScope({ workspaceId: "chosen" });
    rememberWorkspace({ workspace_id: "other" });
    expect(getWorkspaceScope().workspaceId).toBe("chosen");
  });

  it("does nothing when the answer names no shop", () => {
    rememberWorkspace({ workspace_id: null });
    rememberWorkspace({});
    rememberWorkspace(null);
    expect(getWorkspaceScope().workspaceId).toBe(null);
  });
});
