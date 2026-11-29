import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

/**
 * The switcher must scope the app to a BRANCH, never to the account.
 *
 * `/workspaces` lists businesses: each row's `id` is the account and `workspace_id` is the
 * branch inside it, which is what `X-Workspace-Id` takes. Storing the account id made every
 * following request answer 403 "workspace not available for this tenant" — and because
 * `rememberWorkspace` never overwrites a stored choice, the shop stayed dead until storage was
 * cleared. This test reads the component because the mistake is a single identifier.
 */
const SOURCE = fs.readFileSync(
  path.resolve(process.cwd(), "src/pages/settings/workspace/WorkspaceSwitchSection.jsx"),
  "utf8",
);

describe("workspace switcher scope", () => {
  it("stores the branch id from the row", () => {
    expect(SOURCE).toMatch(/setWorkspaceScope\(\{\s*workspaceId:\s*workspace\.workspace_id/);
  });

  it("never stores the account id as the scope", () => {
    expect(SOURCE).not.toMatch(/setWorkspaceScope\(\{\s*workspaceId:\s*workspace\.id\b/);
  });

  it("does not enter a business that has no branch the person belongs to", () => {
    expect(SOURCE).toMatch(/Boolean\(workspace\.workspace_id\)/);
  });

  it("marks the current row by branch when a scope is stored, by account otherwise", () => {
    expect(SOURCE).toMatch(/scopedWorkspaceId[\s\S]{0,120}workspace\.workspace_id === scopedWorkspaceId/);
  });
});
