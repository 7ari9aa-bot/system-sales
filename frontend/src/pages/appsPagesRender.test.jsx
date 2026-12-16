// @vitest-environment jsdom
// jsdom renders of the wizard are slow on the shared-CPU sandbox; the
// default 5s test timeout flakes under parallel load.
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi, beforeEach } from "vitest";

vi.setConfig({ testTimeout: 20000 });
import { MemoryRouter, Routes, Route } from "react-router-dom";
import fs from "node:fs";
import path from "node:path";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(),
  publicApi: vi.fn(),
  apiUrl: (p) => `https://api.test${p}`,
  getTokens: () => null,
  setTokens: vi.fn(),
  clearStoredScope: vi.fn(),
  prefetchDashboard: vi.fn(),
  ApiError: class ApiError extends Error {
    constructor(message, opts = {}) {
      super(message);
      this.status = opts.status;
      this.code = opts.code;
    }
  },
}));

// The art panel draws on a canvas: jsdom has no 2D context, so its effect
// throws on mount. It is decorative; the auth shell renders without it.
vi.mock("@/components/AuthArtPanel", () => ({ default: () => null }));

// SetupChecklist reads real completion (A30): stub its data hooks.
vi.mock("@/hooks/useSalesStats", () => ({ default: () => null }));
vi.mock("@/hooks/useRealData", () => ({ useRealChannels: () => ({ channels: [] }) }));
vi.mock("@/cashier/api/managerPins", () => ({
  managerPins: { getMe: () => Promise.resolve({ has_pin: false }) },
}));

const { api, publicApi } = await import("@/lib/api");
const { AuthProvider } = await import("@/lib/AuthContext");
const { ThemeProvider } = await import("@/lib/themeContext");
const { LanguageProvider } = await import("@/lib/marketing-i18n");
const { I18nProvider } = await import("@/lib/i18n");
const { default: Register } = await import("./Register");
const { default: VerifyEmail } = await import("./VerifyEmail");
const { default: ConfirmEmailChange } = await import("./ConfirmEmailChange");
const { default: SetupChecklist } = await import("./SetupChecklist");

afterEach(() => cleanup());
beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  // The register wizard persists a draft (A06): isolate tests from it.
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

const VERTICALS = [
  { id: "apparel", name_ar: "ملابس", tagline_ar: "بيع ملابس بمقاسات وألوان", icon: "shirt", colour_primary: "#7c5cbf", available: true, coming_soon: false },
  { id: "retail", name_ar: "تجارة عامة", tagline_ar: "بيع منتجات متنوعة", icon: "shopping-bag", colour_primary: "#0e7490", available: true, coming_soon: false },
  { id: "shoes", name_ar: "أحذية", tagline_ar: "بيع أحذية بمقاسات", icon: "footprints", colour_primary: "#b45309", available: false, coming_soon: true },
  { id: "restaurant", name_ar: "مطعم", tagline_ar: "قوائم وطاولات", icon: "utensils", colour_primary: "#c2410c", available: false, coming_soon: true },
];

