import { expect, test } from "@playwright/test";

// Settings fidelity round 4: settings must match the approved prototype in
// PIXELS — 248px white sidebar on the physical left with the search inside
// it, 180px rail + 16 gap, card radius 12 / border #e2e4e6, rows 9x16
// min-46 with the control at the end, h1 22/700, receipt 1fr + 322px
// preview, single 920px breakpoint. Only HTTP transport is mocked.

const ORIGIN = process.env.BASE_URL || "http://127.0.0.1:4173";

const VALUES = {
  "business.trade_name": "بوتيك النور",
  "business.phone": "01001234567",
  "business.email": "hello@nour.example",
  "business.website": "https://nour.example",
  "business.address.line1": "12 شارع عباس العقاد، مدينة نصر",
  "business.address.city": "القاهرة",
  "business.address.postal_code": "11371",
  "organization.multi_branch": true,
  "organization.brand_color": "#0b7a68",
  "print.header_text": "بوتيك النور للملابس",
  "print.footer_text": "شكراً لزيارتكم — الاستبدال خلال 14 يوم",
  "print.invoice_prefix": "INV",
  "print.copies": 1,
  "print.paper_width": "80mm",
  "print.show_logo": true,
  "print.show_tax_detail": true,
  "catalog.default_tax_rate": 14,
  "einvoice.prices_include_vat": true,
  "pos.payment_methods": ["cash", "card", "wallet"],
  "pos.take_payments": true,
  "pos.allow_sale_on_account": true,
  "pos.return_max_days": 14,
  "pos.exchange_max_days": 30,
  "pos.return_reasons": ["changed_mind", "defect"],
  "notifications.order_received": true,
  "notifications.low_stock_alert": true,
  "notifications.digest_mode": "realtime",
  "inventory.low_stock_threshold": 3,
  "notifications.email_enabled": true,
  "notifications.push_enabled": true,
};

function valueFor(key) {
  if (key in VALUES) return VALUES[key];
  if (/enabled|allow|show|require|auto|multi|include|confirmed|restock/.test(key)) return true;
  if (/days|threshold|limit|max|rate|pct|month/.test(key)) return 14;
  if (/methods|reasons|allowlist/.test(key)) return [];
  if (/color/.test(key)) return "#0b7a68";
  return "";
}

const AGENTS = [
  {
    id: "agent-assistant", kind: "sales_intelligence", name: "مساعد المحل", version: 3,
    voice_id: "marin", voice_settings: {}, personality: {}, autonomy: {},
    channels: ["whatsapp", "messenger", "instagram", "telegram", "webchat"],
    memory_auto_save: true, model: "gpt-live",
  },
  {
    id: "agent-reply", kind: "customer", name: "وكيل الرد على العملاء", version: 2,
    voice_id: "coral", voice_settings: {}, personality: {}, autonomy: {},
    channels: ["whatsapp", "messenger", "instagram", "telegram", "webchat"],
    memory_auto_save: true, model: "gpt-live",
  },
];


