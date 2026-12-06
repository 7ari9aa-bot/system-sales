// N10: native date/time inputs render in the DOCUMENT language, and the
// dashboard never synced <html lang> with the UI language (index.html
// hardcodes lang="ar", so an English UI still got Arabic date fields and
// a screen reader announced English content as Arabic). The provider
// effect is the single place that owns the document attributes, so the
// test pins its source: it must set lang next to data-lang and dir.
// (No DOM runner in this repo — vitest runs in node — so this is a
// static-source test, the same pattern as the fhrist page tests.)
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./index.jsx", import.meta.url), "utf8");

describe("I18nProvider syncs the document language with the UI language", () => {
  it("sets <html lang> from the active language", () => {
    expect(src).toContain('document.documentElement.setAttribute("lang", lang)');
  });

  it("sets it in the same effect that stores data-lang and dir", () => {
    const dataLang = src.indexOf('setAttribute("data-lang", lang)');
    const lang = src.indexOf('setAttribute("lang", lang)');
    const dir = src.indexOf('setAttribute("dir", "ltr")');
    expect(dataLang).toBeGreaterThan(-1);
    expect(lang).toBeGreaterThan(-1);
    expect(dir).toBeGreaterThan(-1);
    expect(lang).toBeGreaterThan(dataLang);
    expect(lang).toBeLessThan(dir);
  });
});
