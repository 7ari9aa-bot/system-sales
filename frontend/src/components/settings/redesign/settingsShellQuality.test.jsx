/**
 * Settings-quality slice A (shell/general + search) — failing-first.
 *
 * Luna browsed production settings 2026-12-08: duplicated page titles,
 * card titles clipped under the sticky header, off toggles that read as
 * empty white dots, white-page navigations with no skeleton, silent
 * saves, confession copy, and search results that land without
 * scrolling to / highlighting the control. Each test pins one fix.
 */
import React from "react";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { renderToString } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import { SettingsAccessContext } from "@/components/settings/SettingsAccessContext";
import { canSeeSection } from "@/lib/settingsAccess";
import { SettingsRedesignLayoutBody } from "./SettingsRedesignLayout";
import SettingsRedesignSidebar from "./SettingsRedesignSidebar";
import {
  selectSearchEntry,
  consumePendingSearchHighlight,
  SEARCH_HIGHLIGHT_KEY,
} from "./SettingsSearch";
import { preloadRedesignRoute } from "./settingsRedesignRoutes";
import { Switch } from "@/components/ui/switch";
import { DenseGroup, RedesignPage, RowToggle } from "@/pages/settings/redesign/RedesignRows";
import {
  SettingsSaveFeedbackProvider,
  saveFeedbackReducer,
} from "./SettingsSaveFeedback";
import { saveErrorMessage } from "@/pages/settings/redesign/useRegistryAutosave";

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "u1", full_name: "حامد", email: "hamed@example.com" },
    logout: vi.fn(),
  }),
}));

const OWNER = { roleCode: "owner", permissions: new Set(["settings:read", "settings:write"]) };
const accessValue = (access, loading = false) => ({
  access,
  loading,
  failed: false,
  canSee: (section) => canSeeSection(access, section),
  canWrite: true,
  can: () => true,
});

const renderBody = ({ access = OWNER, loading = false, path = "/settings/shop", page }) =>
  renderToString(
    <I18nProvider forceLang="ar">
      <MemoryRouter initialEntries={[path]}>
        <SettingsAccessContext.Provider value={accessValue(access, loading)}>
          <Routes>
            <Route element={<SettingsRedesignLayoutBody />}>
              <Route
                path="/settings/shop"
                element={page ?? <RedesignPage title="المحل والفروع" sub="بيانات محلك" />}
              />
              <Route path="/settings/notifications" element={<div>NOTIF PAGE</div>} />
            </Route>
          </Routes>
        </SettingsAccessContext.Provider>
      </MemoryRouter>
    </I18nProvider>,
  );

describe("one title per page (finding 1)", () => {
  test("shell header does not duplicate the page h1", () => {
    const html = renderBody({});
    expect((html.match(/<h1/g) || []).length).toBe(1);
    expect(html).toContain("المحل والفروع");
  });

  test("group titles carry line-height + scroll margin under the sticky header", () => {
    const html = renderToString(
      <DenseGroup title="بيانات الفرع">
        <div>row</div>
      </DenseGroup>,
    );
    expect(html).toContain("leading-6");
    expect(html).toContain("scroll-mt-");
  });
});

describe("skeleton + shell survives navigation (finding 4)", () => {
  test("while access loads: skeleton with the CORRECT route title, search stays", () => {
    const html = renderBody({ loading: true, path: "/settings/notifications" });
    expect(html).toContain('data-testid="settings-page-skeleton"');
    expect(html).toContain("التنبيهات");
    expect(html).not.toContain("NOTIF PAGE");
    // The shell (sidebar + search) never unmounts during a transition.
    expect(html).toContain("ابحث بكلماتك");
    expect(html).toContain("المحل والفروع");
  });

  test("preloadRedesignRoute loads a page chunk ahead of navigation, cached", async () => {
    const first = preloadRedesignRoute("/settings/receipt");
    expect(first).toBeInstanceOf(Promise);
    expect(preloadRedesignRoute("/settings/receipt")).toBe(first);
    const mod = await first;
    expect(mod.default).toBeTypeOf("function");
    expect(preloadRedesignRoute("/settings/nope")).toBeNull();
  });
});