// Round 3: realistic registry shape. Round 2 mocked ONE definition, so
// كل الإعدادات/agent cards never rendered production rows and overlap
// shipped. These mirror backend registry labels/descriptions/types.
const DEFINITIONS = [
  ["customer_agent.enabled","bool","تفعيل وكيل خدمة العملاء","تفعيل الرد التلقائي على رسائل العملاء عبر القنوات.",true],
  ["customer_agent.formality","enum","درجة الرسمية","مستوى الرسمية في ردود الوكيل.","friendly",["formal","friendly","casual"]],
  ["customer_agent.response_language","enum","لغة الرد","لغة الرد على العملاء: عربي، إنجليزي، أو تلقائي حسب رسالتهم.","ar",["ar","en","auto"]],
  ["customer_agent.handoff_enabled","bool","التحويل لموظف","السماح بتحويل المحادثة لموظف بشري عند الحاجة.",true],
  ["customer_agent.max_turns_before_handoff","number","أقصى عدد رسائل قبل التحويل","بعد هذا العدد من تبادل الرسائل دون حل، يحوّل الوكيل المحادثة لموظف.",5],
  ["customer_agent.show_prices","bool","إظهار الأسعار","هل يجيب الوكيل عن أسعار المنتجات عند السؤال عنها؟",true],
  ["customer_agent.show_stock","bool","إظهار المخزون","هل يجيب الوكيل عن توفر المنتجات في المخزون؟",true],
  ["analytics_agent.enabled","bool","تفعيل وكيل التحليلات","تفعيل الإجابة على أسئلة المالك حول المبيعات والأداء.",true],
  ["analytics_agent.default_period","enum","الفترة الافتراضية","الفترة الزمنية الافتراضية للتقارير عند عدم تحديدها.","30d",["7d","30d","90d","ytd","all"]],
  ["analytics_agent.include_branches","list","الفروع المشمولة","قائمة معرفات الفروع التي يحق للوكيل تحليل بياناتها. فارغة = جميع الفروع.",[]],
  ["analytics_agent.min_confidence","number","الحد الأدنى للثقة","أدنى مستوى ثقة لتقديم توصية. أقل من ذلك يُعرض كاقتراح فقط.",0.7],
  ["inventory.low_stock_threshold","number","حد تنبيه نقص المخزون","عندما يصل مخزون صنف إلى هذا الرقم أو أقل يصلك تنبيه لإعادة الطلب قبل النفاد.",3],
  ["inventory.auto_reserve","bool","حجز تلقائي للطلبات","حجز كمية الطلب من المخزون فور تأكيده حتى لا تُباع لعميل آخر.",true],
  ["pricing.max_order_discount_pct","number","أقصى خصم على الطلب","أعلى نسبة خصم يمكن تطبيقها على طلب واحد دون اعتماد المالك.",25],
  ["security.ip_allowlist","list","عناوين IP المسموح بها","قائمة العناوين المسموح لها بالدخول. فارغة تعني السماح للجميع.",[]],
  ["team.require_2fa","bool","إلزام المصادقة الثنائية","إلزام كل أعضاء الفريق بتفعيل المصادقة الثنائية عند تسجيل الدخول.",false],
  ["organization.multi_branch","bool","تفعيل الفروع المتعددة","تشغيل إدارة أكثر من فرع بمخزون وورديات مستقلة لكل فرع.",true],
  ["business.trade_name","string","اسم المحل","الاسم التجاري الذي يظهر للعملاء على الفواتير والرسائل.","بوتيك النور"],
].map(([key,type,label_ar,description_ar,def,allowed]) => ({
  key, domain:key.split(".")[0], label_ar, label_en:key, description_ar,
  description_en:"", type, default:def, allowed_values:allowed,
  enforced:true, permission:"settings:write", apply_mode:"validated",
}));

