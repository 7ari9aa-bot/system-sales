import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import FbReactionSummary from "@/components/facebook/FbReactionSummary";

const html = (props) => renderToStaticMarkup(<FbReactionSummary lang="en" total={12} {...props} />);

describe("a post's reactions summary", () => {
  it("shows nothing when there are no reactions", () => {
    expect(html({ total: 0 })).toBe("");
  });
  it("shows a Like badge and the total before any breakdown is known", () => {
    const out = html({});
    expect(out).toContain('data-kind="LIKE"');
    expect(out).toContain(">12<");
  });
  it("is a button that can be focused, so the breakdown is not hover-only", () => {
    const out = html({});
    expect(out).toMatch(/<button\b[^>]*type="button"/);
    expect(out).toContain("aria-haspopup");
  });
  it("shows the most used kinds as badges once the breakdown is loaded", () => {
    const out = html({ kinds: { LIKE: 7, LOVE: 4, HAHA: 1 } });
    expect(out.indexOf('data-kind="LIKE"')).toBeLessThan(out.indexOf('data-kind="LOVE"'));
    expect(out).toContain('data-kind="HAHA"');
  });
  it("lists every kind with its count in the open panel, named in the page language", () => {
    const out = html({ open: true, kinds: { LIKE: 7, LOVE: 4 } });
    expect(out).toContain('role="tooltip"');
    expect(out).toContain("Love");
    expect(out).toContain(">4<");
  });
  it("names the kinds in Arabic", () => {
    expect(html({ lang: "ar", open: true, kinds: { LOVE: 4 } })).toContain("أحببته");
  });
});

describe("the reactions hover strip", () => {
  it("draws all seven faces in Facebook's order, Care included", async () => {
    const { FbReactionStrip, REACTION_STRIP_KINDS } = await import("@/components/facebook/FbReactionSummary");
    expect(REACTION_STRIP_KINDS).toEqual(["LIKE", "LOVE", "CARE", "HAHA", "WOW", "SAD", "ANGRY"]);
    const out = renderToStaticMarkup(<FbReactionStrip lang="en" kinds={{ LIKE: 7, LOVE: 4, HAHA: 1, WOW: 0, SAD: 2, ANGRY: 0 }} onLike={() => {}} />);
    for (const kind of REACTION_STRIP_KINDS) expect(out).toContain(`data-kind="${kind}"`);
    expect(out.indexOf('data-kind="LOVE"')).toBeLessThan(out.indexOf('data-kind="CARE"'));
    expect(out).toContain('aria-label="Love: 4"');
  });
  it("only Like is a button; the rest are count displays, not buttons", async () => {
    const { FbReactionStrip } = await import("@/components/facebook/FbReactionSummary");
    const out = renderToStaticMarkup(<FbReactionStrip lang="en" kinds={{ LIKE: 1 }} onLike={() => {}} />);
    const btn = (id) => (out.match(new RegExp(`<button[^>]*data-testid="fb-reaction-${id}"[^>]*>`)) || [""])[0];
    expect(btn("like")).not.toContain("disabled");
    for (const id of ["love", "care", "haha", "wow", "sad", "angry"]) {
      expect(btn(id)).toBe("");
      expect(out).toContain(`data-testid="fb-reaction-${id}"`);
    }
    expect(out).toContain("count only; Facebook lets a Page send only a Like");
    const ar = renderToStaticMarkup(<FbReactionStrip lang="ar" kinds={{}} onLike={() => {}} />);
    expect(ar).toContain("فيسبوك يسمح للصفحة بإرسال «أعجبني» فقط");
    expect(ar).toContain('aria-label="أدعمه"');
  });
  it("shows no made-up Care count: Meta gives a Page none", async () => {
    const { FbReactionStrip } = await import("@/components/facebook/FbReactionSummary");
    const out = renderToStaticMarkup(<FbReactionStrip lang="en" kinds={{ LIKE: 3, LOVE: 1 }} onLike={() => {}} />);
    expect(out).toContain('aria-label="Care"');
    expect(out).not.toContain("Care:");
  });
});
