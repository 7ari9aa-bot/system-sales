// N9: the contact-sales titles ("اجعل الجلسة الأولى مفيدة." and
// "أخبرنا أين تتعطل الخطوة التالية.") rendered with disconnected,
// overlapping Arabic letters. Two causes live in this stylesheet:
//
// 1. The big headings never name the site's Arabic font — they inherit
//    it from :root, so any rule that sets a display font (Space Grotesk,
//    Latin-only) on a heading silently un-shapes the Arabic. The
//    contact-sales headings and the form-success title must name
//    'IBM Plex Sans Arabic' explicitly.
// 2. letter-spacing breaks Arabic joining. The file already has a
//    letter-spacing:0 reset for .app headings, but it ties with the
//    hero rules on specificity (0,1,1) and only wins by source order.
//    The Arabic-scoped reset below must OUTRANK the hero rules so the
//    fix cannot be undone by reordering the file.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("./index.css", import.meta.url), "utf8");

const ARABIC_STACK = "'IBM Plex Sans Arabic',Inter,system-ui,sans-serif";

function ruleBody(selector) {
  const start = css.indexOf(selector);
  if (start === -1) return null;
  const open = css.indexOf("{", start);
  const close = css.indexOf("}", open);
  return css.slice(open + 1, close);
}

describe("public headings use the Arabic font", () => {
  it("names the Arabic font on the detail-hero title", () => {
    const body = ruleBody(".hero h1,.detail-hero h1");
    expect(body).not.toBeNull();
    expect(body).toContain(`font-family:${ARABIC_STACK}`);
  });

  it("names the Arabic font on the contact-section title", () => {
    const body = ruleBody(".contact-grid h2");
    expect(body).not.toBeNull();
    expect(body).toContain(`font-family:${ARABIC_STACK}`);
  });

  it("names the Arabic font on the form-success title, not the Latin display font", () => {
    const body = ruleBody(".form-success h2");
    expect(body).not.toBeNull();
    expect(body).not.toContain("var(--display)");
    expect(body).toContain(ARABIC_STACK);
  });
});

describe("letter-spacing cannot break Arabic joining on headings", () => {
  it("has an Arabic-scoped reset that outranks the hero rules", () => {
    // .app[data-lang="ar"] :is(h1,h2,h3) is (0,2,1): one class on .app,
    // one attribute on [data-lang], one element from :is — strictly above
    // the hero rules' (0,1,1), so it wins regardless of source order.
    expect(css).toContain('.app[data-lang="ar"] :is(h1,h2,h3){letter-spacing:0}');
  });
});
