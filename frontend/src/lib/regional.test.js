// N10: the shared regional formatters are the single point where every
// "EGP0" / "6 Dec 2026" reading comes from, so the spacing and the
// language of their output are pinned here, not per screen.
//
// - formatCurrency: Intl "en-GB" currency puts a non-breaking space
//   (U+00A0) between the code and the amount ("EGP\u00A00"), which reads
//   as "EGP0" wherever the text is copied or flattened. The formatter
//   must emit a plain space.
// - formatDate: the country profile's dateLocale is en-GB for every
//   country, so an Arabic UI got "6 Dec 2026". Dates must follow the
//   UI language (Arabic month names under an Arabic UI, English under
//   an English one).
import { describe, expect, it, afterEach } from "vitest";
import { formatCurrency, formatDate } from "./regional";

describe("formatCurrency separates code and amount with a plain space", () => {
  it("formats zero as EGP 0 with a regular space", () => {
    const out = formatCurrency(0);
    expect(out).toBe("EGP 0");
    expect(out).not.toContain("\u00A0");
  });

  it("formats a large amount as EGP 124,820 with a regular space", () => {
    const out = formatCurrency(124820);
    expect(out).toBe("EGP 124,820");
    expect(out).not.toContain("\u00A0");
  });
});

describe("formatCurrency speaks Arabic under an Arabic UI (finding 13)", () => {
  const realDocument = globalThis.document;
  afterEach(() => {
    if (realDocument === undefined) delete globalThis.document;
    else globalThis.document = realDocument;
  });
  function stubUiLang(lang) {
    globalThis.document = {
      documentElement: {
        getAttribute: (name) => (name === "data-lang" ? lang : null),
        lang,
      },
    };
  }
  it("writes ج.م, never the EGP code, in Arabic", () => {
    stubUiLang("ar");
    expect(formatCurrency(0)).toBe("0 ج.م");
    expect(formatCurrency(124820)).toBe("124,820 ج.م");
  });
  it("writes دولار, never US$, for the assistant spend in Arabic", () => {
    stubUiLang("ar");
    expect(formatCurrency(0, false, "USD")).toBe("0.00 دولار");
  });
  it("keeps the code form in English", () => {
    stubUiLang("en");
    expect(formatCurrency(0)).toBe("EGP 0");
  });
});

describe("formatDate follows the UI language", () => {
  const realDocument = globalThis.document;

  afterEach(() => {
    if (realDocument === undefined) delete globalThis.document;
    else globalThis.document = realDocument;
  });

  function stubUiLang(lang) {
    globalThis.document = {
      documentElement: {
        getAttribute: (name) => (name === "data-lang" ? lang : null),
        lang,
      },
    };
  }

  it("renders the month in Arabic under an Arabic UI", () => {
    stubUiLang("ar");
    const out = formatDate(new Date(2026, 11, 6));
    expect(out).toContain("ديسمبر");
    expect(out).not.toContain("Dec");
  });

  it("renders the month in English under an English UI", () => {
    stubUiLang("en");
    const out = formatDate(new Date(2026, 11, 6));
    expect(out).toContain("Dec");
    expect(out).not.toContain("ديسمبر");
  });
});
