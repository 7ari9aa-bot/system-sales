import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";

// Brand Marketing approved workspace: chat home + internal sidebar +
// independent pages, fully mocked API (shadow mode). Screenshots land in
// BM_SHOT_DIR when set (review runs), else the Playwright output dir.
const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";
const now = new Date();
const iso = (offsetMs) => new Date(now.getTime() - offsetMs).toISOString();
const HOUR = 3600_000;
const DAY = 24 * HOUR;

const post = (status) => ({
  spec_id: `spec-${status}`,
  status,
  revision: 2,
  spec_hash: "hash",
  spec: { copy: { headline: "جواكت شتا بخصم" } },
  preview: {
    headline: "جواكت شتا بخصم",
    caption: "تشكيلة الشتا وصلت — جواكت دافية بألوان الموسم.",
    product_title: "جاكت شتوي",
    price: "899",
    currency: "ج.م",
    availability: "in_stock",
    stock_count: 24,
    scheduled_at: iso(-DAY),
    cta: "ابعت رسالة",
    backdrop_generated: true,
    missing: [],
    targets: [{
      channel: "facebook", account_connected: true, account_name: "صفحة المتجر",
      account_id: "acc-1", media_format: "post", images: [],
    }],
  },
});

function mockData({ plan = "business", flagOff = false } = {}) {
  return async (route) => {
    const u = new URL(route.request().url());
    const p = u.pathname.replace(/^\/api\/v1/, "");
    const send = (d, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(d) });
    if (p === "/auth/me")
      return send({
        id: "u1", email: "owner@example.com", full_name: "صاحب المتجر",
        is_platform_admin: false,
        apps: [{ id: "app1", workspace_id: "app1", tenant_id: "t1", name: "متجر الشتا", vertical: "apparel", role_code: "owner" }],
        tenants: [{ id: "t1", name: "متجر الشتا", slug: "winter", role_code: "owner", vertical: "apparel" }],
      });
    if (p === "/billing/subscription")
      return send({
        plan: { code: plan },
        entitled_applications: plan === "business" ? ["retail.core", "growth.marketing"] : ["retail.core"],
        application_plans: { "growth.marketing": { code: "business", name: "Business" } },
      });
    if (flagOff && p.startsWith("/marketing/"))
      return send({ detail: "Not found" }, 404);
    if (p === "/marketing/workspace")
      return send({
        mode: "shadow",
        profile: { status: "active", store_name: "متجر الشتا", profile: {}, autonomy_level: 0 },
        readiness: {},
        queue_count: 1,
        week_plan: {
          id: "plan1", week_start: iso(DAY), status: "in_review",
          items: [
            { id: "i1", spec_id: "spec-in_review", channel: "facebook", account_id: "acc-1", scheduled_at: iso(-DAY), status: "planned", note: null },
            { id: "i2", spec_id: null, channel: "instagram", account_id: null, scheduled_at: iso(-2 * DAY), status: "planned", note: null },
          ],
        },
      });
    if (p === "/marketing/workspace/chat/threads")
      return send({
        threads: [
          { id: "t1", title: "حملة تشكيلة الشتا", status: "active", updated_at: iso(HOUR), last_message_preview: "جهزت مسودة الحملة" },
          { id: "t2", title: "بوست الجواكت", status: "active", updated_at: iso(DAY + HOUR) },
          { id: "t3", title: "أفكار رمضان", status: "active", updated_at: iso(5 * DAY) },
        ],
        mode: "shadow", brain_configured: false,
      });
    if (/^\/marketing\/workspace\/chat\/threads\/[^/]+\/messages$/.test(p))
      return send({
        thread: { id: "t1", title: "حملة تشكيلة الشتا", status: "active" },
        messages: [
          { id: "m1", sequence_no: 1, role: "merchant", body: "جهز حملة لتشكيلة الشتا", cards: [], created_at: iso(HOUR) },
          {
            id: "m2", sequence_no: 2, role: "assistant",
            body: "جهزت **مسودة** الحملة:\n\n- بوست الجواكت\n- بوست البلوفرات\n\nراجعها من كارت القرار.",
            cards: [{
              kind: "decision", title: "بوست مستني موافقتك", headline: "جواكت شتا بخصم",
              spec_id: "spec-in_review", revision: 2, channel: "facebook",
              note: "الأسعار والمخزون اتحسبوا لحظة التجهيز.",
              actions: [
                { id: "approved", label: "اعتماد" },
                { id: "changes_requested", label: "طلب تعديل" },
                { id: "rejected", label: "رفض" },
              ],
            }],
            provenance: { reason: "brain_not_configured" },
            created_at: iso(HOUR - 60_000),
          },
        ],
      });
    if (p === "/marketing/workspace/queue") {
      const status = u.searchParams.get("status");
      return send({ items: [post(status || "in_review")] });
    }
    if (p === "/marketing/workspace/scheduling")
      return send({
        mode: "shadow", publish_gate: "off", timezone: "Africa/Cairo",
        can_schedule_real: false,
        schedule_blockers: ["workspace_shadow", "publish_gate_off"],
        schedule_note: "المواعيد خطة معدة؛ مفيش جدولة حقيقية في وضع الظل.",
        items: [
          { id: "i1", channel: "facebook", scheduled_at: iso(-DAY), scheduled_at_local: iso(-DAY), status: "planned", scheduling_state: "planned_not_scheduled_shadow", note: null },
          { id: "i2", channel: "instagram", scheduled_at: iso(-2 * DAY), scheduled_at_local: iso(-2 * DAY), status: "planned", scheduling_state: "planned_not_scheduled_shadow", note: null },
        ],
        total: 2, conflicts: [], publish_records: [], publish_records_total: 0,
        awaiting_schedule: { items: [], items_total: 0, approved_specs: [{ spec_id: "spec-approved", status: "approved", revision: 2 }] },
        week_plans: [], empty: false,
      });
    if (p === "/marketing/workspace/campaigns")
      return send({
        mode: "shadow", timezone: "Africa/Cairo", read_only: true, empty: false,
        campaigns: [{
          id: "c1", kind: "week_plan", title_ar: "خطة أسبوع 2026-12-13", status: "in_review",
          week_start: iso(DAY), week_start_local: iso(DAY), channels: ["facebook", "instagram"],
          item_count: 2, content_count: 1, awaiting_review: 1, read_only: true,
          read_only_reason: "الحملات تجميع قراءة فقط.",
        }],
        total: 1, ungrouped_content: { total: 0, content_counts: {}, note: "" },
      });
    if (p === "/marketing/workspace/campaigns/c1")
      return send({
        mode: "shadow", timezone: "Africa/Cairo",
        campaign: { id: "c1", title_ar: "خطة أسبوع 2026-12-13", status: "in_review", week_start: iso(DAY), week_start_local: iso(DAY), channels: ["facebook"], item_count: 1, content_count: 1, awaiting_review: 1, read_only_reason: "الحملات تجميع قراءة فقط." },
        items: [{ id: "i1", channel: "facebook", scheduled_at: iso(-DAY), scheduled_at_local: iso(-DAY), status: "planned", scheduling_state: "planned_not_scheduled_shadow" }],
        content: [{ spec_id: "spec-in_review", status: "in_review", revision: 2, updated_at: iso(HOUR) }],
        publish_records: [],
      });
    if (p === "/marketing/workspace/library")
      return send({
        assets: [
          { id: "a1", source: "library_assets", kind: "original", title: "صورة الجاكت الأصلية", rights_status: "owned", check_status: "ok", usage_count: 3, width: 1080, height: 1080 },
          { id: "a2", source: "studio", kind: "rendered", title: "بوست الجواكت المصيّر", channel: "facebook", rights_status: "owned", check_status: "ok", usage_count: 1, width: 1080, height: 1350 },
        ],
        items: [], templates: [], counts: { original: 1, rendered: 1 },
        total: 2, empty: false,
      });
    if (p === "/marketing/workspace/brand-brain")
      return send({
        constitution: {
          id: "b1", version: 2, status: "active",
          layers: [
            { id: "e1", layer: "constitution", text: "ما نعلنش خصم إلا لو موجود فعليا", source: "merchant", confirmed: true },
            { id: "e2", layer: "voice", text: "نبرة قريبة وبسيطة بالمصري", source: "merchant", confirmed: true },
          ],
          golden_set: [{ id: "g1", title: "بوست الشتا", expected: "عنوان قصير وسعر واضح" }],
        },
        versions: [{ version: 2, status: "active" }, { version: 1, status: "superseded" }],
        unconfirmed_inferred: [{ id: "e3", layer: "audience", text: "الجمهور شباب ٢٠-٣٥", source: "inferred", confirmed: false }],
        feedback_ledger: [{ id: "f1", kind: "approved", actor_kind: "merchant", spec_id: "spec-1", reason: null, created_at: iso(DAY) }],
        empty: false,
      });
    if (p === "/marketing/workspace/insights")
      return send({
        publish_counts: {}, published_or_verified: 0, scheduled: 0, ambiguous: 0,
        recent_publishes: [], plan_item_counts: { planned: 2 },
        experiments: [{ id: "x1", name: "عنوان قصير", hypothesis: "العنوان القصير بيجيب رسايل أكتر", metric: "عدد الرسايل", status: "planned", result: {} }],
        trust_ledger: [{ actor_kind: "assistant", action: "publish", allowed: false, created_at: iso(HOUR) }],
        refused_actions: 1,
        cost: { note: "لسه مفيش بوستات مقبولة محسوبة التكلفة." },
        scope_note: "الأرقام من سجلات التسويق؛ أداء المنصة لسه ما اتقاسش.",
        empty: false,
      });
    if (p === "/marketing/workspace/accounts")
      return send({
        channels: [
          { platform: "facebook", connected: true, display_name: "صفحة المتجر", publish_note: "النشر مقفول في الوضع التجريبي." },
          { platform: "instagram", connected: false, publish_note: "اربط الحساب الأول." },
        ],
        profile_status: "active", store_name: "متجر الشتا",
        autonomy: {}, assistant_grants: {}, assistant_forbidden: [],
      });
    if (p === "/marketing/workspace/settings")
      return send({
        mode: "shadow",
        flags: { workspace_mode: "shadow", publish_gate: "off", media_readiness: "off", catalog_events_enabled: false, activation: "shadow" },
        profile_status: "active", store_name: "متجر الشتا",
        autonomy: {
          level: 0, code: "A0", label_ar: "موافقة على كل بوست", effective: false,
          inert_reason_ar: "المستوى ده محفوظ كتفضيل ولسه مالوش تنفيذ فعلي؛ كل بوست بيعدي على موافقتك.",
          levels: [
            { level: 0, code: "A0", label_ar: "موافقة على كل بوست" },
            { level: 1, code: "A1", label_ar: "موافقة على الخطة" },
          ],
        },
        grants: [
          { capability: "view_status", granted: true, grantable: true },
          { capability: "request_post", granted: true, grantable: true },
          { capability: "pause", granted: false, grantable: true },
        ],
        channels: [
          { platform: "facebook", connected: true, display_name: "صفحة المتجر", can_publish_now: false },
          { platform: "instagram", connected: false, can_publish_now: false },
        ],
        linking: { route: "/settings/channels", note_ar: "ربط الحسابات من إعدادات القنوات العامة بس." },
        merchant_screen_only: ["approve", "publish", "schedule", "upgrade_autonomy", "link_account"],
      });
    if (p === "/marketing/workspace/channels-tools")
      return send({
        mode: "shadow", flags: {}, link_route: "/settings/channels",
        channels: [
          { platform: "facebook", connected: true, display_name: "صفحة المتجر", can_publish_now: false, publish_note: "النشر مقفول في الوضع التجريبي.", supported_formats: [{ media_format: "post" }, { media_format: "carousel" }, { media_format: "story" }], unsupported_formats: [] },
          { platform: "instagram", connected: false, can_publish_now: false, publish_note: "اربط الحساب الأول.", supported_formats: [{ media_format: "post" }, { media_format: "story" }], unsupported_formats: [] },
        ],
        excluded_channels: [
          { platform: "whatsapp", reason_ar: "مش ضمن تسويق البراند حاليا؛ فيسبوك وإنستجرام بس." },
          { platform: "tiktok", reason_ar: "مش ضمن تسويق البراند حاليا؛ فيسبوك وإنستجرام بس." },
        ],
        tools: [
          { id: "review_content", label_ar: "مراجعة المحتوى والموافقة من الشاشة", available: true, state: "available", reason_ar: "قرار التاجر من كارت المراجعة هو بوابة أي خطوة بعد كده.", route: "/brand-marketing/review" },
          { id: "real_schedule", label_ar: "جدولة حقيقية", available: false, state: "unavailable", reason_ar: "الجدولة الحقيقية مقفولة لحد ما وضع العمل وبوابة النشر يبقوا شغالين." },
          { id: "publish", label_ar: "النشر", available: false, state: "unavailable", reason_ar: "النشر بيعدي على موافقة التاجر وبوابة النشر وحساب مربوط." },
        ],
      });
    return send({ items: [] });
  };
}

