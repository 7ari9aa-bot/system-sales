/**
 * Sweep-D (c), 2026-12-07: the workspace overview showed currency EGP and a
 * timezone, while the "shared defaults" tab showed them "not set".
 *
 * Both pages read the SAME object (GET /workspaces/current -> the tenant's
 * currency, timezone, country, dialect), so they must never disagree about
 * what it means: a NULL timezone is not a missing value, it is "no opinion,
 * use the deployment zone" (see Tenant.timezone), so both pages show the
 * platform default; and while the object is still loading, the value is
 * unknown ("…"), never "not set" — the loading paint used to read as a fact
 * about the workspace.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import WorkspaceOverviewSection from "./WorkspaceOverviewSection";
import WorkspaceDefaultsSection from "./WorkspaceDefaultsSection";

// The hook module keeps its real display helper; only the fetch is steered.
const mockState = vi.hoisted(() => ({ data: null, error: "", loading: true }));
vi.mock("./useWorkspace", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, default: () => ({ ...mockState, reload: vi.fn() }) };
});

const loaded = {
  id: "t1",
  name: "Cairo Shop",
  slug: "cairo-shop",
  role_code: "owner",
  lifecycle_state: "active",
  is_active: true,
  currency: "EGP",
  timezone: null,
  country_code: "EG",
  dialect: null,
  member_count: 1,
  created_at: "2026-12-06T00:00:00Z",
  owner_display_name: "Owner",
  members: [],
};

const renderSection = (section) =>
  renderToStaticMarkup(
    <I18nProvider>
      <MemoryRouter initialEntries={[`/settings/workspace/${section}`]}>
        <Routes>
          <Route path="/settings/workspace/:section" element={section === "overview" ? <WorkspaceOverviewSection /> : <WorkspaceDefaultsSection />} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>
  );

describe("workspace overview and shared defaults agree", () => {
  it("a NULL timezone reads as the platform default on both pages, not 'not set' on one of them", () => {
    mockState.data = loaded;
    mockState.loading = false;
    const overview = renderSection("overview");
    const defaults = renderSection("defaults");
    expect(overview).toContain("Platform default");
    // The dialect genuinely is unset (the owner never chose one), so the
    // page still says "Not set" there — the assertion is on the timezone
    // cell, not the whole page.
    expect(defaults).toMatch(/data-testid="workspace-default-timezone">Platform default</);
    expect(defaults).toMatch(/data-testid="workspace-default-currency">EGP</);
  });

  it("both pages show the currency the workspace actually trades in", () => {
    mockState.data = loaded;
    mockState.loading = false;
    expect(renderSection("overview")).toContain("EGP");
    expect(renderSection("defaults")).toContain("EGP");
  });

  it("while the workspace is still loading, neither page claims a value is 'not set'", () => {
    mockState.data = null;
    mockState.loading = true;
    expect(renderSection("defaults")).not.toContain("Not set");
    expect(renderSection("defaults")).toContain("…");
    expect(renderSection("overview")).not.toContain("Not set");
  });
});
