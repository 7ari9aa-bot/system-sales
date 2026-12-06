// N9: the contact-sales hero button promised "عرض خيارات التواصل"
// (view contact options) but only scrolled to the form (#form) — the
// page offers no other contact options. The label must say what the
// button does: it opens the form.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("./ContactSales.jsx", import.meta.url), "utf8");

describe("contact-sales hero button says what it does", () => {
  it("does not promise contact options it cannot show", () => {
    expect(src).not.toContain("عرض خيارات التواصل");
    expect(src).not.toContain("View contact options");
  });

  it("labels the scroll-to-form button as the form", () => {
    expect(src).toContain("املأ النموذج");
    expect(src).toContain('ctaHref="#form"');
  });
});
