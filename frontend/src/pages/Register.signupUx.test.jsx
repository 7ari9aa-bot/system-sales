// @vitest-environment node
import React from "react";
import { renderToString } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

// Same server-render stubs as authPagesRender.test.jsx: no DOM library needed.
const store = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), clear: () => m.clear() };
};
{
  vi.stubGlobal("localStorage", store());
  vi.stubGlobal("sessionStorage", store());
  vi.stubGlobal("window", {
    location: { href: "http://t/register", search: "", pathname: "/register", origin: "http://t", hash: "" },
    localStorage,
    sessionStorage,
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    addEventListener() {},
    removeEventListener() {},
  });
  vi.stubGlobal("document", { documentElement: { lang: "ar", dir: "rtl", classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {} }, cookie: "", title: "" });
  vi.stubGlobal("navigator", { language: "ar", languages: ["ar"] });
}

const { AuthProvider } = await import("@/lib/AuthContext");
const { ThemeProvider } = await import("@/lib/themeContext");
const { default: Register } = await import("./Register");
const { default: VerticalCardGrid } = await import("@/components/auth/VerticalCardGrid");

function renderRegister() {
  return renderToString(
    <ThemeProvider><MemoryRouter initialEntries={["/register"]}>
      <AuthProvider>
        <Register />
      </AuthProvider>
    </MemoryRouter></ThemeProvider>,
  );
}

describe("Register step 1 (UX pass findings 6-8)", () => {
  it("disables native browser validation bubbles (Arabic inline errors instead)", () => {
    expect(renderRegister()).toContain("novalidate");
  });

  it("marks the optional full-name field اختياري", () => {
    expect(renderRegister()).toContain("اختياري");
  });

  it("stacks password and confirm (no two-column grid) with a show/hide eye on both", () => {
    const html = renderRegister();
    expect(html).not.toContain("sm:grid-cols-2");
    expect(html.match(/aria-label="إظهار كلمة المرور"/g)).toHaveLength(2);
  });

  it("runs the step indicator right-to-left for Arabic with legible titles", () => {
    const html = renderRegister();
    expect(html).toContain('dir="rtl"');
    expect(html).not.toContain("text-[10.5px]");
    expect(html).toContain('aria-current="step"');
  });
});

describe("VerticalCardGrid descriptions (UX pass finding 5)", () => {
  it("shows the one-line explanation under each card name", () => {
    const html = renderToString(
      <VerticalCardGrid
        locale="ar"
        selectedId=""
        onSelect={() => {}}
        verticals={[
          { id: "apparel", name_ar: "ملابس", tagline_ar: "بيع ملابس", description_ar: "اختره إذا كنت تبيع ملابس وتحتاج إلى مقاسات وألوان.", icon: "shirt", colour_primary: "#000000", available: true, coming_soon: false },
          { id: "retail", name_ar: "تجارة عامة", tagline_ar: "بيع منتجات", description_ar: "اختره إذا كنت تبيع منتجات متنوعة لا تحتاج إلى مقاسات.", icon: "shopping-bag", colour_primary: "#000000", available: true, coming_soon: false },
        ]}
      />,
    );
    expect(html).toContain("اختره إذا كنت تبيع ملابس وتحتاج إلى مقاسات وألوان.");
    expect(html).toContain("اختره إذا كنت تبيع منتجات متنوعة لا تحتاج إلى مقاسات.");
  });
});