describe("Register — the 5-step signup", () => {
  const renderRegister = (entry = "/register?country=SA&plan=pro") =>
    render(
      <ThemeProvider><MemoryRouter initialEntries={[entry]}>
        <LanguageProvider>
          <AuthProvider>
            <Routes>
              <Route path="/register" element={<Register />} />
              <Route path="/verify-email" element={<div>verify page</div>} />
            </Routes>
          </AuthProvider>
        </LanguageProvider>
      </MemoryRouter></ThemeProvider>,
    );

  beforeEach(() => {
    publicApi.mockResolvedValue(VERTICALS);
    api.mockResolvedValue({});
  });

  it("is a stepped flow: identity first, not one long form", async () => {
    renderRegister();
    expect(await screen.findByLabelText(/البريد الإلكتروني/)).toBeTruthy();
    // step 2's cards and step 3's shop name are NOT on the first screen
    expect(screen.queryByText("بيع ملابس بمقاسات وألوان")).toBeNull();
    expect(screen.queryByLabelText(/اسم المحل/)).toBeNull();
  });

  it("refuses a short password on step 1 — the server wants 12", async () => {
    renderRegister();
    fireEvent.change(await screen.findByLabelText(/البريد الإلكتروني/), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), { target: { value: "short" } });
    fireEvent.change(screen.getByLabelText(/تأكيد كلمة المرور/), { target: { value: "short" } });
    fireEvent.click(screen.getByText("التالي"));
    expect(await screen.findByText(/كلمة المرور 12 حرفاً على الأقل — اختر كلمة أطول/)).toBeTruthy();
    expect(api).not.toHaveBeenCalled();
  });

  it("step 2 shows visual cards with no default, the irreversibility rule on selection, and no dead-end for coming-soon cards", async () => {
    renderRegister();
    fireEvent.change(await screen.findByLabelText(/البريد الإلكتروني/), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), { target: { value: "123456789012" } });
    fireEvent.change(screen.getByLabelText(/تأكيد كلمة المرور/), { target: { value: "123456789012" } });
    fireEvent.click(screen.getByText("التالي"));

    expect(await screen.findByText("بيع ملابس بمقاسات وألوان")).toBeTruthy();
    // nothing pre-selected: the irreversibility rule is not shown yet
    expect(screen.queryByText(/سيبقى تطبيق/)).toBeNull();
    // a coming-soon card is a card, not a dead-end link: no contact-sales link anywhere
    expect(screen.queryByText(/تواصل مع المبيعات/)).toBeNull();
    fireEvent.click(screen.getByText("أحذية"));
    expect(await screen.findByText(/تطبيق أحذية لسه مش جاهز/)).toBeTruthy();
    expect(screen.queryByText(/سيبقى تطبيق/)).toBeNull();
    expect(screen.getByText("التالي").disabled).toBe(true);
    // picking a live card states the rule BEFORE confirming
    fireEvent.click(screen.getByText("ملابس"));
    expect(await screen.findByText(/سيبقى تطبيق ملابس/)).toBeTruthy();
    expect(screen.getByText("التالي").disabled).toBe(false);
  }, 20000);

  it("honours ?country= from pricing and ?plan=, and ?sector= preselects the card", async () => {
    renderRegister("/register?country=SA&plan=pro&sector=retail");
    fireEvent.change(await screen.findByLabelText(/البريد الإلكتروني/), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), { target: { value: "123456789012" } });
    fireEvent.change(screen.getByLabelText(/تأكيد كلمة المرور/), { target: { value: "123456789012" } });
    fireEvent.click(screen.getByText("التالي"));
    await screen.findByText("بيع ملابس بمقاسات وألوان");
    // the retail card arrived pre-selected from the URL
    expect(screen.getByText(/سيبقى تطبيق تجارة عامة/)).toBeTruthy();
    fireEvent.click(screen.getByText("التالي"));
    const country = await screen.findByLabelText(/الدولة والعملة/);
    expect(country.value).toBe("SA");
    fireEvent.change(screen.getByLabelText(/اسم المحل/), { target: { value: "متجري" } });
    fireEvent.change(screen.getByLabelText(/رقم الهاتف/), { target: { value: "0512345678" } });
    fireEvent.click(screen.getByText("التالي"));
    // step 4: the plan from the URL is the selected plan
    const pro = await screen.findByRole("radio", { name: /Pro/ });
    expect(pro.getAttribute("aria-checked")).toBe("true");
  });

  it("an unknown ?country= falls back to EG instead of breaking", async () => {
    renderRegister("/register?country=XX");
    fireEvent.change(await screen.findByLabelText(/البريد الإلكتروني/), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), { target: { value: "123456789012" } });
    fireEvent.change(screen.getByLabelText(/تأكيد كلمة المرور/), { target: { value: "123456789012" } });
    fireEvent.click(screen.getByText("التالي"));
    fireEvent.click(await screen.findByText("ملابس"));
    fireEvent.click(screen.getByText("التالي"));
    expect((await screen.findByLabelText(/الدولة والعملة/)).value).toBe("EG");
  });

  it("enforces the terms checkbox client-side, then registers and goes to the code screen", async () => {
    renderRegister();
    fireEvent.change(await screen.findByLabelText(/البريد الإلكتروني/), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), { target: { value: "123456789012" } });
    fireEvent.change(screen.getByLabelText(/تأكيد كلمة المرور/), { target: { value: "123456789012" } });
    fireEvent.click(screen.getByText("التالي"));
    fireEvent.click(await screen.findByText("ملابس"));
    fireEvent.click(screen.getByText("التالي"));
    fireEvent.change(await screen.findByLabelText(/اسم المحل/), { target: { value: "متجري" } });
    fireEvent.change(screen.getByLabelText(/رقم الهاتف/), { target: { value: "0512345678" } });
    fireEvent.click(screen.getByText("التالي"));
    await screen.findByText("Starter");
    fireEvent.click(screen.getByText("إنشاء الحساب وبدء التشغيل"));
    expect(await screen.findByText(/وافق على شروط الاستخدام وسياسة الخصوصية أولاً/)).toBeTruthy();
    expect(api).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText(/أوافق على شروط الاستخدام/));
    fireEvent.click(screen.getByText("إنشاء الحساب وبدء التشغيل"));
    await waitFor(() => expect(api).toHaveBeenCalledWith("/auth/register", expect.objectContaining({
      method: "POST",
      body: expect.objectContaining({ email: "a@b.c", sector: "apparel", country_code: "SA", plan_code: "pro", terms_accepted: true }),
    })));
    expect(await screen.findByText("verify page")).toBeTruthy();
  }, 20000);

  it("Google sign-up is offered on step 1 and skips the password fields", async () => {
    renderRegister();
    const google = (await screen.findByText("التسجيل بجوجل")).closest("button");
    expect(google).toBeTruthy();
    fireEvent.click(google);
    // Straight to choosing the app — no email/password asked on this path.
    expect(await screen.findByText("ملابس")).toBeTruthy();
    expect(screen.queryByLabelText("كلمة المرور")).toBeNull();
  });

  it("the Google button carries the chosen app, plan and country", async () => {
    renderRegister();
    fireEvent.change(await screen.findByLabelText(/البريد الإلكتروني/), { target: { value: "a@b.c" } });
    fireEvent.change(screen.getByLabelText("كلمة المرور"), { target: { value: "123456789012" } });
    fireEvent.change(screen.getByLabelText(/تأكيد كلمة المرور/), { target: { value: "123456789012" } });
    fireEvent.click(screen.getByText("التالي"));
    fireEvent.click(await screen.findByText("ملابس"));
    fireEvent.click(screen.getByText("التالي"));
    fireEvent.change(await screen.findByLabelText(/اسم المحل/), { target: { value: "متجري" } });
    fireEvent.change(screen.getByLabelText(/رقم الهاتف/), { target: { value: "0512345678" } });
    fireEvent.click(screen.getByText("التالي"));
    // Google signs up on the last step, once the shop name it must carry exists
    await screen.findByText("Starter");
    // A08: a BUTTON, not an anchor — no href for middle-click/copy-link to
    // bypass the terms + shop-name gate with.
    const google = screen.getByText(/التسجيل السريع بجوجل/).closest("button");
    expect(google).toBeTruthy();
    expect(google.getAttribute("href")).toBeNull();
    fireEvent.click(google);
    expect(await screen.findByText(/وافق على شروط الاستخدام/)).toBeTruthy();
  });
});

