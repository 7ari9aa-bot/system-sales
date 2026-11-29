// @vitest-environment node
import React from "react";
import { renderToString } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

// Server rendering has no browser: stub only what this page reads while rendering, so anything
// else undefined still throws (which is the point).
const store = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), clear: () => m.clear() };
};
vi.stubGlobal("localStorage", store());
vi.stubGlobal("sessionStorage", store());
vi.stubGlobal("window", {
  location: { href: "http://t/x", search: "", pathname: "/x", origin: "http://t", hash: "" },
  localStorage,
  sessionStorage,
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
  addEventListener() {},
  removeEventListener() {},
});
vi.stubGlobal("document", { documentElement: { lang: "ar", dir: "rtl", classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {} }, cookie: "", title: "" });
vi.stubGlobal("navigator", { language: "ar", languages: ["ar"] });

vi.mock("@/lib/api", () => ({ api: vi.fn() }));

const { default: RegisterComplete } = await import("./RegisterComplete");

const html = (url) =>
  renderToString(
    <MemoryRouter initialEntries={[url]}>
      <RegisterComplete />
    </MemoryRouter>,
  );

describe("the Google completion screen", () => {
  it("asks for the shop, never for an email or a password", () => {
    const page = html("/register/complete?ticket=" + "t".repeat(40) + "&app=apparel");
    expect(page).toContain("اسم المحل");
    expect(page).toContain("اسمك");
    expect(page).toContain("رقم التليفون");
    expect(page).toContain("عدد الفروع");
    expect(page).not.toContain("كلمة المرور");
    expect(page).not.toContain("تأكيد كلمة المرور");
  });

  it("says the attempt expired instead of rendering a form that cannot work", () => {
    const page = html("/register/complete");
    expect(page).toContain("انتهت صلاحية المحاولة");
    expect(page).not.toContain("اسم المحل");
  });
});
