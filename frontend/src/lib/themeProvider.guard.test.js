import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Production crash 2026-12-09: marketing routes rendered without
// AppProviders (lazy dashboard chunk) while Fihrist.jsx calls useTheme,
// so /eg/ar, /eg/ar/apps, /sa/ar, /eg/ar/pricing all threw
// "useTheme must be used within ThemeProvider".
describe("marketing routes have a ThemeProvider", () => {
  it("AppShell wraps the no-chrome (marketing) tree in ThemeProvider", () => {
    const app = readFileSync(new URL("../App.jsx", import.meta.url), "utf8");
    expect(app).toContain("import { ThemeProvider } from '@/lib/themeContext';");
    expect(app).toContain("if (!appChrome) return <ThemeProvider>{chrome}</ThemeProvider>;");
  });
});