describe("VerifyEmail — code entry, not a link", () => {
  const renderVerify = (entry = "/verify-email?email=a%40b.c") =>
    render(
      <ThemeProvider><MemoryRouter initialEntries={[entry]}>
        <LanguageProvider>
          <VerifyEmail />
        </LanguageProvider>
      </MemoryRouter></ThemeProvider>,
    );

  beforeEach(() => {
    publicApi.mockImplementation(async (path) => {
      if (path === "/auth/resend-verification") return null;
      if (path === "/auth/verify-email") return {};
      return null;
    });
  });

  it("shows a code entry, sends a code on first arrival, and never auto-confirms from a link", async () => {
    renderVerify();
    expect(await screen.findByLabelText(/الرقم 1 من 6/)).toBeTruthy();
    await waitFor(() => expect(publicApi).toHaveBeenCalledWith("/auth/resend-verification", expect.anything()));
    // nothing was ever verified on mount: no link, no fragment, no token
    expect(publicApi.mock.calls.filter(([p]) => p === "/auth/verify-email")).toHaveLength(0);
  });

  it("a correct code verifies", async () => {
    publicApi.mockImplementation(async (path, { body } = {}) => {
      if (path === "/auth/verify-email") {
        if (body?.code === "123456") return {};
        throw Object.assign(new Error("bad"), { code: "verification_code_invalid" });
      }
      return null;
    });
    renderVerify();
    fireEvent.change(await screen.findByLabelText(/الرقم 1 من 6/), { target: { value: "123456" } });
    fireEvent.click(screen.getByText("تأكيد الكود"));
    expect(await screen.findByText(/تم تأكيد بريدك/)).toBeTruthy();
    expect(publicApi).toHaveBeenCalledWith("/auth/verify-email", { body: { email: "a@b.c", code: "123456" } });
  });

  it("a correct code with a session signs in straight to setup — no manual re-login", async () => {
    publicApi.mockImplementation(async (path, { body } = {}) => {
      if (path === "/auth/verify-email") {
        if (body?.code === "123456") {
          return {
            verified: true,
            sign_in_required: false,
            session: { access_token: "a", refresh_token: "r", token_type: "bearer", expires_in: 3600 },
          };
        }
        throw Object.assign(new Error("bad"), { code: "verification_code_invalid" });
      }
      return null;
    });
    api.mockImplementation(async (path) => {
      if (path === "/auth/me") return { id: "u1", email: "a@b.c", tenants: [] };
      return null;
    });
    render(
      <ThemeProvider><MemoryRouter initialEntries={["/verify-email?email=a%40b.c&sent=1&returnTo=%2Fsetup"]}>
        <LanguageProvider>
          <AuthProvider>
            <Routes>
              <Route path="/verify-email" element={<VerifyEmail />} />
              <Route path="/setup" element={<div>setup checklist page</div>} />
              <Route path="/login" element={<div>login page</div>} />
            </Routes>
          </AuthProvider>
        </LanguageProvider>
      </MemoryRouter></ThemeProvider>,
    );
    fireEvent.change(await screen.findByLabelText(/الرقم 1 من 6/), { target: { value: "123456" } });
    fireEvent.click(screen.getByText("تأكيد الكود"));
    expect(await screen.findByText("setup checklist page")).toBeTruthy();
    expect(screen.queryByText("login page")).toBeNull();
  });

  it("a wrong code shows a plain-Arabic error and stays on the form", async () => {
    publicApi.mockImplementation(async (path) => {
      if (path === "/auth/verify-email") throw Object.assign(new Error("bad"), { code: "verification_code_invalid" });
      return null;
    });
    renderVerify();
    fireEvent.change(await screen.findByLabelText(/الرقم 1 من 6/), { target: { value: "111111" } });
    fireEvent.click(screen.getByText("تأكيد الكود"));
    expect(await screen.findByText(/كود التأكيد غير صحيح/)).toBeTruthy();
    expect(screen.getByLabelText(/الرقم 1 من 6/)).toBeTruthy();
  });

  it("an expired code shows the expired state with a resend path", async () => {
    publicApi.mockImplementation(async (path) => {
      if (path === "/auth/verify-email") throw Object.assign(new Error("gone"), { code: "verification_code_expired" });
      return null;
    });
    renderVerify();
    fireEvent.change(await screen.findByLabelText(/الرقم 1 من 6/), { target: { value: "111111" } });
    fireEvent.click(screen.getByText("تأكيد الكود"));
    expect(await screen.findByText(/انتهت صلاحية كود التأكيد/)).toBeTruthy();
    expect(screen.getByText(/أرسل كوداً جديداً/)).toBeTruthy();
  });

  it("resend is disabled during the cooldown with a visible countdown", async () => {
    renderVerify();
    const resend = await screen.findByText(/أرسل كوداً جديداً/);
    expect(resend.closest("button").disabled).toBe(true);
    expect(resend.textContent).toMatch(/بعد \d+ ثانية/);
  });

  it("the old link auto-confirm path is gone from the source", () => {
    const raw = fs.readFileSync(path.resolve(__dirname, "./VerifyEmail.jsx"), "utf8");
    // Comments may explain the removal; the CODE must not carry a token.
    const source = raw.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
    expect(source).not.toMatch(/location\.hash/);
    expect(source).not.toMatch(/#token/);
    expect(source).not.toMatch(/tokenFromHash|fragment/);
    expect(source).not.toContain("جارٍ التحقق من الرابط");
  });
});

describe("ConfirmEmailChange — code entry too", () => {
  const renderConfirm = (entry = "/confirm-email-change?email=new%40example.com") =>
    render(
      <ThemeProvider><MemoryRouter initialEntries={[entry]}>
        <LanguageProvider>
          <ConfirmEmailChange />
        </LanguageProvider>
      </MemoryRouter></ThemeProvider>,
    );

  beforeEach(() => {
    publicApi.mockImplementation(async (path, { body } = {}) => {
      if (path === "/auth/email-change/confirm") {
        if (body?.code === "123456") return { status: "applied" };
        throw Object.assign(new Error("bad"), { code: "verification_code_invalid" });
      }
      return null;
    });
  });

  it("shows the new address and a code entry — no link, no fragment", async () => {
    renderConfirm();
    expect(await screen.findByDisplayValue("new@example.com")).toBeTruthy();
    expect(screen.getByLabelText(/الرقم 1 من 6/)).toBeTruthy();
    // A23: the field label actually renders (it was blank in both languages)
    expect(screen.getByText("البريد الجديد")).toBeTruthy();
    expect(publicApi).not.toHaveBeenCalled();
  });

  it("a correct code applies the change", async () => {
    renderConfirm();
    fireEvent.change(await screen.findByLabelText(/الرقم 1 من 6/), { target: { value: "123456" } });
    fireEvent.click(screen.getByText("تأكيد الكود"));
    expect(await screen.findByText(/تم تغيير بريد الحساب/)).toBeTruthy();
    expect(publicApi).toHaveBeenCalledWith("/auth/email-change/confirm", {
      body: { code: "123456", email: "new@example.com" },
    });
  });

  it("a wrong code shows a plain-Arabic error", async () => {
    renderConfirm();
    fireEvent.change(await screen.findByLabelText(/الرقم 1 من 6/), { target: { value: "111111" } });
    fireEvent.click(screen.getByText("تأكيد الكود"));
    expect(await screen.findByText(/كود التأكيد غير صحيح/)).toBeTruthy();
  });

  it("the old link auto-confirm path is gone from the source", () => {
    const raw = fs.readFileSync(path.resolve(__dirname, "./ConfirmEmailChange.jsx"), "utf8");
    // Comments may explain the removal; the CODE must not carry a token.
    const source = raw.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
    expect(source).not.toMatch(/location\.hash/);
    expect(source).not.toMatch(/#token/);
    expect(source).not.toMatch(/tokenFromHash/);
    expect(source).not.toContain("الرابط غير صالح");
  });
});

describe("SetupChecklist — step 5, after login", () => {
  it("shows cards with a time estimate per step, real destinations, and a skip", async () => {
    window.localStorage.setItem("fh_locale", "ar");
    render(
      <ThemeProvider><MemoryRouter initialEntries={["/setup"]}>
        <I18nProvider>
          <Routes>
            <Route path="/setup" element={<SetupChecklist />} />
            <Route path="/dashboard" element={<div>dashboard page</div>} />
          </Routes>
        </I18nProvider>
      </MemoryRouter></ThemeProvider>,
    );
    for (const title of ["أضف أول 5 منتجات", "بيانات المتجر والفاتورة", "اربط واتساب — قريبًا", "الرقم السري للمالك", "جرّب فاتورة"]) {
      expect(await screen.findByText(title)).toBeTruthy();
    }
    // every completable step names how long it takes; WhatsApp is honest
    // about Meta blocking and carries a «قريبًا» chip instead of minutes
    expect(screen.getAllByText(/دقائق|دقيقة/).length).toBeGreaterThanOrEqual(4);
    expect(screen.getByText("قريبًا")).toBeTruthy();
    expect(screen.getByText(/ربط واتساب ما زال يُجهَّز من جانب Meta/)).toBeTruthy();
    // progress counts only steps the owner can actually finish (4, not 5)
    expect(screen.getByText(/أنجزت 0 من 4 خطوات/)).toBeTruthy();
    expect(screen.getByText("أضف أول 5 منتجات").closest("a").getAttribute("href")).toBe("/cashier/products/new");
    expect(screen.getByText("بيانات المتجر والفاتورة").closest("a").getAttribute("href")).toBe("/settings/shop");
    expect(screen.getByText("اربط واتساب — قريبًا").closest("a").getAttribute("href")).toBe("/settings/channels");
    expect(screen.getByText("الرقم السري للمالك").closest("a").getAttribute("href")).toBe("/settings/staff#staff-pin-section");
    expect(screen.getByText("جرّب فاتورة").closest("a").getAttribute("href")).toBe("/cashier/pos");
    fireEvent.click(screen.getByText(/تخطَّ|تخطي/));
    expect(await screen.findByText("dashboard page")).toBeTruthy();
  });

  it("identity completes from the receipt keys (trade name + phone), not never", async () => {
    window.localStorage.setItem("fh_locale", "ar");
    api.mockImplementation(async (path) => {
      if (String(path).startsWith("/settings/effective")) {
        return {
          "business.trade_name": { value: "محل النور" },
          "business.phone": { value: "01001234567" },
        };
      }
      return null;
    });
    render(
      <ThemeProvider><MemoryRouter initialEntries={["/setup"]}>
        <I18nProvider>
          <Routes>
            <Route path="/setup" element={<SetupChecklist />} />
          </Routes>
        </I18nProvider>
      </MemoryRouter></ThemeProvider>,
    );
    expect(await screen.findByText(/أنجزت 1 من 4 خطوات/)).toBeTruthy();
    expect(screen.getByText("تم")).toBeTruthy();
  });
});
