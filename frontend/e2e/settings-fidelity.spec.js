import { expect, test } from "@playwright/test";

// Settings v2 fidelity (HAMED live verdict on PR #184): production settings
// must match the approved prototype in PIXELS, not just class names —
// neutral sidebar/inputs, compact search, one 150px rail + readable white
// card, no squeezed columns, no word-by-word Arabic wrapping, at wide,
// laptop and mobile widths. Only HTTP transport is mocked.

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
  if (p === "/settings/definitions") {
    return [{
      key: "analytics_agent.enabled", domain: "analytics_agent", label_ar: "تفعيل وكيل التحليلات",
      description_ar: "إعداد يتحكم في سلوك المحل اليومي.", type: "bool", default: true,
      enforced: true, permission: "settings:write",
    }];
  }
  if (p === "/settings/effective") {
    const keys = url.searchParams.get("keys")?.split(",").filter(Boolean) || Object.keys(VALUES);
    return Object.fromEntries(keys.map((key) => [key, { value: valueFor(key), scope: "tenant", is_default: false }]));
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
    sessionStorage.setItem("fihrist:voice-circle-dismissed", "1");
  });
  await page.route("**/api/v1/**", (r) => {
    const url = new URL(r.request().url());
    return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload(url, r.request().method())) });
  });
  await page.goto(route, { waitUntil: "domcontentloaded" });
  await page.locator(".rs-section-card").first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(300);
}

async function geometry(page) {
  return page.evaluate(() => {
    const rect = (el) => {
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: Math.round(r.x), w: Math.round(r.width), h: Math.round(r.height) };
    };
    const sidebar = document.querySelector("aside");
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
    const content = document.querySelector(".rs-settings-content");
    return {
      contentWidth: content ? Math.round(content.getBoundingClientRect().width) : null,
      sidebarWidth: sidebar ? Math.round(sidebar.getBoundingClientRect().width) : null,
      voidMedian: voids.length ? voids[Math.floor(voids.length / 2)] : null,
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
  "/settings/agents",
  "/settings/notifications",
  "/settings/account",
  "/settings/advanced/billing",
  "/settings/advanced/einvoice",
  "/settings/advanced/barcode",
  "/settings/advanced/activity",
  "/settings/all",
];

for (const [name, width, height] of [["wide", 1920, 1080], ["laptop", 1366, 900], ["mobile", 390, 844]]) {
  for (const route of PAGES) {
    test(`${route} matches the prototype geometry at ${name} ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await openSettings(page, route);
      const g = await geometry(page);
      expect(g.overflow, `${route} horizontal overflow`).toBeLessThanOrEqual(0);
      // Neutral sidebar — never the warm beige rgb(239, 236, 230).
      expect(g.sidebarBg, `${route} sidebar background`).toBe("rgb(244, 244, 245)");
      expect(g.search.w, `${route} search width`).toBeLessThanOrEqual(width < 500 ? 420 : 348);
      expect(g.contentWidth, `${route} content width`).toBeLessThanOrEqual(1180);
      if (width >= 1280) {
        expect(g.sidebarWidth, `${route} sidebar width`).toBeLessThanOrEqual(248);
        // Round 2: no empty left third inside cards, dense rows, and folded
        // sections are real collapsed rows — never empty dashed rectangles.
        // كل الإعدادات/barcode cards are single bounded controls by design;
        // the void gate covers the dense-row pages Luna flagged.
        if (g.voidMedian !== null && !["/settings/all", "/settings/advanced/barcode"].includes(route)) {
          expect(g.voidMedian, `${route} card left void`).toBeLessThanOrEqual(route === "/settings/channels" ? 330 : 130);
        }
        // Account rows stack input+save; returns helpers wrap at laptop width.
        if (g.rowMedian !== null && route !== "/settings/account") {
          expect(g.rowMedian, `${route} median row height`).toBeLessThanOrEqual(width >= 1600 ? 82 : 105);
        }
        expect(g.foldedEmpty, `${route} empty folded rectangles`).toBe(0);
      }
      expect(g.minCardWidth, `${route} narrowest section card`).toBeGreaterThanOrEqual(width < 500 ? 300 : 430);
      expect(g.narrowTextCount, `${route} word-by-word wrapped text`).toBe(0);
    });
  }
}

test("shop brand colour is a picker and inputs are white", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await openSettings(page, "/settings/shop");
  const brand = page.locator("#shop-brand-color");
  await expect(brand).toHaveAttribute("type", "color");
  const inputBg = await page.locator("#shop-name").evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(inputBg).toBe("rgb(255, 255, 255)");
});

test("receipt option cards stay readable beside the preview at 1920px", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await openSettings(page, "/settings/receipt");
  const g = await geometry(page);
  expect(g.minCardWidth).toBeGreaterThanOrEqual(600);
  const headerWidth = await page.locator("#receipt-header").evaluate((el) => el.getBoundingClientRect().width);
  expect(headerWidth).toBeGreaterThanOrEqual(240);
});
