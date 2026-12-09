/**
 * The shared formatters: currency spacing and the date language.
 *
 * The workspace-data page previewed the currency as "EGP124,820" — the code glued to
 * the number — and the date as "6 Dec 2026" inside an Arabic screen. Both come from
 * this one module, so both are pinned here.
 */
import { beforeEach, describe, expect, test } from "vitest";
import {
  formatCurrency,
  formatDate,
  setDateLocale,
  setRegionalConfig,
  spaceCurrencyCode,
} from "./regional";

beforeEach(() => {
  setRegionalConfig({ currency: "EGP", dateLocale: "en-GB" });
  setDateLocale("en-GB");
});

describe("formatCurrency", () => {
  test("a currency code gets exactly one plain space before the number", () => {
    const out = formatCurrency(124820);
    expect(out).toBe("\u2068EGP 124,820\u2069");
    expect(out).not.toContain(" ");
  });

  test("a fractional amount keeps its decimals after the spaced code", () => {
    expect(formatCurrency(450.5)).toBe("\u2068EGP 450.50\u2069");
  });

  test("spaceCurrencyCode leaves a symbol currency exactly as Intl renders it", () => {
    expect(spaceCurrencyCode("$124.00")).toBe("$124.00");
    expect(spaceCurrencyCode("£1,240.00")).toBe("£1,240.00");
  });

  test("spaceCurrencyCode fixes a glued code and a non-breaking space alike", () => {
    expect(spaceCurrencyCode("EGP124,820")).toBe("EGP 124,820");
    expect(spaceCurrencyCode("EGP 124,820")).toBe("EGP 124,820");
    expect(spaceCurrencyCode("124,820 EGP")).toBe("124,820 EGP");
  });
});

describe("formatDate", () => {
  // Local noon, so no timezone can push the day across midnight.
  const noon = new Date(2026, 11, 6, 12);

  test("an Arabic screen reads Arabic month names with Latin digits", () => {
    setDateLocale("ar-u-nu-latn");
    expect(formatDate(noon)).toBe("6 ديسمبر 2026");
  });

  test("an English screen keeps the English short date", () => {
    setDateLocale("en-GB");
    expect(formatDate(noon)).toBe("6 Dec 2026");
  });

  test("setRegionalConfig moves the date language too, not only the currency one", () => {
    setRegionalConfig({ dateLocale: "ar-u-nu-latn" });
    expect(formatDate(noon)).toBe("6 ديسمبر 2026");
  });
});
