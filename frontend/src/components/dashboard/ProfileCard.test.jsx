// @vitest-environment jsdom
/**
 * Profile card prototype fidelity (HAMED approved, no-scroll):
 * the open card is 336px, carries no overflow/max-height scroll
 * classes, every tile is a real route, numbers are real-or-absent,
 * and "?" opens the shortcuts list.
 */
import React from "react";
import { cleanup, render, screen, fireEvent } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 20000 });
import { MemoryRouter, Routes, Route } from "react-router-dom";

const switchApp = vi.fn();
const USER = {
  id: "u1",
  full_name: "حامد عادل",
  email: "owner@example.com",
  tenants: [
    { id: "t1", name: "Funny Baby", slug: "funny-baby", role_code: "owner", sector: "apparel", currency: "EGP" },
    { id: "t2", name: "مطعم النيل", slug: "nile", role_code: "owner", sector: "restaurant", currency: "EGP" },
  ],
  apps: [
    { id: "w1", tenant_id: "t1", workspace_id: "w1", name: "Funny Baby", vertical: "apparel", last_used_at: "2026-12-09T10:00:00Z" },
    { id: "w2", tenant_id: "t2", workspace_id: "w2", name: "مطعم النيل", vertical: "restaurant", last_used_at: null },
  ],
};

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user: USER, logout: vi.fn(async () => {}), switchApp }),
}));
vi.mock("@/lib/themeContext", () => ({
  useTheme: () => ({ theme: "light", setTheme: vi.fn() }),
}));
vi.mock("@/hooks/useAvatarUpload", () => ({
  default: () => ({
    busy: false,
    pick: vi.fn(),
    remove: vi.fn(),
    inputRef: { current: null },
    upload: vi.fn(),
    error: "",
    notice: "",
  }),
}));
vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path) => {
    if (path === "/notifications/unread-count") return { count: 3 };
    if (path === "/billing/subscription") {
      return {
        status: "trialing",
        current_period_end: "2026-12-23T00:00:00Z",
        plan: { code: "pro", name: "Pro" },
      };
    }
    throw new Error(`unexpected ${path}`);
  }),
  publicApi: vi.fn(async () => ({
    currency: "EGP",
    plans: [{ code: "starter", prices: [{ interval: "month", price: 199 }] }],
  })),
  getTokens: () => ({ session: true }),
}));

const { default: ProfileCard, profileCardGates } = await import("./ProfileCard");
const { visibleProfileApps } = await import("./AppSwitcher");
const { I18nProvider } = await import("@/lib/i18n");

afterEach(() => cleanup());

function renderCard() {
  return render(
    <I18nProvider forceLang="ar">
        <MemoryRouter initialEntries={["/dashboard"]}>
          <Routes>
            <Route path="/dashboard" element={<ProfileCard />} />
            <Route path="/settings/account" element={<div>account page</div>} />
            <Route path="/settings/staff" element={<div>staff page</div>} />
            <Route path="/notifications" element={<div>notifications page</div>} />
            <Route path="/settings/notifications" element={<div>notification settings</div>} />
          </Routes>
        </MemoryRouter>
    </I18nProvider>,
  );
}

