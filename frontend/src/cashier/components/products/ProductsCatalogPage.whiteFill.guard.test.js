import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Model-page rule (HAMED 2026-12-24): products is white, fills the
// screen, no grey/beige canvas, and the hero image is shrunk and
// integrated light — not removed and not a dark wash behind text.
const page = readFileSync(new URL("./ProductsCatalogPage.jsx", import.meta.url), "utf8");

describe("products page white fill-screen model", () => {
  it("is white and bounded to the viewport so only the catalog scrolls", () => {
    expect(page).toContain("bg-white");
    expect(page).toContain('height: "calc(100dvh - var(--products-shell-offset))"');
    expect(page).toContain("scrollbar-thin grid min-h-0 flex-1 auto-rows-[minmax(min-content,1fr)]");
    expect(page).toContain("grid-cols-[repeat(auto-fit,minmax(min(240px,100%),1fr))]");
    // Few products: the photo area grows to fill, no content-start void
    // under the cards and no stretched empty card body.
    expect(page).not.toContain("content-start");
    expect(page).toContain("min-h-[132px] w-full flex-1 overflow-hidden");
    expect(page).toContain("overflow-y-auto");
    expect(page).not.toContain("bg-muted text-foreground");
  });

  it("keeps the hero image shrunk and integrated, without the dark PageHero", () => {
    expect(page).toContain("src={HERO_IMAGE}");
    // Alt text is translated (catalog.heroAlt); the hero shrinks at lg so
    // the header fits 1366 and reaches the model 112x72 at xl.
    expect(page).toContain('t("catalog.heroAlt"');
    expect(page).toContain("xl:h-[72px] xl:w-[112px]");
    expect(page).not.toContain("PageHero");
    expect(page).not.toContain("rgba(51,50,46");
  });

  it("carries no beige/warm surface literals", () => {
    for (const beige of [
      "#f2efe9", "#e2dcd3", "#f8f6f3", "#f4f1ec", "#f2eee9",
      "#eee9e2", "#fbfaf8", "#8a8277", "#a9a29a", "#A94C08", "#fff1e6",
    ]) {
      expect(page.toLowerCase()).not.toContain(beige.toLowerCase());
    }
    // Neutral roles are re-pointed locally so the warm cashier tokens
    // cannot tint this page; primary is teal per DESIGN.md.
    expect(page).toContain("[--muted:210_14%_96%]");
    expect(page).toContain("[--primary:174_62%_26%]");
  });
});
