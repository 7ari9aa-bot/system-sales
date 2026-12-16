// @vitest-environment jsdom
/**
 * The locations page, consolidated (2026-12-07): ONE organized page.
 *
 * All branches, branch data, branch hours and branch staff are sections of the one
 * /settings/locations/all-branches page — the separate branch-data, branch-hours and
 * branch-staff pages are gone, and operating-scopes and branch-settings with them.
 * Each section reads the same hierarchy the rest of the system already uses; none of
 * them invents a parallel "branch" object in settings.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import BranchesPanel from "./BranchesPanel";

vi.mock("@/lib/api", () => ({ getWorkspaceScope: () => ({}),
  api: vi.fn(async (path) => {
    if (path === "/hierarchy/workspaces") return { items: [] };
    if (path === "/users") return [];
    return null;
  }),
}));

afterEach(() => cleanup());

describe("BranchesPanel (the one locations page)", () => {
  it("renders all four branch functions on the one page", async () => {
    render(
      <I18nProvider>
        <BranchesPanel />
      </I18nProvider>,
    );
    for (const title of ["Current branches", "Branch data", "Branch hours", "Branch staff"]) {
      await waitFor(() => expect(screen.getByText(title)).toBeTruthy());
    }
  });

  it("has no separate operating-scopes or branch-settings section", async () => {
    render(
      <I18nProvider>
        <BranchesPanel />
      </I18nProvider>,
    );
    await waitFor(() => expect(screen.getByText("Current branches")).toBeTruthy());
    expect(screen.queryByText("Operating scopes")).toBeNull();
    expect(screen.queryByText("Branch settings")).toBeNull();
  });
});