describe("ProfileCard — prototype, no scroll, real routes", () => {
  it("trigger pill shows brand + app vertical, never the email", () => {
    renderCard();
    expect(screen.getByText("Funny Baby")).toBeTruthy();
    expect(screen.getByText("تطبيق • ملابس")).toBeTruthy();
    expect(screen.queryByText(/owner@example\.com/)).toBeNull();
  });

  it("open card: identity, apps, tiles, prefs, logout — 336px, no scroll classes", async () => {
    renderCard();
    fireEvent.pointerDown(screen.getByRole("button", { name: "قائمة الحساب" }), { pointerType: "mouse", button: 0 });
    const card = await screen.findByTestId("profile-card");
    expect(card.className).toContain("w-[336px]");
    expect(card.className).not.toMatch(/overflow-y|max-h-/);
    expect(card.innerHTML).not.toMatch(/overflow-y-auto|overflow-auto/);
    expect(card.getAttribute("dir")).toBe("rtl");
    // identity: brand + role badge + person • email
    expect(screen.getByText("مالك المحل")).toBeTruthy();
    expect(screen.getByText(/حامد عادل/)).toBeTruthy();
    expect(screen.getByText("owner@example.com")).toBeTruthy();
    expect(screen.getByRole("button", { name: "إضافة صورة شخصية" })).toBeTruthy();
    // apps: current checked, other reads بدّل, new app dashed row
    expect(screen.getByText("تطبيقاتي — بدّل بضغطة واحدة")).toBeTruthy();
    expect(screen.getByText("بدّل")).toBeTruthy();
    expect(screen.getByText("تطبيق جديد")).toBeTruthy();
    // real numbers only: unread badge 3, pro chip, starter price line
    expect(await screen.findByText("3")).toBeTruthy();
    // plan chip + bidi-isolated billing plan segment
    expect((await screen.findAllByText("الاحترافية")).length).toBeGreaterThanOrEqual(2);
    const newAppSub = await screen.findByText(/199.*ج\.م.*\/ شهرياً بعد تجربة 14 يوم/);
    // single-line ellipsis (truncate = nowrap + overflow-hidden +
    // text-ellipsis), never a second line growing the card
    expect(newAppSub.className).toMatch(/truncate/);
    expect(newAppSub.className).toMatch(/max-w-full/);
    expect(newAppSub.getAttribute("title")).toMatch(/199/);
    // billing date is an LTR bidi-isolated run inside the RTL line
    const dateRun = card.querySelector('bdi[dir="ltr"]');
    expect(dateRun).toBeTruthy();
    expect(dateRun.textContent).toMatch(/٢٠٢٦|2026/);
    // كل الإعدادات: kbd on the same row, before the chevron, centred, no wrap
    const kbd = screen.getByText("Ctrl ,");
    expect(kbd.className).toMatch(/whitespace-nowrap/);
    expect(kbd.className).toMatch(/self-center/);
    expect(kbd.nextElementSibling?.tagName.toLowerCase()).toBe("svg");
    expect(kbd.nextElementSibling?.getAttribute("class")).toMatch(/self-center/);
    // segmented active = white pill + teal text + shadow (prototype),
    // never the teal-filled pill
    const activeTheme = screen.getByRole("radio", { name: "فاتح" });
    expect(activeTheme.getAttribute("aria-checked")).toBe("true");
    expect(activeTheme.className).toContain("bg-white");
    expect(activeTheme.className).toContain("text-[#0b7a68]");
    expect(activeTheme.className).toMatch(/shadow-/);
    expect(activeTheme.className).not.toContain("bg-[#0b7a68]");
    // tiles + full rows + prefs + logout all present at once
    for (const label of [
      "حسابي",
      "التنبيهات",
      "دعوة موظف",
      "المساعدة والدعم",
      "الخطة والفوترة",
      "كل الإعدادات",
      "المحل، القنوات، الفريق، الإشعارات",
      "تسجيل الخروج",
    ]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    // HAMED 2026-12-10: agent + shortcuts tiles removed from the card
    expect(screen.queryByText("الوكيل")).toBeNull();
    expect(screen.queryByText("اختصارات المفاتيح")).toBeNull();
    expect(screen.getByRole("radiogroup", { name: "المظهر" })).toBeTruthy();
    expect(screen.getByRole("radiogroup", { name: "لغة الواجهة" })).toBeTruthy();
  });

  it("tiles navigate to real routes", async () => {
    renderCard();
    fireEvent.pointerDown(screen.getByRole("button", { name: "قائمة الحساب" }), { pointerType: "mouse", button: 0 });
    fireEvent.click(await screen.findByText("حسابي"));
    expect(await screen.findByText("account page")).toBeTruthy();
  });

  it("notifications tile goes to the full page, never settings", async () => {
    renderCard();
    fireEvent.pointerDown(screen.getByRole("button", { name: "قائمة الحساب" }), { pointerType: "mouse", button: 0 });
    fireEvent.click(await screen.findByText("التنبيهات"));
    expect(await screen.findByText("notifications page")).toBeTruthy();
    expect(screen.queryByText("notification settings")).toBeNull();
  });

  it("? opens the shortcuts dialog listing Ctrl+, and ?", async () => {
    renderCard();
    fireEvent.keyDown(window, { key: "?" });
    expect(await screen.findByText("اختصارات لوحة المفاتيح")).toBeTruthy();
    expect(screen.getByText("Ctrl + ,")).toBeTruthy();
    expect(screen.getByText("عرض اختصارات المفاتيح")).toBeTruthy();
  });

  it("role gates hide billing/invite for staff, show for owner/unknown", () => {
    expect(profileCardGates("owner")).toEqual({ billing: true, invite: true });
    expect(profileCardGates("billing_manager").billing).toBe(true);
    expect(profileCardGates("cashier")).toEqual({ billing: false, invite: false });
    expect(profileCardGates(null)).toEqual({ billing: true, invite: true });
  });

  it("many apps cap at current + 2 with overflow (never a scroll)", () => {
    const apps = ["a", "b", "c", "d", "e"].map((id) => ({ id, name: id }));
    const { visible, overflow } = visibleProfileApps(apps, apps[2]);
    expect(visible.map((a) => a.id)).toEqual(["c", "a", "b"]);
    expect(overflow).toBe(true);
    expect(visibleProfileApps(apps.slice(0, 3), apps[0]).overflow).toBe(false);
  });
});
