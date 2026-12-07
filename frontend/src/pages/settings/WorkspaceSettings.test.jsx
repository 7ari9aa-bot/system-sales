/**
 * The workspace section: one page — workspace data (2026-12-07).
 *
 * Overview, ownership, the workspace switcher and shared defaults are gone:
 * the tab bar reaches the one page the map lists, an unknown section falls
 * back to it, and the identifier is shown and NOT offered as an editable field
 * (other systems already hold it as an address).
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import WorkspaceSettings, { WORKSPACE_SECTION_SLUGS, resolveWorkspaceSection } from "./WorkspaceSettings";

vi.mock("@/lib/api", () => ({
  api: vi.fn(() => Promise.resolve(null)),
}));

// The data page reads the signed-in workspace from the auth context; the rest of the
// section does not, so the stub is only what those pages need to render.
vi.mock("@/lib/regional", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    useRegional: () => ({
      countryCode: "EG",
      setCountryCode: vi.fn(),
      country: {
        code: "EG",
        currency: "EGP",
        currencyName: "Egyptian Pound",
        currencyNameAr: "جنيه مصري",
        timezone: "Africa/Cairo",
        dateLocale: "ar-EG",
        name: "Egypt",
        nameAr: "مصر",
      },
      countries: {
        EG: {
          code: "EG",
          currency: "EGP",
          currencyName: "Egyptian Pound",
          currencyNameAr: "جنيه مصري",
          timezone: "Africa/Cairo",
          dateLocale: "ar-EG",
          name: "Egypt",
          nameAr: "مصر",
        },
      },
    }),
  };
});

vi.mock("@/lib/AuthContext", () => ({
  useAuth: () => ({
    user: {
      id: "u1",
      tenant_id: "t1",
      tenants: [{ id: "t1", name: "Cairo Shop", slug: "cairo-shop", role_code: "owner" }],
    },
    refreshUser: vi.fn(),
  }),
}));

const render = (path = "/settings/workspace") =>
  renderToStaticMarkup(
    <I18nProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/settings/workspace" element={<WorkspaceSettings />} />
          <Route path="/settings/workspace/:section" element={<WorkspaceSettings />} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>
  );

describe("WorkspaceSettings", () => {
  test("the one page of the map has a route", () => {
    expect(WORKSPACE_SECTION_SLUGS).toEqual(["data"]);
  });

  test("an unknown or missing section falls back to the data page", () => {
    expect(resolveWorkspaceSection(undefined).value).toBe("data");
    expect(resolveWorkspaceSection("nonsense").value).toBe("data");
    expect(resolveWorkspaceSection("overview").value).toBe("data");
    expect(resolveWorkspaceSection("data").value).toBe("data");
  });

  test("the tab bar reaches the one page, and no deleted page", () => {
    const html = render();
    // One tab per section, and no more: the loop is over the slugs so a section
    // added to the list without a tab (or a stray tab without a section) fails here.
    expect(html.match(/role="tab"/g)).toHaveLength(WORKSPACE_SECTION_SLUGS.length);
    expect(html).toContain("Workspace data");
    // The deleted pages must not be reachable from the tab bar. (The data
    // page itself still shows a "Shared defaults" card — the values the
    // workspace inherits — so the negative check is on the addresses, not
    // on the words.)
    for (const page of ["overview", "ownership", "switch", "defaults"]) {
      expect(html).not.toContain(`href="/settings/workspace/${page}"`);
    }
  });

  test("the data page keeps the identifier out of the editable fields", () => {
    const html = render("/settings/workspace/data");
    // the name is editable; the slug is displayed as text only
    expect(html).toContain('data-testid="workspace-name"');
    expect(html).not.toContain('data-testid="workspace-slug"');
  });
});
