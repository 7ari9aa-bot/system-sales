import { describe, expect, it } from "vitest";
import { resolveBrandMarketingRoute } from "./brandMarketing/routes";

describe("brand marketing workspace routing", () => {
  it("chat is home, with optional thread id", () => {
    expect(resolveBrandMarketingRoute("/brand-marketing")).toMatchObject({ page: "chat", threadId: null });
    expect(resolveBrandMarketingRoute("/brand-marketing/chat")).toMatchObject({ page: "chat" });
    expect(resolveBrandMarketingRoute("/brand-marketing/chat/t-1")).toMatchObject({ page: "chat", threadId: "t-1" });
  });

  it("every surface is an independent page", () => {
    for (const page of ["review", "scheduling", "studio", "library", "brand",
      "insights", "accounts", "settings", "campaigns", "channels", "overview"]) {
      expect(resolveBrandMarketingRoute(`/brand-marketing/${page}`)).toEqual({ page });
    }
    expect(resolveBrandMarketingRoute("/brand-marketing/campaigns/c-1"))
      .toEqual({ page: "campaigns", campaignId: "c-1" });
  });

  it("legacy tab addresses redirect to their page", () => {
    expect(resolveBrandMarketingRoute("/brand-marketing/approval").redirect).toBe("/brand-marketing/review");
    expect(resolveBrandMarketingRoute("/brand-marketing/week").redirect).toBe("/brand-marketing/scheduling");
    expect(resolveBrandMarketingRoute("/brand-marketing/week-plan").redirect).toBe("/brand-marketing/scheduling");
    expect(resolveBrandMarketingRoute("/brand-marketing/brand-brain").redirect).toBe("/brand-marketing/brand");
    expect(resolveBrandMarketingRoute("/brand-marketing", "?tab=library").redirect).toBe("/brand-marketing/library");
    expect(resolveBrandMarketingRoute("/brand-marketing", "?tab=approval").redirect).toBe("/brand-marketing/review");
  });

  it("unknown segments are not-found, never a fallback tab", () => {
    expect(resolveBrandMarketingRoute("/brand-marketing/nope").page).toBe("not-found");
    expect(resolveBrandMarketingRoute("/brand-marketing/review/extra").page).toBe("not-found");
    expect(resolveBrandMarketingRoute("/brand-marketing/chat/a/b").page).toBe("not-found");
  });

  it("malformed % segment is not-found, not a crash", () => {
    expect(resolveBrandMarketingRoute("/brand-marketing/%").page).toBe("not-found");
    expect(resolveBrandMarketingRoute("/brand-marketing/chat/%zz").page).toBe("chat");
  });

  it("legacy redirect preserves the selected context", () => {
    const route = resolveBrandMarketingRoute(
      "/brand-marketing/approval",
      "?selected_kind=spec&selected_id=s1&selected_label=" + encodeURIComponent("منشور الشتا"),
    );
    expect(route.redirect).toContain("/brand-marketing/review?");
    expect(route.redirect).toContain("selected_kind=spec");
    expect(route.redirect).toContain("selected_id=s1");
    expect(route.context).toMatchObject({ kind: "spec", id: "s1" });
    const tab = resolveBrandMarketingRoute(
      "/brand-marketing",
      "?tab=approval&selected_kind=spec&selected_id=s2",
    );
    expect(tab.redirect).toContain("selected_id=s2");
  });

  it("selected-element deep link carries a human context, not an overlay", () => {
    const route = resolveBrandMarketingRoute(
      "/brand-marketing/chat",
      "?selected_kind=spec&selected_id=s1&selected_label=" + encodeURIComponent("منشور الشتا"),
    );
    expect(route.context).toEqual({ kind: "spec", id: "s1", label: "منشور الشتا" });
  });
});