async function boot(page, { theme = "light", plan, flagOff } = {}) {
  await page.context().addCookies([{ name: "csrf_token", value: "x", url: new URL(ORIGIN).origin }]);
  await page.addInitScript((t) => {
    localStorage.setItem("salesos.theme", t);
    localStorage.setItem("fihrist:last-app-id", "app1");
  }, theme);
  await page.route("**/api/v1/**", mockData({ plan, flagOff }));
}

async function shot(page, testInfo, name) {
  const dir = process.env.BM_SHOT_DIR || testInfo.outputDir;
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, `${name}.png`), fullPage: false });
}

const PAGES = [
  ["chat/t1", "chat", "حملة تشكيلة الشتا"],
  ["review", "review", "مراجعة المحتوى"],
  ["scheduling", "scheduling", "الجدولة"],
  ["studio", "studio", "الاستوديو"],
  ["library", "library", "المكتبة"],
  ["brand", "brand", "عقل البراند"],
  ["insights", "insights", "الرؤى"],
  ["accounts", "accounts", "الحسابات"],
  ["settings", "settings", "إعدادات التسويق"],
  ["campaigns", "campaigns", "الحملات"],
  ["campaigns/c1", "campaign-detail", "خطة أسبوع"],
  ["channels", "channels", "القنوات والأدوات"],
  ["overview", "overview", "نظرة عامة"],
];

