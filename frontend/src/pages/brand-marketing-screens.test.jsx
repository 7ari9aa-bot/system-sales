// @vitest-environment jsdom
// Brand Marketing screens + eval fixes: four new tabs inside the one
// workspace, full approval preview, per-item week decisions, Arabic
// statuses/errors, chat single-send, tab aria, 48px touch targets.
// The apparel-gate suite below renders the real page with a mocked API:
// source assertions alone let a deep link fire marketing calls for a
// non-apparel (or not-yet-known) shop, so the gate is proven by calls.
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const src = readFileSync(path.resolve(__dirname, "./BrandMarketing.jsx"), "utf8");

const mockApi = vi.fn();
const mockUseAuth = vi.fn();
vi.mock("@/lib/api", () => ({ api: (...args) => mockApi(...args) }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: (...args) => mockUseAuth(...args) }));

const { default: BrandMarketing } = await import("./BrandMarketing.jsx");
const { clearApplicationPlanGateCache } = await import(
  "@/hooks/useApplicationPlanGate"
);

describe("brand marketing screens", () => {
  it("has library/brand/insights/accounts tabs in the same workspace", () => {
    for (const tab of ["library", "brand", "insights", "accounts"]) {
      expect(src).toContain(`["${tab}"`);
    }
    for (const path of [
      "/marketing/workspace/library",
      "/marketing/workspace/brand-brain",
      "/marketing/workspace/insights",
      "/marketing/workspace/accounts",
    ]) {
      expect(src).toContain(path);
    }
    expect(src).toContain('role="tablist"');
    expect(src).toContain('role="tab"');
    expect(src).toContain("aria-selected");
  });

  it("approval preview shows image/price/stock/channel/account/time/CTA", () => {
    for (const needle of [
      "p.caption", "p.price", "p.stock_count", "channelAr(t.channel)",
      "t.account_name", "p.scheduled_at", "p.cta", "t.images",
    ]) {
      expect(src).toContain(needle);
    }
    expect(src).toContain("سبب التعديل");
    expect(src).toContain("متأكد إنك هترفض البوست ده");
  });

  it("week decisions are per item and empty plans say why", () => {
    expect(src).toContain("item_decisions: itemDecisions");
    expect(src).toContain("أوافق على العنصر");
    expect(src).toContain("مش هنوافق على خطة فاضية");
  });

  it("studio is real, statuses Arabic, ambiguous warned", () => {
    expect(src).toContain('a.kind === "rendered"');
    expect(src).toContain("النتيجة مش مؤكدة");
    expect(src).toContain("ما تعيدش النشر");
    expect(src).toContain("متجدول");
    expect(src).toContain("اتنشر");
  });

  it("accounts: revocable grants + A0-A3 step-up, assistant never upgrades", () => {
    expect(src).toContain("assistant-grants");
    expect(src).toContain("step_up_confirmed: true");
    expect(src).toContain("مش قابلة للمنح");
  });

  it("chat single-send, aria-live, dir auto, honest draft promise", () => {
    expect(src).toContain("sendingRef");
    expect(src).toContain('aria-live="polite"');
    expect(src).toContain('dir="auto"');
    expect(src).toContain("طابور موافقتك");
    expect(src).toContain("اتسجل بس");
  });

  it("errors Arabic only, empty states have CTAs, touch targets 48px", () => {
    expect(src).toContain("errorAr");
    expect(src).toContain("/cashier/products/new");
    expect(src).not.toContain('href="/products/new"');
    expect(src).toContain("/settings/channels");
    expect(src).toContain("min-h-12");
    expect(src).toContain("min-w-12");
    expect(src).not.toContain("�");
  });

  it("approved posts have a scheduling path (no dead end after approval)", () => {
    expect(src).toContain("queue?status=approved");
    expect(src).toContain("/schedule`");
    expect(src).toContain("جدول البوست");
    expect(src).toContain("معتمدة ومستنية الجدولة");
    expect(src).toContain('data.mode !== "on"');
    expect(src).toContain("datetime-local");
  });
});

describe("brand marketing routing / flag-off", () => {
  it("deep-link tab comes from subpath or ?tab=, unknown falls back not 404", () => {
    expect(src).toContain("tabFromPath");
    expect(src).toContain('"brand-brain": "brand"');
  });
  it("flag-off is one clear screen with modern links, not a generic 404", () => {
    expect(src).toContain("errorStatus === 404");
    expect(src).toContain("لسه ما اتفعّلتش هنا");
    expect(src).toContain('to="/website"');
    expect(src).toContain('to="/dashboard"');
  });
});

describe("brand marketing apparel-only gate", () => {
  it("sidebar entry exists only for apparel", () => {
    const sidebar = readFileSync(
      path.resolve(__dirname, "../components/dashboard/Sidebar.jsx"),
      "utf8",
    );
    expect(sidebar).toContain('activeApp?.vertical === "apparel"');
    expect(sidebar).toContain('to: "/brand-marketing"');
    expect(sidebar).toContain("تسويق البراند");
    // Plan gate: locked apparel goes to the plans page with lock + plan name.
    expect(sidebar).toContain("marketingGate.locked");
    expect(sidebar).toContain("marketingGate.billingUrl");
    expect(sidebar).toContain("planLabel: marketingGate.label");
    expect(sidebar).toContain('data-testid="sidebar-brand-marketing-plan"');
  });
});