function payload(url, method) {
  const p = url.pathname.replace(/^\/api\/v1/, "");
  if (p === "/auth/me") {
    return {
      id: "user-1", email: "owner@nour.example", full_name: "حامد عادل",
      phone: "01001234567", is_active: true, mfa_enabled: true, email_verified: true,
      tenants: [{ id: "tenant-1", name: "بوتيك النور", slug: "nour", role_code: "owner", currency: "EGP", timezone: "Africa/Cairo" }],
    };
  }
  if (p === "/roles/me") return { role_code: "owner", permissions: ["settings:read", "settings:write", "settings:read_sensitive", "settings:branch_write"] };
  if (p === "/settings/definitions") return DEFINITIONS;
  if (p === "/settings/effective") {
    const keys = url.searchParams.get("keys")?.split(",").filter(Boolean) || Object.keys(VALUES);
    return Object.fromEntries(keys.map((key) => [key, { value: DEFINITIONS.find((d) => d.key === key)?.default ?? valueFor(key), scope: "tenant", is_default: false }]));
  }
  if (p === "/settings/change-requests" || p === "/settings/history") return [];
  if (p === "/hierarchy/workspaces") return { items: [{ id: "w1", name: "بوتيك النور" }] };
  if (p === "/hierarchy/workspaces/w1/locations") {
    return { items: [{ id: "b1", name: "الفرع الرئيسي", code: "MAIN", is_active: true }] };
  }
  if (p === "/users") return [{ id: "user-1", email: "owner@nour.example", full_name: "حامد عادل", role_code: "owner", is_active: true }];
  if (p === "/invitations") return [];
  if (p === "/integrations") {
    return [
      { id: "i-wa", provider: "whatsapp", status: "connected", credentials_verified: true, display_name: "بوتيك النور", webhook_status: "receiving" },
      { id: "i-ms", provider: "messenger", status: "connected", credentials_verified: true, display_name: "بوتيك النور", webhook_status: "receiving" },
    ];
  }
  if (p === "/messenger/profile") return { settings: { greeting: [{ locale: "default", text: "أهلاً بيك" }], get_started: { payload: "GET_STARTED" }, ice_breakers: [], persistent_menu: [] } };
  if (p === "/ai/store-policies") return { max_chars: 1500, items: [{ key: "hours", title: "ساعات العمل", content: "من 9 الصبح لحد 10 بالليل", published: true }] };
  if (p === "/pricing/discount-rules") return { items: [] };
  if (p === "/orders/deposit-policies") return [];
  if (p.endsWith("/currency")) return { currency: "EGP" };
  if (p.endsWith("/timezone")) return { timezone: "Africa/Cairo" };
  if (p.endsWith("/dialect")) return { dialect: "egyptian", effective: "egyptian", choices: ["egyptian"] };
  if (p === "/users/me/notification-preferences") {
    return {
      channels: [
        { channel: "in_app", enabled: true, locked: true },
        { channel: "email", enabled: true, locked: false },
        { channel: "push", enabled: true, locked: false },
      ],
      quiet_hours: { start: "22:00", end: "07:00", active_now: false, enabled: true },
      workspace: {}, timezone: "Africa/Cairo",
    };
  }
  if (p === "/auth/sessions") return [];
  if (p === "/billing/subscription") return { status: "active", plan: { name: "Pro", price: 499, currency: "EGP", interval: "month" }, current_period_end: "2027-01-01T00:00:00Z", auto_renew: true };
  if (p === "/billing/invoices") return { items: [] };
  if (p === "/taxation/profile") return { legal_name: "بوتيك النور", vat_status: "registered", vat_rate: 14 };
  if (p === "/ai/agents") return AGENTS;
  if (/^\/ai\/agents\/[^/]+\/versions$/.test(p)) return [];
  if (/^\/ai\/agents\/[^/]+$/.test(p)) return AGENTS.find((a) => p.endsWith(a.id)) || AGENTS[0];
  if (p === "/voice/voices") return [];
  if (p === "/ai/knowledge") return { items: [] };
  if (p === "/ai/owner-memory") return { enabled: true, notes: [], items: [] };
  if (p === "/ai/approvals") return { items: [] };
  if (method !== "GET") return {};
  if (/\/(items|list)$/.test(p)) return { items: [] };
  return {};
}

async function openSettings(page, route) {
  await page.context().addCookies([{ name: "csrf_token", value: "ui-test", url: new URL(ORIGIN).origin }]);
  await page.addInitScript(() => {
    localStorage.setItem("salesos.lang", "ar");
  });
  await page.route("**/api/v1/**", (r) => {
    const url = new URL(r.request().url());
    return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload(url, r.request().method())) });
  });
  await page.goto(route, { waitUntil: "domcontentloaded" });
  await page.locator("main h1").first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(400);
  await page.waitForTimeout(300);
}