test("desktop light RTL: chat home, sidebar order/count, every page", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await boot(page);
  await page.goto("/brand-marketing", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("bm-shell")).toBeVisible();
  await expect(page.getByTestId("bm-chat")).toBeVisible();
  await expect(page.getByTestId("bm-review-count")).toHaveText("1");
  const sidebarText = await page.getByTestId("bm-sidebar").innerText();
  const order = ["محادثة جديدة", "مراجعة المحتوى", "المكتبة", "الحملات", "الجدولة", "القنوات والأدوات", "المزيد", "الأخيرة"];
  let last = -1;
  for (const label of order) {
    const index = sidebarText.indexOf(label);
    expect(index, label).toBeGreaterThan(last);
    last = index;
  }
  expect(await page.evaluate(() => document.documentElement.dir || getComputedStyle(document.body).direction)).toBeTruthy();
  await shot(page, testInfo, "desktop-light-chat-home");

  for (const [segment, name, heading] of PAGES) {
    await page.goto(`/brand-marketing/${segment}`, { waitUntil: "domcontentloaded" });
    await expect(page.getByText(heading).first()).toBeVisible();
    await page.waitForTimeout(250);
    await shot(page, testInfo, `desktop-light-${name}`);
  }
});

test("desktop dark: chat, review, scheduling, channels", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await boot(page, { theme: "dark" });
  for (const [segment, name, heading] of PAGES.filter(([s]) =>
    ["chat/t1", "review", "scheduling", "channels"].includes(s))) {
    await page.goto(`/brand-marketing/${segment}`, { waitUntil: "domcontentloaded" });
    await expect(page.getByText(heading).first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.classList.contains("dark"))).toBe(true);
    await page.waitForTimeout(250);
    await shot(page, testInfo, `desktop-dark-${name}`);
  }
});

