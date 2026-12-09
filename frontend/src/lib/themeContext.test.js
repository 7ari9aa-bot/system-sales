import { describe, expect, it } from "vitest";
import { normalizeTheme, resolveTheme } from "./themeContext.jsx";

describe("theme normalization", () => {
  it("accepts only system/light/dark", () => {
    expect(normalizeTheme("dark")).toBe("dark");
    expect(normalizeTheme("junk")).toBe("system");
    expect(normalizeTheme(null)).toBe("system");
  });
  it("resolves explicit themes without matchMedia", () => {
    expect(resolveTheme("dark")).toBe("dark");
    expect(resolveTheme("light")).toBe("light");
  });
});