describe("brand marketing apparel gate (rendered, mocked API)", () => {
  const SCREEN_TABS = ["library", "brand", "insights", "accounts", "studio"];
  const workspace = {
    profile: null, queue_count: 0, week_plan: null, readiness: {}, mode: "shadow",
  };

  const authAs = (activeApp) =>
    mockUseAuth.mockReturnValue({ activeApp, isLoadingAuth: false });

  const page = (entry) => (
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/brand-marketing/*" element={<BrandMarketing />} />
        <Route path="/brand-marketing" element={<BrandMarketing />} />
      </Routes>
    </MemoryRouter>
  );

  const subscriptionFor = (code) => ({
    plan: { code },
    entitled_applications:
      code === "business" || code === "enterprise"
        ? ["retail.core", "growth.marketing"]
        : ["retail.core"],
    application_plans: {
      "growth.marketing": { code: "business", name: "Business" },
    },
  });
  const mockSubscription = (code) =>
    mockApi.mockImplementation(async (path) => {
      if (path === "/billing/subscription") return subscriptionFor(code);
      if (path === "/marketing/workspace") return workspace;
      if (path.startsWith("/marketing/workspace/queue")) return { items: [] };
      return { assets: [], templates: [], counts: {}, empty: true };
    });

  beforeEach(() => {
    vi.clearAllMocks();
    clearApplicationPlanGateCache();
    mockSubscription("business");
  });
  afterEach(() => cleanup());

  it.each(SCREEN_TABS)(
    "non-apparel deep link /brand-marketing/%s fires no marketing API call",
    async (tab) => {
      authAs({ id: "a2", vertical: "retail" });
      render(page(`/brand-marketing/${tab}`));
      expect(await screen.findByText(/الصفحة غير موجودة/)).toBeTruthy();
      expect(mockApi).not.toHaveBeenCalled();
    },
  );

  it.each(SCREEN_TABS)(
    "activeApp null deep link /brand-marketing/%s fires no marketing API call",
    async (tab) => {
      authAs(null);
      render(page(`/brand-marketing/${tab}`));
      expect(await screen.findByText(/اختار المحل الأول/)).toBeTruthy();
      expect(screen.getByRole("link", { name: /اختار المحل/ }).getAttribute("href"))
        .toBe(`/choose-app?returnTo=${encodeURIComponent(`/brand-marketing/${tab}`)}`);
      expect(mockApi).not.toHaveBeenCalled();
    },
  );

  it("apparel deep link loads the workspace and its screen", async () => {
    authAs({ id: "a1", vertical: "apparel" });
    render(page("/brand-marketing/library"));
    await waitFor(() =>
      expect(mockApi).toHaveBeenCalledWith("/marketing/workspace/library"));
    expect(mockApi).toHaveBeenCalledWith("/marketing/workspace");
    expect(await screen.findByRole("tab", { name: "المكتبة" })).toBeTruthy();
  });

  it("calls start only once apparel is proven (null -> apparel)", async () => {
    authAs(null);
    const { rerender } = render(page("/brand-marketing/insights"));
    expect(await screen.findByText(/اختار المحل الأول/)).toBeTruthy();
    expect(mockApi).not.toHaveBeenCalled();
    authAs({ id: "a1", vertical: "apparel" });
    rerender(page("/brand-marketing/insights"));
    await waitFor(() =>
      expect(mockApi).toHaveBeenCalledWith("/marketing/workspace/insights"));
  });

  it.each(["starter", "pro"])(
    "%s apparel deep link is plan-locked: business named, plans link, no marketing API",
    async (code) => {
      mockSubscription(code);
      authAs({ id: "a1", vertical: "apparel" });
      render(page("/brand-marketing/chat"));
      expect(await screen.findByText(/مش داخل خطتك الحالية/)).toBeTruthy();
      expect(screen.getByTestId("brand-marketing-required-plan").textContent)
        .toBe("الأعمال");
      expect(screen.getByRole("link", { name: /شوف الخطط/ }).getAttribute("href"))
        .toBe("/settings/plans");
      const marketingCalls = mockApi.mock.calls.filter(([path]) =>
        String(path).startsWith("/marketing/"),
      );
      expect(marketingCalls).toEqual([]);
      expect(mockApi).toHaveBeenCalledWith("/billing/subscription");
    },
  );

  it("enterprise apparel deep link opens normally", async () => {
    mockSubscription("enterprise");
    authAs({ id: "a1", vertical: "apparel" });
    render(page("/brand-marketing/chat"));
    await waitFor(() =>
      expect(mockApi).toHaveBeenCalledWith("/marketing/workspace"));
    expect(screen.queryByText(/مش داخل خطتك الحالية/)).toBeNull();
  });

  it("unknown subscription fires no marketing API and claims no plan", async () => {
    mockApi.mockRejectedValue(new Error("network"));
    authAs({ id: "a1", vertical: "apparel" });
    render(page("/brand-marketing/chat"));
    expect(await screen.findByText(/مش قادرين نتأكد من خطة محلك/)).toBeTruthy();
    expect(screen.queryByText(/الأعمال/)).toBeNull();
    const marketingCalls = mockApi.mock.calls.filter(([path]) =>
      String(path).startsWith("/marketing/"),
    );
    expect(marketingCalls).toEqual([]);
  });

  it("403 on load is not blamed on edit permission: plan or permission, with plans link", async () => {
    authAs({ id: "a1", vertical: "apparel" });
    mockApi.mockImplementation(async (path) => {
      if (path === "/billing/subscription") return subscriptionFor("business");
      throw Object.assign(new Error("forbidden"), { status: 403 });
    });
    render(page("/brand-marketing"));
    expect(await screen.findByText(/مش داخل خطتك أو صلاحيتك/)).toBeTruthy();
    expect(screen.queryByText(/صلاحيتك للعرض بس/)).toBeNull();
    expect(screen.getByRole("link", { name: /شوف الخطط/ }).getAttribute("href"))
      .toBe("/settings/plans");
  });
});