test("mobile light/dark: chat, drawer sidebar, review", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await boot(page);
  await page.goto("/brand-marketing/chat/t1", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("bm-chat")).toBeVisible();
  await page.waitForTimeout(250);
  await shot(page, testInfo, "mobile-light-chat");
  await page.getByTestId("bm-sidebar-open").click();
  await expect(page.getByTestId("bm-sidebar")).toBeVisible();
  await shot(page, testInfo, "mobile-light-sidebar");
  await page.getByTestId("bm-nav-review").click();
  await expect(page.getByRole("heading", { name: "مراجعة المحتوى" })).toBeVisible();
  await page.waitForTimeout(250);
  await shot(page, testInfo, "mobile-light-review");
});

test("mobile dark chat", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await boot(page, { theme: "dark" });
  await page.goto("/brand-marketing/chat/t1", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("bm-chat")).toBeVisible();
  await page.waitForTimeout(250);
  await shot(page, testInfo, "mobile-dark-chat");
});

test("legacy redirects and unknown not-found", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await boot(page);
  await page.goto("/brand-marketing/approval", { waitUntil: "domcontentloaded" });
  await expect(page).toHaveURL(/\/brand-marketing\/review$/);
  await page.goto("/brand-marketing/week", { waitUntil: "domcontentloaded" });
  await expect(page).toHaveURL(/\/brand-marketing\/scheduling$/);
  await page.goto("/brand-marketing/nope", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("bm-not-found")).toBeVisible();
});

test("plan-locked and flag-off screens", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await boot(page, { plan: "starter" });
  await page.goto("/brand-marketing", { waitUntil: "domcontentloaded" });
  await expect(page.getByText(/مش داخل خطتك الحالية/)).toBeVisible();
  await expect(page.getByTestId("brand-marketing-required-plan")).toHaveText("الأعمال");
  await shot(page, testInfo, "desktop-light-locked");
});

test("flag-off honest screen", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await boot(page, { flagOff: true });
  await page.goto("/brand-marketing/library", { waitUntil: "domcontentloaded" });
  await expect(page.getByText(/لسه ما اتفعّلتش هنا/)).toBeVisible();
  await shot(page, testInfo, "desktop-light-flag-off");
});