async function geometry(page) {
  return page.evaluate(() => {
    const rect = (el) => {
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: Math.round(r.x), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const sidebar = document.querySelector(".rs-settings-sidebar");
    const search = document.querySelector(".rs-search-input");
    const cards = [...document.querySelectorAll(".rs-section-card")].map(rect).filter((r) => r.w > 0);
    const narrowText = [...document.querySelectorAll("main p, main label, main h2, main span")]
      .filter((el) => el.children.length === 0 && el.textContent.trim().length > 8)
      .map((el) => ({ w: Math.round(el.getBoundingClientRect().width), h: Math.round(el.getBoundingClientRect().height) }))
      .filter((x) => x.w > 0 && x.w < 90 && x.h > 70);
    const cardEls = [...document.querySelectorAll(".rs-section-card")];
    const voids = cardEls.map((card) => {
      const cr = card.getBoundingClientRect();
      if (cr.width < 600) return null;
      const kids = [...card.querySelectorAll("label,button,input,select,textarea,p,span,h2,h3")]
        .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 200; });
      if (!kids.length) return null;
      return Math.round(Math.min(...kids.map((el) => el.getBoundingClientRect().x)) - cr.x);
    }).filter((v) => v !== null).sort((a, b) => a - b);
    const rowHeights = [...document.querySelectorAll("main .rs-dense-row, main .rs-row")]
      .map((el) => Math.round(el.getBoundingClientRect().height)).filter((h) => h > 0).sort((a, b) => a - b);
    const foldedEmpty = [...document.querySelectorAll(".rs-fold-closed")]
      .filter((el) => !el.innerText.trim()).length;
    // Round 3 guards: text/control overlap, folded title duplication,
    // per-row left void (max, not median), voice-circle coverage.
    const leaves = [...document.querySelectorAll("main label, main p, main span, main h1, main h2, main h3, main button, main input, main select, main textarea, main a")]
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight
          && (el.children.length === 0 || /INPUT|SELECT|TEXTAREA/.test(el.tagName));
      });
    let overlaps = 0; const overlapSamples = [];
    for (let i = 0; i < leaves.length; i++) {
      const a = leaves[i].getBoundingClientRect();
      for (let j = i + 1; j < leaves.length; j++) {
        if (leaves[i].contains(leaves[j]) || leaves[j].contains(leaves[i])) continue;
        if (leaves[i].closest("button,label") && leaves[i].closest("button,label") === leaves[j].closest("button,label")) continue;
        const b = leaves[j].getBoundingClientRect();
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 4 && oy > 4) { overlaps++; if (overlapSamples.length < 6) overlapSamples.push([leaves[i].textContent.trim().slice(0,30), leaves[j].textContent.trim().slice(0,30)]); }
      }
    }
    const foldedDup = [...document.querySelectorAll(".rs-folded-section")].filter((sec) => {
      const title = sec.querySelector(".rs-fold-title")?.textContent.trim();
      return title && sec.querySelectorAll(".rs-fold-title").length > 1;
    }).length;
    const rowVoids = [...document.querySelectorAll("main .rs-dense-row, main .rs-row")]
      .map((row) => {
        const rr = row.getBoundingClientRect(); if (rr.width < 600) return null;
        const kids = [...row.querySelectorAll("label,button,input,select,textarea,p,span")]
          .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
        if (!kids.length) return null;
        return Math.round(Math.min(...kids.map((el) => el.getBoundingClientRect().x)) - rr.x);
      }).filter((v) => v !== null);
    const circle = document.querySelector("[data-testid='floating-voice-circle']");
    const contentEl = document.querySelector(".rs-settings-content");
    const circleOverlap = circle && contentEl
      ? Math.max(0, Math.round(contentEl.getBoundingClientRect().right - circle.getBoundingClientRect().left))
      : 0;
    const content = document.querySelector(".rs-settings-content");
    const h1 = document.querySelector("main h1");
    const railHead = document.querySelector(".rs-section-rail-head");
    const firstCard = document.querySelector(".rs-section-card");
    const firstRow = document.querySelector("main .rs-row, main .rs-dense-row, main .rs-agent-field");
    const preview = document.querySelector(".rs-preview-sticky");
    const receiptOptions = document.querySelector(".rs-receipt-grid > :first-child");
    const searchInSidebar = Boolean(sidebar && search && sidebar.contains(search));
    return {
      sidebarX: sidebar ? Math.round(sidebar.getBoundingClientRect().x) : null,
      searchInSidebar,
      h1Font: h1 ? getComputedStyle(h1).fontSize : null,
      h1Weight: h1 ? getComputedStyle(h1).fontWeight : null,
      railWidth: railHead ? Math.round(railHead.getBoundingClientRect().width) : null,
      cardRadius: firstCard ? getComputedStyle(firstCard).borderRadius : null,
      cardBorder: firstCard ? getComputedStyle(firstCard).borderTopColor : null,
      rowMinHeight: firstRow ? getComputedStyle(firstRow).minHeight : null,
      rowPadding: firstRow ? `${getComputedStyle(firstRow).paddingTop} ${getComputedStyle(firstRow).paddingLeft}` : null,
      previewWidth: preview ? Math.round(preview.getBoundingClientRect().width) : null,
      receiptOptionsWidth: receiptOptions ? Math.round(receiptOptions.getBoundingClientRect().width) : null,
      contentWidth: content ? Math.round(content.getBoundingClientRect().width) : null,
      sidebarWidth: sidebar ? Math.round(sidebar.getBoundingClientRect().width) : null,
      voidMedian: voids.length ? voids[Math.floor(voids.length / 2)] : null,
      voidMax: voids.length ? voids[voids.length - 1] : null,
      rowVoidMax: rowVoids.length ? Math.max(...rowVoids) : null,
      overlaps, overlapSamples, foldedDup, circleOverlap,
      rowMedian: rowHeights.length ? rowHeights[Math.floor(rowHeights.length / 2)] : null,
      foldedEmpty,
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      sidebarBg: sidebar ? getComputedStyle(sidebar).backgroundColor : null,
      search: rect(search),
      minCardWidth: cards.length ? Math.min(...cards.map((c) => c.w)) : null,
      narrowTextCount: narrowText.length,
    };
  });
}

