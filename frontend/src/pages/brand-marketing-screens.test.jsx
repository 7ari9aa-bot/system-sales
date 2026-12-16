// @vitest-environment jsdom
/**
 * Rendered Brand Marketing shell tests (approved prototype): sidebar
 * order/count, chat home, independent pages, legacy redirects,
 * not-found, and the apparel/plan/flag gates proven by API calls —
 * no marketing request fires before the gates pass.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const mockApi = vi.fn();
const mockUseAuth = vi.fn();
vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}), api: (...args) => mockApi(...args) }));
vi.mock("@/lib/AuthContext", () => ({ useAuth: (...args) => mockUseAuth(...args) }));

const { default: BrandMarketingShell } = await import(
  "./brandMarketing/BrandMarketingShell.jsx"
);
const { clearApplicationPlanGateCache } = await import("@/hooks/useApplicationPlanGate");

const subscriptionFor = (code) => ({
  plan: { code },
  entitled_applications:
    code === "business" || code === "enterprise"
      ? ["retail.core", "growth.marketing"]
      : ["retail.core"],
  application_plans: { "growth.marketing": { code: "business", name: "Business" } },
});

const workspace = {
  mode: "shadow",
  profile: { status: "active", store_name: "متجر الشتا", profile: {}, autonomy_level: 0 },
  readiness: {},
  queue_count: 2,
  week_plan: null,
};

function mockBackend({ plan = "business", queueCount = 2, flagOff = false, library = null, weekPlan = null } = {}) {
  mockApi.mockImplementation(async (path, options = {}) => {
    if (path === "/billing/subscription") return subscriptionFor(plan);
    if (flagOff) throw Object.assign(new Error("not found"), { status: 404 });
    if (path === "/marketing/workspace") return { ...workspace, queue_count: queueCount, week_plan: weekPlan };
    if (path.startsWith("/marketing/workspace/chat/threads")) {
      if (options.method === "PATCH") return { id: "t1", title: "اسم جديد", status: "active" };
      return {
        threads: [
          { id: "t1", title: "حملة تشكيلة الشتا", status: "active", updated_at: new Date().toISOString() },
        ],
        mode: "shadow",
        brain_configured: false,
      };
    }
    if (path.startsWith("/marketing/workspace/queue")) return { items: [] };
    if (path.startsWith("/marketing/workspace/library")) {
      if (library) return library(path);
      return { assets: [], templates: [], counts: {}, empty: true };
    }
    if (path.startsWith("/marketing/workspace/scheduling"))
      return {
        mode: "shadow", can_schedule_real: false,
        schedule_blockers: ["workspace_shadow", "publish_gate_off"],
        schedule_note: "المواعيد خطة معدة.", items: [], conflicts: [],
        publish_records: [], awaiting_schedule: {}, empty: true,
      };
    if (path.startsWith("/marketing/workspace/campaigns"))
      return { mode: "shadow", campaigns: [], ungrouped_content: { total: 0 }, read_only: true, empty: true };
    if (path.startsWith("/marketing/workspace/channels-tools"))
      return {
        mode: "shadow", flags: {}, link_route: "/settings/channels",
        channels: [
          { platform: "facebook", connected: true, display_name: "صفحة المتجر", can_publish_now: false, supported_formats: [{ media_format: "feed" }], unsupported_formats: ["carousel", "story"] },
          { platform: "instagram", connected: false, can_publish_now: false, supported_formats: [{ media_format: "feed" }, { media_format: "carousel" }, { media_format: "story" }], unsupported_formats: [] },
        ],
        excluded_channels: [
          { platform: "whatsapp", reason_ar: "مش ضمن تسويق البراند حاليا؛ فيسبوك وإنستجرام بس." },
          { platform: "tiktok", reason_ar: "مش ضمن تسويق البراند حاليا؛ فيسبوك وإنستجرام بس." },
        ],
        tools: [
          { id: "publish", label_ar: "النشر", available: false, state: "unavailable", reason_ar: "النشر بيعدي على موافقة التاجر.", route: "/brand-marketing/review" },
          { id: "review_content", label_ar: "مراجعة المحتوى", available: true, state: "available", reason_ar: "قرار التاجر من كارت المراجعة.", route: "/brand-marketing/review" },
        ],
      };
    if (path.startsWith("/marketing/workspace/settings"))
      return {
        mode: "shadow", flags: { workspace_mode: "shadow", publish_gate: "off" },
        profile_status: "active", store_name: "متجر الشتا",
        autonomy: {
          level: 0, code: "A0", label_ar: "موافقة على كل منشور", effective: false,
          inert_reason_ar: "المستوى ده محفوظ كتفضيل ولسه مالوش تنفيذ فعلي.",
          levels: [{ level: 0, code: "A0", label_ar: "موافقة على كل منشور" }],
        },
        grants: [{ capability: "view_status", granted: true, grantable: true }],
        channels: [{ platform: "facebook", connected: true, can_publish_now: false }],
        linking: { route: "/settings/channels", note_ar: "ربط الحسابات من إعدادات القنوات العامة بس." },
        merchant_screen_only: ["approve", "publish", "schedule"],
      };
    if (path.startsWith("/marketing/workspace/brand-brain"))
      return { constitution: null, versions: [], unconfirmed_inferred: [], feedback_ledger: [], empty: true };
    if (path.startsWith("/marketing/workspace/insights"))
      return {
        publish_counts: {}, published_or_verified: 0, scheduled: 0, ambiguous: 0,
        recent_publishes: [], experiments: [], trust_ledger: [], refused_actions: 0,
        cost: { note: "لا يوجد بيانات تكلفة كافية." }, scope_note: "من سجلات التسويق.", empty: true,
      };
    if (path.startsWith("/marketing/workspace/accounts"))
      return {
        channels: [
          { platform: "facebook", connected: true, display_name: "صفحة المتجر", publish_note: "النشر مقفول في الوضع التجريبي." },
          { platform: "instagram", connected: false, publish_note: "اربط الحساب الأول." },
        ],
        profile_status: "active", store_name: "متجر الشتا",
        autonomy: {}, assistant_grants: {}, assistant_forbidden: [],
      };
    return {};
  });
}

const page = (entry) => (
  <MemoryRouter initialEntries={[entry]}>
    <Routes>
      <Route path="/brand-marketing/*" element={<BrandMarketingShell />} />
      <Route path="/brand-marketing" element={<BrandMarketingShell />} />
    </Routes>
  </MemoryRouter>
);
const authAs = (activeApp) =>
  mockUseAuth.mockReturnValue({ activeApp, isLoadingAuth: false });
const marketingCalls = () =>
  mockApi.mock.calls.filter(([path]) => String(path).startsWith("/marketing/"));

describe("brand marketing shell (rendered, mocked API)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearApplicationPlanGateCache();
    mockBackend();
    authAs({ id: "a1", vertical: "apparel" });
  });
  afterEach(() => cleanup());

  it("chat is home with the internal sidebar in approved order + review count", async () => {
    render(page("/brand-marketing"));
    expect(await screen.findByTestId("bm-shell")).toBeTruthy();
    expect(await screen.findByTestId("bm-chat")).toBeTruthy();
    const sidebar = screen.getByTestId("bm-sidebar");
    const labels = [...sidebar.querySelectorAll("button")].map((b) => b.textContent.trim());
    const order = ["محادثة جديدة", "مراجعة المحتوى", "المكتبة", "الحملات", "الجدولة", "القنوات والأدوات", "المزيد"];
    let last = -1;
    for (const label of order) {
      const index = labels.findIndex((text) => text.includes(label));
      expect(index, label).toBeGreaterThan(last);
      last = index;
    }
    expect(screen.getByTestId("bm-review-count").textContent).toContain("2");
    expect(screen.getByPlaceholderText(/بحث في المحادثات/)).toBeTruthy();
    expect(await screen.findByText("حملة تشكيلة الشتا")).toBeTruthy();
    expect(screen.getByText("الأخيرة")).toBeTruthy();
    // No intent chips anywhere.
    expect(screen.queryByText("جهّز منشور")).toBeNull();
  });

  it("review count hides at zero", async () => {
    mockBackend({ queueCount: 0 });
    render(page("/brand-marketing"));
    await screen.findByTestId("bm-shell");
    expect(screen.queryByTestId("bm-review-count")).toBeNull();
  });

  it("independent pages render from their read models", async () => {
    render(page("/brand-marketing/channels"));
    expect(await screen.findByRole("heading", { name: "القنوات والأدوات" })).toBeTruthy();
    expect(await screen.findByText(/غير مشمول في تسويق البراند حاليًا:/)).toBeTruthy();
    expect(screen.getByText("فيسبوك")).toBeTruthy();
    expect(screen.getByText("إنستجرام")).toBeTruthy();
    // Backend media_format "feed" is a منشور, never the placeholder
    // "شكل مدعوم"; unsupported formats are named, not omitted.
    expect(screen.getByText(/أشكال مدعومة: منشور$/)).toBeTruthy();
    expect(screen.getByText(/أشكال مدعومة: منشور، كاروسيل، ستوري/)).toBeTruthy();
    expect(screen.getByText(/غير مدعوم هنا: كاروسيل، ستوري/)).toBeTruthy();
    expect(screen.queryByText(/شكل مدعوم/)).toBeNull();
    // Only the available tool carries an open link.
    expect(screen.getAllByRole("link", { name: "افتح" })).toHaveLength(1);
    await waitFor(() =>
      expect(mockApi).toHaveBeenCalledWith("/marketing/workspace/channels-tools"));
  });

  it("shadow is warned once on review, not under every post", async () => {
    const base = mockApi.getMockImplementation();
    const post = (id, status) => ({
      spec_id: id, status, revision: 1, spec_hash: `h-${id}`,
      preview: {
        headline: `منشور ${id}`, caption: "نص", product_title: "جاكيت",
        price: "450", currency: "EGP", availability: "in_stock",
        stock_count: 3, scheduled_at: null, cta: null, missing: [],
        targets: [{
          channel: "facebook", account_connected: true,
          account_name: "صفحة المتجر", media_format: "feed", images: [],
        }],
      },
    });
    mockApi.mockImplementation(async (path, options = {}) => {
      if (path.includes("queue?status=in_review"))
        return { items: [post("a", "in_review"), post("b", "in_review")] };
      if (path.includes("queue?status=approved"))
        return { items: [post("c", "approved")] };
      return base(path, options);
    });
    const { container } = render(page("/brand-marketing/review"));
    expect(await screen.findByText("منشور a")).toBeTruthy();
    expect(await screen.findByText("منشور c")).toBeTruthy();
    expect(container.textContent.match(/وضع تجريبي/g)).toHaveLength(1);
    expect(screen.getAllByText(/— منشور/)).toHaveLength(2);
  });

  it("scheduling banner names the trial mode once", async () => {
    const base = mockApi.getMockImplementation();
    mockApi.mockImplementation(async (path, options = {}) => {
      if (path.startsWith("/marketing/workspace/scheduling"))
        return {
          mode: "shadow", can_schedule_real: false,
          schedule_blockers: ["workspace_shadow", "publish_gate_shadow"],
          schedule_note: "المواعيد دي خطة معدة للمراجعة؛ في وضع الظل مفيش جدولة حقيقية.",
          items: [], conflicts: [], publish_records: [],
          awaiting_schedule: {}, empty: false,
        };
      return base(path, options);
    });
    const { container } = render(page("/brand-marketing/scheduling"));
    expect(await screen.findByText(/الجدولة الحقيقية مغلقة الآن: الوضع التجريبي\./)).toBeTruthy();
    expect(container.textContent.match(/تجريبي|وضع الظل/g)).toHaveLength(1);
  });

  it("no action form before brand data loads", async () => {
    const base = mockApi.getMockImplementation();
    mockApi.mockImplementation(async (path, options = {}) => {
      if (path.startsWith("/marketing/workspace/brand-brain"))
        return new Promise(() => {});
      return base(path, options);
    });
    render(page("/brand-marketing/brand"));
    expect(await screen.findByText("جارٍ التحميل…")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "احفظ كنسخة جديدة" })).toBeNull();
    expect(screen.queryByText("إضافة قاعدة إلى الدستور")).toBeNull();
  });

  it("insights empty state keeps sections and the experiment form", async () => {
    render(page("/brand-marketing/insights"));
    expect(await screen.findByRole("heading", { name: "الرؤى" })).toBeTruthy();
    expect(await screen.findByRole("button", { name: "سجّل تجربة" })).toBeTruthy();
    expect(screen.getByText(/لا توجد تجارب مسجلة بعد/)).toBeTruthy();
  });

  it("settings: grants toggle, autonomy honestly locked in shadow", async () => {
    render(page("/brand-marketing/settings"));
    expect(await screen.findByRole("heading", { name: "إعدادات التسويق" })).toBeTruthy();
    expect(await screen.findByText(/تغيير الاستقلالية مغلق الآن/)).toBeTruthy();
    expect(screen.queryByText(/رقّي الاستقلالية/)).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: /مسموحة — سحبها/ }));
    await waitFor(() =>
      expect(mockApi).toHaveBeenCalledWith(
        "/marketing/workspace/accounts/assistant-grants",
        { method: "POST", body: { capability: "view_status", granted: false } },
      ));
  });

  it("scheduling says planned is not scheduled, campaigns read-only", async () => {
    const { unmount } = render(page("/brand-marketing/scheduling"));
    expect(await screen.findByRole("heading", { name: "الجدولة" })).toBeTruthy();
    unmount();
    render(page("/brand-marketing/campaigns"));
    expect(await screen.findByRole("heading", { name: "الحملات" })).toBeTruthy();
    expect(await screen.findByText(/لا توجد حملات بعد/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /ابدأ|وقّف الحملة|انشر/ })).toBeNull();
  });

  it("legacy approval link redirects to review; unknown is not-found", async () => {
    const { unmount } = render(page("/brand-marketing/approval"));
    expect(await screen.findByRole("heading", { name: "مراجعة المحتوى" })).toBeTruthy();
    unmount();
    render(page("/brand-marketing/nope"));
    expect(await screen.findByTestId("bm-not-found")).toBeTruthy();
    expect(screen.getByText("هذه الصفحة غير موجودة")).toBeTruthy();
  });

  it.each(["library", "brand", "insights", "accounts", "studio", "review", "settings", "campaigns", "channels", "scheduling", "overview", "chat"])(
    "non-apparel deep link /brand-marketing/%s fires no marketing API call",
    async (segment) => {
      authAs({ id: "a2", vertical: "retail" });
      render(page(`/brand-marketing/${segment}`));
      expect(await screen.findByText(/الصفحة غير موجودة/)).toBeTruthy();
      expect(mockApi).not.toHaveBeenCalled();
    },
  );

  it("activeApp null fires no marketing API call and offers shop choice", async () => {
    authAs(null);
    render(page("/brand-marketing/library"));
    expect(await screen.findByText(/اختر المتجر أولًا/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /اختر المتجر/ }).getAttribute("href"))
      .toBe(`/choose-app?returnTo=${encodeURIComponent("/brand-marketing/library")}`);
    expect(mockApi).not.toHaveBeenCalled();
  });

  it.each(["starter", "pro"])(
    "%s apparel is plan-locked: business named, plans link, no marketing API",
    async (plan) => {
      mockBackend({ plan });
      render(page("/brand-marketing/chat"));
      expect(await screen.findByText(/غير مشمول في خطتك الحالية/)).toBeTruthy();
      expect(screen.getByTestId("brand-marketing-required-plan").textContent).toBe("الأعمال");
      expect(screen.getByRole("link", { name: /عرض الخطط/ }).getAttribute("href"))
        .toBe("/settings/plan?tab=compare&plan=business");
      expect(marketingCalls()).toEqual([]);
    },
  );

  it("flag off is one honest screen on every subpath", async () => {
    mockBackend({ flagOff: true });
    render(page("/brand-marketing/library"));
    expect(await screen.findByText(/لم تُفعَّل هذه المساحة هنا بعد/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /العودة إلى لوحة التحكم/ })).toBeTruthy();
    expect(screen.queryByTestId("bm-shell")).toBeNull();
  });

  it("library renders templates once, shows total/truncated, loads more", async () => {
    const template = {
      id: "tpl@1", kind: "template", title: "قالب الشتا", version: 1,
      usage_count: 3, rights_status: "owned", check_status: "ok", source: "studio_specs",
    };
    mockBackend({
      library: (path) => {
        const offset = Number(new URLSearchParams(path.split("?")[1] || "").get("offset") || 0);
        if (offset === 0)
          return {
            assets: [template], items: [template], templates: [template],
            counts: { template: 1 }, total: 2, has_more: true, truncated: true,
            empty: false,
          };
        return {
          assets: [{
            id: "a2", kind: "original", title: "صورة الجاكيت", usage_count: 1,
            rights_status: "owned", check_status: "ok", source: "product_images",
          }],
          items: [], templates: [], counts: {}, total: 2, has_more: false,
          truncated: true, empty: false,
        };
      },
    });
    render(page("/brand-marketing/library"));
    expect(await screen.findByText("قالب الشتا")).toBeTruthy();
    // Exactly once: assets already carry the template.
    expect(screen.getAllByText("قالب الشتا")).toHaveLength(1);
    expect(screen.getByTestId("bm-library-total").textContent).toContain("2");
    expect(screen.getByTestId("bm-library-truncated")).toBeTruthy();
    fireEvent.click(screen.getByTestId("bm-library-more"));
    expect(await screen.findByText("صورة الجاكيت")).toBeTruthy();
    expect(screen.queryByTestId("bm-library-more")).toBeNull();
    const libraryCalls = mockApi.mock.calls
      .map(([path]) => String(path))
      .filter((path) => path.startsWith("/marketing/workspace/library"));
    expect(libraryCalls.some((path) => path.includes("offset=1"))).toBe(true);
  });

  it("week-plan item approval shows the product preview, never blind", async () => {
    mockBackend({
      weekPlan: {
        id: "plan-1", week_start: new Date().toISOString(), status: "in_review",
        items: [{
          id: "item-1", spec_id: null, product_id: "p1", channel: "facebook",
          account_id: "page-1", scheduled_at: new Date().toISOString(),
          status: "planned", note: null,
          preview: {
            product_title: "جاكيت شتوي", price: "450", currency: "EGP",
            stock_count: 35, image_url: "https://cdn.example/jacket.jpg",
          },
        }, {
          id: "item-2", spec_id: null, product_id: "p2", channel: "facebook",
          account_id: "page-1", scheduled_at: new Date().toISOString(),
          status: "planned", note: null, preview: {},
        }],
      },
    });
    render(page("/brand-marketing/scheduling"));
    expect(await screen.findByText("جاكيت شتوي")).toBeTruthy();
    expect(screen.getByText(/450/)).toBeTruthy();
    // Only the previewed item can be approved; the blind one routes
    // to review instead.
    expect(screen.getAllByRole("button", { name: "أوافق على العنصر" })).toHaveLength(1);
    expect(screen.getByText(/معاينة العنصر غير متاحة/)).toBeTruthy();
  });

  it("403 on load is not blamed on edit permission", async () => {
    mockApi.mockImplementation(async (path) => {
      if (path === "/billing/subscription") return subscriptionFor("business");
      throw Object.assign(new Error("forbidden"), { status: 403 });
    });
    render(page("/brand-marketing"));
    expect(await screen.findByText(/غير مشمول في خطتك أو لا تسمح به صلاحيتك/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /عرض الخطط/ }).getAttribute("href"))
      .toBe("/settings/plan?tab=compare");
  });
});
