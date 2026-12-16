import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { I18nProvider } from "@/lib/i18n";
import SettingsSubNav, { guardUnsavedNavigation } from "./SettingsSubNav.jsx";

describe("SettingsSubNav", () => {
  it("marks the current page and links its siblings", () => {
    const out = renderToStaticMarkup(
      <MemoryRouter>
        <I18nProvider forceLang="ar">
          <SettingsSubNav
            current="/settings/staff/pin"
            items={[
              { to: "/settings/staff", label: "الموظفون" },
              { to: "/settings/staff/pin", label: "الرقم السري" },
            ]}
          />
        </I18nProvider>
      </MemoryRouter>,
    );
    expect(out).toContain('href="/settings/staff"');
    expect(out).toContain('aria-current="page"');
  });

  it("unsaved guard blocks navigation only when dirty and unconfirmed", () => {
    const t = (key, fallback) => fallback;
    const clean = { preventDefault: vi.fn() };
    guardUnsavedNavigation(clean, false, t);
    expect(clean.preventDefault).not.toHaveBeenCalled();

    const dirty = { preventDefault: vi.fn() };
    vi.stubGlobal("window", { confirm: vi.fn(() => false) });
    guardUnsavedNavigation(dirty, true, t);
    expect(window.confirm).toHaveBeenCalledWith(
      expect.stringContaining("تغييرات غير محفوظة"),
    );
    expect(dirty.preventDefault).toHaveBeenCalled();

    const confirmed = { preventDefault: vi.fn() };
    window.confirm.mockReturnValue(true);
    guardUnsavedNavigation(confirmed, true, t);
    expect(confirmed.preventDefault).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
