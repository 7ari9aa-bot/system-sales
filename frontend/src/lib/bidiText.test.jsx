import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { BidiText } from "./bidiText";

describe("BidiText phone isolation", () => {
  it("wraps phone runs LTR inside Arabic copy", () => {
    const html = renderToStaticMarkup(<BidiText text="عميل جديد +20 110 836 6545 طلب" />);
    expect(html).toContain('<bdi dir="ltr"');
    expect(html).toContain("+20 110 836 6545");
  });
  it("leaves plain copy untouched", () => {
    expect(renderToStaticMarkup(<BidiText text="طلب جديد" />)).toBe("طلب جديد");
  });
});
