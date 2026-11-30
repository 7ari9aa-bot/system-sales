import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import BarcodeBars, { checkDigitEan13, encodeEan13 } from "./BarcodeBars";

describe("BarcodeBars: genuine scannable EAN-13 encoding", () => {
  it("calculates standard EAN-13 check digit correctly", () => {
    // 400638133393 -> last digit is 1
    expect(checkDigitEan13("400638133393")).toBe(1);
    // 200000000001 -> check digit is 5
    expect(checkDigitEan13("200000000001")).toBe(5);
  });

  it("encodes a 13-digit EAN-13 into exactly 95 bits with ISO guards", () => {
    const encoded = encodeEan13("4006381333931");
    expect(encoded).not.toBeNull();
    expect(encoded.full).toBe("4006381333931");
    expect(encoded.pattern).toHaveLength(95);

    // Standard guards
    expect(encoded.pattern.startsWith("101")).toBe(true);
    expect(encoded.pattern.slice(45, 50)).toBe("01010");
    expect(encoded.pattern.endsWith("101")).toBe(true);
  });

  it("auto-completes a 12-digit number with check digit into 95-module EAN-13", () => {
    const encoded = encodeEan13("200000000001");
    expect(encoded).not.toBeNull();
    expect(encoded.full).toBe("2000000000015");
    expect(encoded.pattern).toHaveLength(95);
  });

  it("renders a vector SVG with crisp edges and aria label", () => {
    const html = renderToStaticMarkup(<BarcodeBars code="2000000000015" />);
    expect(html).toContain("<svg");
    expect(html).toContain('shape-rendering="crispEdges"');
    expect(html).toContain('viewBox="0 0 95 36"');
    expect(html).toContain('aria-label="باركود 2000000000015"');
    expect(html).toContain("<rect");
  });

  it("gracefully encodes non-EAN alphanumeric codes (e.g. SKUs)", () => {
    const html = renderToStaticMarkup(<BarcodeBars code="JEANS-32-BLK" />);
    expect(html).toContain("<svg");
    expect(html).toContain("<rect");
  });
});