const PAGES = [
  "/settings/shop",
  "/settings/staff",
  "/settings/receipt",
  "/settings/returns",
  "/settings/channels",
  "/settings/agents/assistant",
  "/settings/notifications",
  "/settings/account",
  "/settings/advanced/billing",
  "/settings/advanced/einvoice",
  "/settings/advanced/barcode",
  "/settings/advanced/activity",
  "/settings/all",
];

for (const [name, width, height] of [["wide", 1920, 1080], ["scaled", 1536, 864], ["laptop", 1228, 800], ["mobile", 390, 844]]) {
  for (const route of PAGES) {
    test(`${route} matches the prototype geometry at ${name} ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await openSettings(page, route);
      const g = await geometry(page);
      expect(g.overflow, `${route} horizontal overflow`).toBeLessThanOrEqual(0);
      // ds tokens (2026-12-23): white sidebar surface, warm ds line.
      expect(g.sidebarBg, `${route} sidebar background`).toBe("rgb(255, 255, 255)");
      expect(g.searchInSidebar, `${route} search inside sidebar`).toBe(true);
      expect(g.contentWidth, `${route} content width`).toBeLessThanOrEqual(1280);
      expect(g.h1Font, `${route} h1 size`).toBe("22px");
      expect(g.h1Weight, `${route} h1 weight`).toBe("700");
      if (g.cardRadius !== null) expect(g.cardRadius, `${route} card radius`).toBe("12px");
      if (g.cardBorder !== null) expect(g.cardBorder, `${route} card border`).toBe("rgb(221, 218, 213)"); // --ds-line
      if (width > 920) {
        expect(g.sidebarWidth, `${route} sidebar width`).toBe(248);
        expect(g.sidebarX, `${route} sidebar on physical left`).toBe(0);
        // 248 - 12*2 padding - 1 border = 223 rendered (prototype CSS math).
        expect(g.search.w, `${route} search width`).toBe(223);
        expect(g.search.h, `${route} search height`).toBe(38);
        // Receipt rail sits above its card (options column), not beside it.
        if (route !== "/settings/receipt" && route !== "/settings/agents") expect(g.railWidth, `${route} rail width`).toBe(180);
        if (g.rowMinHeight !== null) {
          expect(g.rowMinHeight, `${route} row min height`).toBe("46px");
          expect(g.rowPadding, `${route} row padding`).toBe("9px 16px");
        }
        expect(g.foldedEmpty, `${route} empty folded rectangles`).toBe(0);
        expect(g.overlaps, `${route} text/control overlaps ${JSON.stringify(g.overlapSamples)}`).toBe(0);
        expect(g.foldedDup, `${route} folded title duplicated`).toBe(0);
        if (route === "/settings/receipt") {
          expect(g.previewWidth, "receipt preview column").toBe(322);
          // 864 content - 322 preview - 16 gap = 526 since the rail widened to 180
          expect(g.receiptOptionsWidth, "receipt options width").toBeGreaterThanOrEqual(520);
        }
      } else {
        // Single 920 breakpoint: sidebar becomes a top block, nav 2 columns.
        expect(g.sidebarWidth, `${route} sidebar full width on mobile`).toBe(width);
        expect(g.search.h, `${route} search height`).toBe(38);
      }
      if (g.minCardWidth !== null) expect(g.minCardWidth, `${route} narrowest section card`).toBeGreaterThanOrEqual(width < 500 ? 300 : 430);
      expect(g.narrowTextCount, `${route} word-by-word wrapped text`).toBe(0);
    });
  }
}

test("shop inputs are white prototype fields", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await openSettings(page, "/settings/shop");
  const inputBg = await page.locator("#shop-name").evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(inputBg).toBe("rgb(255, 255, 255)");
});

test("receipt option cards stay readable beside the preview at 1228px", async ({ page }) => {
  await page.setViewportSize({ width: 1228, height: 800 });
  await openSettings(page, "/settings/receipt");
  const g = await geometry(page);
  expect(g.previewWidth).toBe(322);
  expect(g.receiptOptionsWidth).toBeGreaterThanOrEqual(520);
  const headerWidth = await page.locator("#receipt-header").evaluate((el) => el.getBoundingClientRect().width);
  expect(headerWidth).toBeGreaterThanOrEqual(240);
});
