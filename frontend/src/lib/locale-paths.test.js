import { describe, expect, it } from "vitest";
import { localizeHtmlString, localizePath } from "./locale-paths";

describe("localizePath country guard (loading-review2)", () => {
  it("null country (root selector route) falls back to the default market", () => {
    expect(localizePath("/pricing", "ar", null)).toBe("/eg/ar/pricing");
    expect(localizePath("/", "ar", null)).toBe("/eg/ar");
    expect(localizePath("/pricing", "en", undefined)).toBe("/eg/en/pricing");
    expect(localizePath("/pricing", "ar", "xx")).toBe("/eg/ar/pricing");
  });

  it("real countries and non-marketing paths are untouched", () => {
    expect(localizePath("/pricing", "ar", "sa")).toBe("/sa/ar/pricing");
    expect(localizePath("/dashboard", "ar", null)).toBe("/dashboard");
    expect(localizePath("/eg/ar/pricing", "ar", null)).toBe("/eg/ar/pricing");
  });

  it("prerendered root HTML never carries /null/ links", () => {
    const html = localizeHtmlString('<a href="/product">x</a>', "ar", null);
    expect(html).toContain('href="/eg/ar/product"');
    expect(html).not.toContain("/null/");
  });
});
