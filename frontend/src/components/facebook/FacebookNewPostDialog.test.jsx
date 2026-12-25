import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import FacebookNewPostDialog from "@/components/facebook/FacebookNewPostDialog";

const html = (lang = "en") => renderToStaticMarkup(<FacebookNewPostDialog lang={lang} onPublish={() => {}} onClose={() => {}} />);

describe("the Create post box", () => {
  it("is a labelled dialog that cannot post an empty post", () => {
    const out = html();
    expect(out).toContain('role="dialog"');
    expect(out).toContain('aria-label="Create post"');
    expect([...out.matchAll(/<button\b[^>]*type="submit"[^>]*>/g)][0][0]).toContain("disabled");
  });
  it("lets several pictures be picked at once, for an album", () => {
    const input = html().match(/<input\b[^>]*data-testid="fb-picture-input"[^>]*>/)[0];
    expect(input).toContain("multiple");
    expect(input).toContain("image/jpeg");
  });
  it("shows no album until a picture is chosen", () => {
    expect(html()).not.toContain('data-testid="fb-album"');
  });
  it("is the same box in Arabic", () => {
    expect(html("ar")).toContain('aria-label="إنشاء منشور"');
  });
});

describe("the Create post box, as Facebook draws it", () => {
  it("is 500px wide with the Page's identity and audience on top", () => {
    const out = renderToStaticMarkup(<FacebookNewPostDialog lang="en" pageName="Fihrist" onPublish={() => {}} onClose={() => {}} />);
    expect(out).toContain("max-w-[500px]");
    expect(out).toContain("Fihrist");
    expect(out).toContain("Public");
  });
  it("keeps Publish grey while disabled — no blue showing through", () => {
    const submit = (html().match(/<button[^>]*type="submit"[^>]*>/) || [""])[0];
    expect(submit).toContain("disabled");
    expect(submit).toContain("disabled:bg-[var(--ms-divider)]");
    expect(submit).not.toContain("background");
  });
  it("offers backdating and audience targeting beside schedule", () => {
    const out = html();
    expect(out).toContain('data-testid="fb-backdated-toggle"');
    expect(out).toContain('data-testid="fb-audience-toggle"');
    expect(html("ar")).toContain("تاريخ سابق");
    expect(html("ar")).toContain("الجمهور");
  });
  it("builds Meta's targeting only from what was set", async () => {
    const { buildTargeting } = await import("@/components/facebook/FacebookNewPostDialog");
    expect(buildTargeting({})).toBeNull();
    expect(buildTargeting({ ageMin: "18", ageMax: "35", gender: "women", countries: "eg, sa" }))
      .toEqual({ age_min: 18, age_max: 35, genders: [2], geo_locations: { countries: ["EG", "SA"] } });
    expect(buildTargeting({ gender: "men" })).toEqual({ genders: [1] });
  });
  it("refuses a backdated post in the future, or with a schedule, in both languages", async () => {
    const { facebookComposerExtraProblem } = await import("@/components/facebook/FacebookNewPostDialog");
    const now = Date.parse("2026-12-25T12:00:00Z");
    expect(facebookComposerExtraProblem({ backdatedAt: "2026-12-24T12:00" }, "en", now)).toBe("");
    expect(facebookComposerExtraProblem({ backdatedAt: "2026-12-26T12:00" }, "en", now)).toContain("past");
    expect(facebookComposerExtraProblem({ backdatedAt: "2026-12-24T12:00", scheduleAt: "2026-12-26T12:00" }, "ar", now)).toContain("ليس الاثنين");
    expect(facebookComposerExtraProblem({ ageMin: "40", ageMax: "20" }, "en", now)).toContain("youngest");
    expect(facebookComposerExtraProblem({ countries: "Egypt" }, "en", now)).toContain("two letters");
  });
});
