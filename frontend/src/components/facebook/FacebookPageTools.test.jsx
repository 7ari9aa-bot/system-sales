import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

// Every list hangs forever, so the open panel is caught in its loading state.
vi.mock("@/lib/facebookApi", () => {
  const hang = () => new Promise(() => {});
  return {
    addAlbumPhoto: hang, createAlbum: hang, createLiveVideo: hang, endLiveVideo: hang,
    fetchAlbums: hang, fetchBlocked: hang, fetchCallToActions: hang,
    fetchEditablePageFields: hang, fetchLiveVideos: hang, fetchPageRoles: hang,
    fetchPageSettings: hang, fetchTaggedPosts: hang, fetchVisitorPosts: hang,
    setBlocked: hang, setCoverPhoto: hang, setProfilePicture: hang, updatePageFields: hang,
  };
});

import FacebookPageTools from "@/components/facebook/FacebookPageTools";

const html = (props = {}, lang = "en") => renderToStaticMarkup(
  <QueryClientProvider client={new QueryClient()}>
    <FacebookPageTools lang={lang} {...props} />
  </QueryClientProvider>,
);

describe("Page management, reshaped", () => {
  it("starts closed behind one labelled header with a subtitle, no raw form", () => {
    const out = html();
    expect(out).toContain('data-testid="fb-page-tools"');
    expect(out).toContain('aria-expanded="false"');
    expect(out).toContain("Page management");
    expect(out).not.toContain("<input");
    expect(out).not.toContain('role="tablist"');
  });
  it("opens into grouped tabs, not one stacked form", () => {
    const out = html({ defaultOpen: true });
    expect(out).toContain('role="tablist"');
    for (const label of ["Details", "Photos &amp; albums", "Live", "People &amp; access", "Posts on the Page"]) {
      expect(out).toContain(label);
    }
    expect(out).toContain('aria-selected="true"');
  });
  it("shows a breathing skeleton while the details load, and no save box yet", () => {
    const out = html({ defaultOpen: true });
    expect(out).toContain('data-testid="fb-tools-skeleton"');
    expect(out).toContain("motion-safe:animate-pulse");
    expect(out).not.toContain("Save details");
  });
  it("moves only for people who allow motion", () => {
    const out = html({ defaultOpen: true });
    expect(out).toContain("motion-safe:animate-in");
    expect(out).not.toMatch(/(?<!motion-safe:)animate-in/);
  });
  it("speaks Arabic and flips direction", () => {
    const out = html({ defaultOpen: true }, "ar");
    expect(out).toContain('dir="rtl"');
    expect(out).toContain("إدارة الصفحة");
    expect(out).toContain("بيانات الصفحة");
    expect(out).toContain("البث المباشر");
  });
});
