import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import AssignmentMenu from "./AssignmentMenu";

const ME = "user-me";
const MONA = "user-mona";
const roster = [
  { id: ME, name: "حامد" },
  { id: MONA, name: "منى سامي" },
];
const html = (props = {}) =>
  renderToStaticMarkup(
    React.createElement(AssignmentMenu, {
      conversation: { id: "c1", assigneeUserId: null },
      assignees: roster,
      currentUserId: ME,
      lang: "ar",
      onAssign() {},
      ...props,
    }),
  );

describe("AssignmentMenu", () => {
  test("the button names the current assignee, or that nobody owns it", () => {
    expect(html()).toContain("غير مسندة");
    expect(html({ conversation: { id: "c1", assigneeUserId: ME } })).toContain("مسندة إليّ");
    expect(html({ conversation: { id: "c1", assigneeUserId: MONA } })).toContain("مسندة إلى منى سامي");
  });

  test("the open menu offers assign-to-me, each colleague, and unassign only when assigned", () => {
    const unassigned = html({ initialOpen: true });
    expect(unassigned).toContain('data-testid="assignment-menu"');
    expect(unassigned).toContain('data-testid="assign-to-me"');
    expect(unassigned).toContain("إسناد إليّ");
    expect(unassigned).toContain(`data-testid="assign-to-${MONA}"`);
    expect(unassigned).toContain("منى سامي");
    expect(unassigned).not.toContain('data-testid="assign-unassign"');

    const assigned = html({ initialOpen: true, conversation: { id: "c1", assigneeUserId: MONA } });
    expect(assigned).toContain('data-testid="assign-unassign"');
    expect(assigned).toContain("إلغاء الإسناد");
  });

  test("a roster that failed to load says so in فصحى, and assign-to-me survives it", () => {
    const out = html({ initialOpen: true, assignees: [], assigneesError: "تعذر تحميل أعضاء الفريق." });
    expect(out).toContain("تعذر تحميل أعضاء الفريق.");
    expect(out).toContain('data-testid="assign-to-me"');
  });

  test("while assigning, the button says so and the menu is disabled", () => {
    const out = html({ initialOpen: true, assigning: true });
    expect(out).toContain("جارٍ الإسناد…");
    expect(out).toMatch(/data-testid="assign-to-me"[^>]*disabled=""/);
  });
});
