/**
 * The team section, merged (2026-12-07): ONE page — members + invitations together.
 *
 * The roster and the invite flow are one screen: who is in the workspace, who is invited,
 * and the form that invites the next person. Roles, the permission matrix, teams/departments
 * and access scope have no page anymore — the roles are data the platform decides, not
 * something this screen edits — so an old address for any of them lands on the one page
 * instead of a dead tab.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, test, vi } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import TeamSettings, { TEAM_SECTION_SLUGS, resolveTeamSection } from "./TeamSettings";

vi.mock("@/lib/api", () => ({
  api: vi.fn(() => Promise.resolve(null)),
}));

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

const render = (path = "/settings/team") =>
  renderToStaticMarkup(
    <I18nProvider>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/settings/team" element={<TeamSettings />} />
          <Route path="/settings/team/:section" element={<TeamSettings />} />
        </Routes>
      </MemoryRouter>
    </I18nProvider>
  );

describe("TeamSettings (merged)", () => {
  test("the team section is one page: members", () => {
    expect(TEAM_SECTION_SLUGS).toEqual(["members"]);
  });

  test("every deleted section falls back to the one page", () => {
    expect(resolveTeamSection(undefined).value).toBe("members");
    expect(resolveTeamSection("nope").value).toBe("members");
    expect(resolveTeamSection("invitations").value).toBe("members");
    expect(resolveTeamSection("roles").value).toBe("members");
    expect(resolveTeamSection("matrix").value).toBe("members");
    expect(resolveTeamSection("groups").value).toBe("members");
    expect(resolveTeamSection("access").value).toBe("members");
  });

  test("the tab bar has exactly one tab", () => {
    const html = render();
    expect(html).toContain("Members");
    expect((html.match(/role="tab"/g) || []).length).toBe(1);
    for (const gone of ["Roles", "Permission matrix", "Teams and departments", "Access scope"]) {
      expect(html).not.toContain(gone);
    }
  });

  test("the one page shows the roster AND the invitations together", () => {
    const html = render("/settings/team/members");
    // the roster table comes from MembersSettings, not a second copy
    expect(html).toContain('data-testid="members-table"');
    // the invite form and the pending list live on the same page
    expect(html).toContain('data-testid="members-invite"');
    expect(html).toContain('data-testid="invitations-table"');
  });

  test("the old invitations address lands on the one page", () => {
    const html = render("/settings/team/invitations");
    expect(html).toContain('data-testid="members-table"');
    expect(html).toContain('data-testid="invitations-table"');
  });
});
