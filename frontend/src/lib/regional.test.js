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
import { formatCount, formatCurrency, formatDate, formatPercent } from "./regional";

describe("formatCurrency separates code and amount with a plain space", () => {
  it("formats zero as EGP 0 with a regular space", () => {
    const out = formatCurrency(0);
    expect(out).toBe("\u2068EGP 0\u2069");
    expect(out).not.toContain("\u00A0");
  });

  it("formats a large amount as EGP 124,820 with a regular space", () => {
    const out = formatCurrency(124820);
    expect(out).toBe("\u2068EGP 124,820\u2069");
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
    expect(formatCurrency(0)).toBe("\u20660\u00A0\u2067ج.م\u2069\u2069");
    expect(formatCurrency(124820)).toBe("\u2066124,820\u00A0\u2067ج.م\u2069\u2069");
  });
  it("writes دولار, never US$, for the assistant spend in Arabic", () => {
    stubUiLang("ar");
    expect(formatCurrency(0, false, "USD")).toBe("\u20660.00\u00A0\u2067دولار\u2069\u2069");
  });
  it("keeps the code form in English", () => {
    stubUiLang("en");
    expect(formatCurrency(0)).toBe("\u2068EGP 0\u2069");
    expect(formatCurrency(0, false, "USD")).not.toContain("دولار");
  });
  it("stored English wins over index.html's hardcoded lang=ar before data-lang lands (live-review round 2)", () => {
    // First dashboard render: no data-lang yet, <html lang="ar"> from the
    // static shell, but the owner chose English — money must not read ج.م.
    globalThis.document = {
      documentElement: { getAttribute: () => null, lang: "ar" },
    };
    globalThis.localStorage = { getItem: (k) => (k === "salesos.lang" ? "en" : null) };
    try {
      expect(formatCurrency(0)).toBe("\u2068EGP 0\u2069");
      expect(formatCurrency(0, false, "USD")).not.toContain("دولار");
    } finally {
      delete globalThis.localStorage;
    }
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

// UX pass Part 2, finding 14 (uncovered surface): dashboard counts used
// `n.toLocaleString()` with no locale, so an Arabic browser rendered
// Arabic-Indic digits (٢٠٢٦) inside the LTR shell's plaintext runs, where
// they read reversed (٦٢٠٢); percents written as `${n}%` inside Arabic text
// read "%35". The rest of the app pins Latin digits (ar-EG-u-nu-latn,
// cashier fmtInt); counts/percents get the same shared treatment, with the
// percent token bidi-isolated like the pricing fix (signup round A).
describe("formatCount / formatPercent: Latin digits, isolated percent", () => {
  it("counts use Latin digits with grouping, whatever the browser locale", () => {
    expect(formatCount(2026)).toBe("2,026");
    expect(formatCount(0)).toBe("0");
    expect(formatCount(1500)).toBe("1,500");
  });

  it("a percent is one bidi-isolated LTR token, so Arabic text cannot flip it", () => {
    expect(formatPercent(35)).toBe("\u206635%\u2069");
    expect(formatPercent(24.5)).toBe("\u206624.5%\u2069");
  });
});
