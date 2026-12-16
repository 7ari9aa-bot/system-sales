// @vitest-environment jsdom
// jsdom renders are slow on the shared-CPU sandbox; the default 5s test
// timeout flakes under parallel load.
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi, beforeEach } from "vitest";

vi.setConfig({ testTimeout: 20000 });
import { ThemeProvider } from "@/lib/themeContext";
import { MemoryRouter, Routes, Route } from "react-router-dom";

const switchApp = vi.fn();
const mockUseAuth = vi.fn();

vi.mock("@/lib/AuthContext", () => ({
  useAuth: (...args) => mockUseAuth(...args),
  useOptionalAuth: (...args) => mockUseAuth(...args),
}));

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(),
  publicApi: vi.fn(),
  apiUrl: (p) => `https://api.test${p}`,
  getTokens: () => ({ session: true }),
}));

// The art panel draws on a canvas: jsdom has no 2D context, so its effect
// throws on mount. It is decorative; the auth shell renders without it.
vi.mock("@/components/AuthArtPanel", () => ({ default: () => null }));

const { default: ChooseApp } = await import("./ChooseApp");
const { default: AppSwitcher } = await import("@/components/dashboard/AppSwitcher");
const { DropdownMenu, DropdownMenuContent } = await import("@/components/ui/dropdown-menu");
const { useActiveSector } = await import("@/hooks/useActiveSector");
const { I18nProvider } = await import("@/lib/i18n");
const { api, publicApi } = await import("@/lib/api");
const { default: NewApp } = await import("./NewApp");

afterEach(() => cleanup());
beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
});

const twoAppUser = {
  id: "u1",
  email: "owner@example.com",
  tenants: [
    { id: "t-apparel", name: "براند كوتون", slug: "brand-kwtwn", role_code: "owner", currency: "EGP", sector: "apparel" },
    { id: "t2", name: "مطعم النيل", slug: "nile", role_code: "owner", currency: "EGP", sector: "restaurants" },
  ],
  apps: [
    { id: "w1", tenant_id: "t-apparel", workspace_id: "w1", name: "براند كوتون", vertical: "apparel", last_used_at: null },
    { id: "w2", tenant_id: "t2", workspace_id: "w2", name: "مطعم النيل", vertical: "restaurant", last_used_at: null },
  ],
};

describe("ChooseApp — the one-click choice screen (new device only)", () => {
  const renderChoose = (entry = "/choose-app?returnTo=%2Finbox") =>
    render(
      <ThemeProvider><MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/choose-app" element={<ChooseApp />} />
          <Route path="/inbox" element={<div>inbox page</div>} />
          <Route path="/dashboard" element={<div>dashboard page</div>} />
          <Route path="/apps/new" element={<div>new app page</div>} />
        </Routes>
      </MemoryRouter></ThemeProvider>,
    );

  beforeEach(() => {
    mockUseAuth.mockReturnValue({ user: twoAppUser, switchApp });
  });

  it("lists the account's apps as cards — one click to enter, no form", async () => {
    renderChoose();
    expect(await screen.findByText("براند كوتون")).toBeTruthy();
    expect(screen.getByText("مطعم النيل")).toBeTruthy();
    // no form on this screen: no email, no password field
    expect(screen.queryByLabelText(/البريد الإلكتروني/)).toBeNull();
    expect(screen.queryByLabelText(/كلمة المرور/)).toBeNull();
  });

  it("one click switches the app and resumes the deep link (returnTo survives)", async () => {
    renderChoose();
    fireEvent.click(await screen.findByText("مطعم النيل"));
    expect(switchApp).toHaveBeenCalledWith(expect.objectContaining({ id: "w2" }), "/inbox");
  });

  it("without a returnTo it lands on the dashboard", async () => {
    renderChoose("/choose-app");
    fireEvent.click(await screen.findByText("براند كوتون"));
    expect(switchApp).toHaveBeenCalledWith(expect.objectContaining({ id: "w1" }), "/dashboard");
  });

  it("offers + new app from the picker", async () => {
    renderChoose();
    fireEvent.click(await screen.findByText(/تطبيق جديد/));
    expect(await screen.findByText("new app page")).toBeTruthy();
  });
});

