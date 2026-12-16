/** Merged plan page (P3): one page, two tabs, tab from the URL. */
import { describe, expect, test } from "vitest";
import { planTabFromSearch, PLAN_TABS } from "./PlanSettings";

describe("PlanSettings tabs", () => {
  test("defaults to my plan & invoices", () => {
    expect(planTabFromSearch(new URLSearchParams(""))).toBe("mine");
    expect(planTabFromSearch(new URLSearchParams("plan=pro&channel=facebook"))).toBe("mine");
  });
  test("?tab=compare opens the comparison (plan-lock links)", () => {
    expect(planTabFromSearch(new URLSearchParams("tab=compare&plan=pro"))).toBe("compare");
  });
  test("exactly two tabs", () => {
    expect(PLAN_TABS).toEqual(["mine", "compare"]);
  });
});
