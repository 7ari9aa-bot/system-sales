/**
 * The dashboard sidebar account pill shows the BRAND name, not the email
 * (HAMED, 2026-12-07). The pill used to render only `{userEmail}` — the full
 * email address — while the brand name sat unused in `user.tenants[].name`.
 *
 * Failing-first: written before the fix, against the unfixed code.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import Sidebar from "./Sidebar";

// The production test account (Worker B, read-only census 2026-12-07).
const TEST_USER = {
  id: "440b0097-4031-4ee0-bbb7-11a889ebaa9c",
  full_name: "لونا اختبار",
  email: "luna.fihrist.test.20261206@example.com",
  tenants: [
    {
      id: "47f02b55-782b-4c74-9548-d2d71e98d2d4",
      name: "متجر اختبار لونا",
      slug: "mtjr-akhtbar-lwna",
      role_code: "owner",
    },
  ],
};

vi.mock("@/lib/api", () => ({
  getTokens: () => ({ session: true }),
  apiCached: () => new Promise(() => {}),
  peekCache: () => null,
  getWorkspaceScope: () => ({ workspaceId: null, locationId: null }),
  subscribeCache: () => () => {},
}));

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({ user: TEST_USER, logout: vi.fn() }),
}));

vi.mock("@/hooks/useSalesStats", () => ({ default: () => null }));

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

vi.mock("@/lib/themeContext", () => ({
  useTheme: () => ({ theme: "light", setTheme: vi.fn() }),
}));

function renderSidebar(props = {}) {
  return renderToStaticMarkup(
    <I18nProvider>
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Sidebar open={false} {...props} />
      </MemoryRouter>
    </I18nProvider>,
  );
}

describe("Sidebar account pill", () => {
  test("the collapsed pill shows the brand name, not the email", () => {
    const html = renderSidebar();
    expect(html).toContain("متجر اختبار لونا");
    expect(html).not.toContain("luna.fihrist.test.20261206@example.com");
    expect(html).not.toContain("luna.fihrist.test.20261206");
  });

  test("the mobile drawer pill shows the brand name, not the email", () => {
    const html = renderSidebar({ open: true, onClose: vi.fn() });
    expect(html).toContain("متجر اختبار لونا");
    expect(html).not.toContain("luna.fihrist.test.20261206@example.com");
  });

  test("the avatar circle carries the brand initial, not the person's", () => {
    const html = renderSidebar();
    // The avatar's own letter: the span inside the rounded-full circle.
    // Scoped to that element — the old whole-page
    // `not.toMatch(/<span[^>]*>ل[^<]*<\/span>/)` would also trip on any
    // unrelated sidebar span starting with "ل" (a nav label, a badge).
    // Brand initial "م"; before the fix the avatar fell back to the
    // person's initials.
    const avatar = html.match(/<div[^>]*rounded-full[^>]*><span[^>]*>([^<]*)<\/span>/);
    expect(avatar).not.toBeNull();
    expect(avatar[1]).toBe("م");
  });
});

describe("Sidebar has no channels entry (HAMED, 2026-12-08)", () => {
  test("the main sidebar does not duplicate the settings channels page", () => {
    // «زرار القنوات بيودي على الاعدادات ليه؟؟؟ وحاطط القنوات ليه في
    // السايد بار برضو؟؟» — channel connection lives in Settings
    // (/settings/channels); the daily surface here is الرسائل (/inbox).
    const html = renderSidebar();
    expect(html).not.toContain('href="/settings/channels"');
    expect(html).not.toMatch(/القنوات/);
    expect(html).toContain('href="/inbox"');
    expect(html).toContain('href="/customers"');
  });

  test("no separate customer-account entry: the account is the profile", () => {
    // HAMED, 2026-12-23: حساب العميل (دين/عربون) opens from the customer's
    // name in /customers, so the sidebar carries no account entry.
    const html = renderSidebar();
    expect(html).not.toContain('href="/customers/account"');
    expect(html).not.toContain("حساب العميل");
    expect(html).toContain('href="/customers"');
  });

  test("no standalone app-switcher pill in the sidebar body", () => {
    // App switching moved into the profile card (closed here, so its
    // section is not rendered); the sidebar body carries no pill.
    const html = renderSidebar();
    expect(html).not.toContain("تطبيقاتك");
    expect(html).not.toContain("تطبيق جديد");
  });
});