describe("AppSwitcher — inside the profile card, never a logout", () => {
  // HAMED, 2026-12-08: «حطي ده كمان في كارت البروفايل» — the switcher is
  // a section of the profile/account menu, not a standalone sidebar pill.
  const renderSwitcher = () =>
    render(
      <ThemeProvider><MemoryRouter initialEntries={["/dashboard"]}>
        <I18nProvider forceLang="ar">
          <Routes>
            <Route
              path="/dashboard"
              element={(
                <DropdownMenu open>
                  <DropdownMenuContent>
                    <AppSwitcher />
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            />
            <Route path="/apps/new" element={<div>new app page</div>} />
          </Routes>
        </I18nProvider>
      </MemoryRouter></ThemeProvider>,
    );

  beforeEach(() => {
    mockUseAuth.mockReturnValue({ user: twoAppUser, switchApp });
  });

  it("lists the account's apps in the profile card, current one checked", async () => {
    renderSwitcher();
    // no last app is stored and none was used, so the first app is current
    expect(await screen.findByText("تطبيقاتي — بدّل بضغطة واحدة")).toBeTruthy();
    expect(screen.getByText("براند كوتون")).toBeTruthy();
    expect(screen.getByText("مطعم النيل")).toBeTruthy();
    expect(screen.getByText("براند كوتون").closest('[role="menuitem"]').getAttribute("aria-current")).toBe("true");
  });

  it("one click on another app switches — no logout, no password, no reload to login", async () => {
    renderSwitcher();
    fireEvent.click(await screen.findByText("مطعم النيل"));
    expect(switchApp).toHaveBeenCalledWith(expect.objectContaining({ id: "w2" }));
    expect(switchApp).toHaveBeenCalledTimes(1);
  });

  it("offers + new app from the switcher", async () => {
    renderSwitcher();
    fireEvent.click(await screen.findByText(/تطبيق جديد/));
    expect(await screen.findByText("new app page")).toBeTruthy();
  });

  it("a single-app account shows no other app to switch to", async () => {
    mockUseAuth.mockReturnValue({
      user: { ...twoAppUser, tenants: twoAppUser.tenants.slice(0, 1), apps: twoAppUser.apps.slice(0, 1) },
      switchApp,
    });
    renderSwitcher();
    expect(await screen.findByText("براند كوتون")).toBeTruthy();
    expect(screen.queryByText("مطعم النيل")).toBeNull();
    expect(screen.getByText(/تطبيق جديد/)).toBeTruthy();
  });
});

describe("useActiveSector — the resolver reads the app entity", () => {
  it("reads the active app's vertical, not tenants[0].sector", () => {
    const user = {
      ...twoAppUser,
      apps: [
        { ...twoAppUser.apps[0], last_used_at: null },
        { ...twoAppUser.apps[1], last_used_at: "2026-12-07T10:00:00Z" },
      ],
    };
    mockUseAuth.mockReturnValue({ user });
    const { result } = renderHook(() => useActiveSector());
    expect(result.current.sector).toBe("restaurant");
    expect(result.current.isRestaurants).toBe(true);
    expect(result.current.isApparel).toBe(false);
  });

  it("falls back to general with no user and no stored sector", () => {
    mockUseAuth.mockReturnValue({ user: null });
    const { result } = renderHook(() => useActiveSector());
    expect(result.current.sector).toBe("general");
  });
});

describe("NewApp — + new app runs signup steps 2–3 only", () => {
  const VERTICALS = [
    { id: "apparel", name_ar: "ملابس", tagline_ar: "بيع ملابس بمقاسات وألوان", icon: "shirt", colour_primary: "#7c5cbf", available: true, coming_soon: false },
    { id: "restaurant", name_ar: "مطعم", tagline_ar: "قوائم وطاولات", icon: "utensils", colour_primary: "#c2410c", available: false, coming_soon: true },
  ];

  function renderNew() {
    render(
      <ThemeProvider><MemoryRouter initialEntries={["/apps/new"]}>
        <Routes>
          <Route path="/apps/new" element={<NewApp />} />
          <Route path="/dashboard" element={<div>dashboard page</div>} />
        </Routes>
      </MemoryRouter></ThemeProvider>,
    );
  }

  beforeEach(() => {
    mockUseAuth.mockReturnValue({ user: twoAppUser, switchApp });
    publicApi.mockResolvedValue(VERTICALS);
    api.mockResolvedValue({ tenant_id: "t9", workspace_id: "w9", id: "w9" });
  });

  it("creates the app from the cards + shop data, names its price first, and enters it", async () => {
    renderNew();
    fireEvent.click(await screen.findByText("ملابس"));
    fireEvent.click(screen.getByText("التالي"));
    expect(await screen.findByText(/تجربة مجانية 14 يوماً/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/اسم المحل/), { target: { value: "متجري الثاني" } });
    fireEvent.change(screen.getByLabelText(/رقم الهاتف/), { target: { value: "01012345678" } });
    fireEvent.click(screen.getByText("إنشاء التطبيق"));
    await waitFor(() =>
      expect(api).toHaveBeenCalledWith(
        "/apps",
        expect.objectContaining({
          method: "POST",
          body: expect.objectContaining({ vertical: "apparel", sector: "apparel", shop_name: "متجري الثاني", plan_code: "starter" }),
        }),
      ),
    );
    expect(switchApp).toHaveBeenCalledWith(
      expect.objectContaining({ name: "متجري الثاني", vertical: "apparel" }),
      "/dashboard",
    );
  });

  it("has a clear cancel/back to the dashboard on both steps (#16)", async () => {
    renderNew();
    // Step 2: cancel is visible up front, not only a footer link below the cards.
    fireEvent.click(screen.getByRole("button", { name: /إلغاء/ }));
    expect(await screen.findByText("dashboard page")).toBeTruthy();
  });

  it("cancel is still available on the shop-data step (#16)", async () => {
    renderNew();
    fireEvent.click(await screen.findByText("ملابس"));
    fireEvent.click(screen.getByText("التالي"));
    expect(await screen.findByText(/تجربة مجانية 14 يوماً/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /إلغاء/ }));
    expect(await screen.findByText("dashboard page")).toBeTruthy();
    expect(api).not.toHaveBeenCalledWith("/apps", expect.anything());
  });

  it("a restaurant collects tables, not branches", async () => {
    publicApi.mockResolvedValue(
      VERTICALS.map((v) => (v.id === "restaurant" ? { ...v, available: true, coming_soon: false } : v)),
    );
    renderNew();
    fireEvent.click(await screen.findByText("مطعم"));
    fireEvent.click(screen.getByText("التالي"));
    expect(await screen.findByLabelText(/عدد الطاولات/)).toBeTruthy();
    expect(screen.queryByLabelText(/عدد الفروع/)).toBeNull();
  });
});