describe("voice circle safe area (finding 2)", () => {
  test("settings main keeps bottom room for the idle circle without shifting the column", () => {
    const html = renderBody({});
    expect(html).toContain("rs-settings-main");
    const css = fs.readFileSync(
      path.join(path.dirname(fileURLToPath(import.meta.url)), "redesign.css"),
      "utf-8",
    );
    expect(css).toMatch(/\.rs-settings-main\s*\{[^}]*padding-bottom:\s*144px/);
    // Fidelity fix: the old inline-start gutter misaligned header/main and
    // compressed every page away from the approved prototype.
    expect(css).not.toMatch(/\.rs-settings-main\s*\{[^}]*padding-inline-start/);
  });
});

describe("toggle state is unmistakable (finding 3)", () => {
  test("RowToggle off has a visible track, on is primary, both expose state", () => {
    const off = renderToString(
      <RowToggle label="خيار" checked={false} onChange={() => {}} controlId="t-off" />,
    );
    expect(off).toContain('aria-checked="false"');
    expect(off).toContain('data-state="unchecked"');
    expect(off).toContain("bg-muted-foreground/50");
    expect(off).not.toMatch(/rounded-full transition-colors disabled:opacity-40 bg-muted"/);
    const on = renderToString(
      <RowToggle label="خيار" checked onChange={() => {}} controlId="t-on" />,
    );
    expect(on).toContain('aria-checked="true"');
    expect(on).toContain('data-state="checked"');
    expect(on).toContain("bg-primary");
  });

  test("Radix Switch off track is visible and geometry is direction-pinned", () => {
    const html = renderToString(<Switch checked={false} aria-label="خيار" />);
    expect(html).toContain('dir="ltr"');
    expect(html).toContain("data-[state=unchecked]:bg-muted-foreground/50");
    expect(html).not.toContain("data-[state=unchecked]:bg-input");
  });
});

describe("search lands ON the control (finding 34)", () => {
  const stubStore = () => {
    const store = new Map();
    return {
      store,
      sessionStorage: {
        setItem: (k, v) => store.set(k, v),
        getItem: (k) => store.get(k) ?? null,
        removeItem: (k) => store.delete(k),
      },
    };
  };

  test("queued highlight survives until the control renders (lazy page + data)", async () => {
    const { store, sessionStorage } = stubStore();
    const el = {
      classList: { add: vi.fn(), remove: vi.fn() },
      scrollIntoView: vi.fn(),
      closest: () => null,
      focus: vi.fn(),
      tagName: "INPUT",
    };
    let present = false;
    const doc = {
      getElementById: () => (present ? el : null),
      querySelector: () => null,
    };
    sessionStorage.setItem(SEARCH_HIGHLIGHT_KEY, "receipt-show-tax");
    const done = consumePendingSearchHighlight(sessionStorage, {
      document: doc,
      timeoutMs: 2000,
      intervalMs: 10,
    });
    // Control not rendered yet: key must NOT be deleted (the old bug).
    expect(store.has(SEARCH_HIGHLIGHT_KEY)).toBe(true);
    present = true;
    await expect(done).resolves.toBe(true);
    expect(el.scrollIntoView).toHaveBeenCalled();
    expect(el.classList.add).toHaveBeenCalledWith("settings-search-flash");
    expect(store.has(SEARCH_HIGHLIGHT_KEY)).toBe(false);
  });

  test("same-route selection highlights immediately instead of only queuing", async () => {
    const el = {
      classList: { add: vi.fn(), remove: vi.fn() },
      scrollIntoView: vi.fn(),
      closest: () => null,
      focus: vi.fn(),
      tagName: "BUTTON",
    };
    const doc = { getElementById: () => el, querySelector: () => null };
    const { sessionStorage } = stubStore();
    selectSearchEntry(
      { route: "/settings/receipt", controlId: "receipt-show-tax" },
      { navigate: vi.fn(), pathname: "/settings/receipt", sessionStorage, document: doc },
    );
    expect(el.scrollIntoView).toHaveBeenCalled();
    expect(el.classList.add).toHaveBeenCalledWith("settings-search-flash");
  });
});

describe("confession copy + sidebar label (finding 5)", () => {
  test("Advanced toggle is one short line, not a wrapping sentence", () => {
    const html = renderToString(
      <I18nProvider forceLang="ar">
        <MemoryRouter initialEntries={["/settings/shop"]}>
          <SettingsRedesignSidebar
            user={{ full_name: "حامد", email: "hamed@example.com" }}
            access={OWNER}
            onLogout={() => {}}
          />
        </MemoryRouter>
      </I18nProvider>,
    );
    expect(html).toContain("إعدادات متقدمة");
    expect(html).not.toContain("إعدادات متقدمة: الخطة والفوترة، الفوترة الإلكترونية، الباركود");
  });

  test("shell files carry no internal-state confession phrases", () => {
    const here = path.dirname(fileURLToPath(import.meta.url));
    const files = [
      "SettingsRedesignLayout.jsx",
      "SettingsRedesignSidebar.jsx",
      "SettingsSearch.jsx",
      "SettingsRedesignPlaceholder.jsx",
      "settingsSearchIndex.js",
      "SettingsRow.jsx",
    ];
    const banned = ["مالهمش حقل", "مش موجودة في النظام", "لا يوجد مسار دفع", "قيد التجهيز", "تُبنى الآن", "وليست إعداداً"];
    for (const file of files) {
      const source = fs.readFileSync(path.join(here, file), "utf-8");
      for (const phrase of banned) {
        expect(source, `${file} contains «${phrase}»`).not.toContain(phrase);
      }
    }
  });
});

describe("one save-confirmation mechanism (finding 6)", () => {
  test("saved pill is fixed/visible; error pill stays with a dismiss", () => {
    const saved = renderToString(
      <I18nProvider forceLang="ar">
        <SettingsSaveFeedbackProvider initialFeedback={{ kind: "saved", message: "", seq: 1 }}>
          <div>page</div>
        </SettingsSaveFeedbackProvider>
      </I18nProvider>,
    );
    expect(saved).toContain('data-testid="settings-save-feedback"');
    expect(saved).toContain("تم الحفظ");
    const error = renderToString(
      <I18nProvider forceLang="ar">
        <SettingsSaveFeedbackProvider
          initialFeedback={{ kind: "error", message: "ما اتحفظش. جرّب تاني.", seq: 1 }}
        >
          <div>page</div>
        </SettingsSaveFeedbackProvider>
      </I18nProvider>,
    );
    expect(error).toContain('role="alert"');
    expect(error).toContain("ما اتحفظش");
    expect(error).toContain('aria-label="إغلاق"');
  });

  test("reducer: a new outcome replaces the old, dismiss clears", () => {
    const saved = saveFeedbackReducer(null, { type: "saved" });
    expect(saved.kind).toBe("saved");
    const error = saveFeedbackReducer(saved, { type: "error", message: "x" });
    expect(error.kind).toBe("error");
    expect(saveFeedbackReducer(error, { type: "dismiss" })).toBeNull();
  });

  test("save errors are Arabic: server Arabic kept, raw English replaced", () => {
    expect(saveErrorMessage(new Error("الرقم ده مستخدم قبل كده"))).toContain("مستخدم");
    expect(saveErrorMessage(new Error("500 Internal Server Error"))).toMatch(/ما اتحفظش/);
    expect(saveErrorMessage(null)).toMatch(/ما اتحفظش/);
  });
});
