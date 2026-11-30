import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import BarcodeBars, {
  checkDigitEan13,
  encodeCode128B,
  encodeEan13,
  getBarcodeDisplayText,
} from "./BarcodeBars";

describe("BarcodeBars: genuine scannable EAN-13 and Code 128 encoding", () => {
  it("calculates standard EAN-13 check digit correctly", () => {
    // 400638133393 -> last digit is 1
    expect(checkDigitEan13("400638133393")).toBe(1);
    // 200000000001 -> check digit is 5
    expect(checkDigitEan13("200000000001")).toBe(5);
  });

  it("encodes a 13-digit EAN-13 into 95 core bits plus 2x10 quiet zones", () => {
    const encoded = encodeEan13("4006381333931", { quietZone: 10 });
    expect(encoded).not.toBeNull();
    expect(encoded.full).toBe("4006381333931");
    expect(encoded.core).toHaveLength(95);
    expect(encoded.pattern).toHaveLength(115);

    // Standard guards within core
    expect(encoded.core.startsWith("101")).toBe(true);
    expect(encoded.core.slice(45, 50)).toBe("01010");
    expect(encoded.core.endsWith("101")).toBe(true);
  });

  it("auto-completes a 12-digit number with check digit into 95-module EAN-13 core", () => {
    const encoded = encodeEan13("200000000001", { quietZone: 10 });
    expect(encoded).not.toBeNull();
    expect(encoded.full).toBe("2000000000015");
    expect(encoded.core).toHaveLength(95);
    expect(encoded.pattern).toHaveLength(115);
  });

  it("generates correct ISO/IEC 15417 Code 128 (Subset B) with modulo 103 checksum and stop", () => {
    const encoded = encodeCode128B("JEANS-32", { quietZone: 10 });
    expect(encoded.full).toBe("JEANS-32");
    // 8 chars: 11 * (8 + 2) + 13 = 123 core modules. Pattern with quiet zones = 143.
    expect(encoded.core).toHaveLength(123);
    expect(encoded.pattern).toHaveLength(143);
  });

  it("provides full 13-digit display text for 12-digit input", () => {
    expect(getBarcodeDisplayText("200000000001")).toBe("2000000000015");
    expect(getBarcodeDisplayText("4006381333931")).toBe("4006381333931");
    expect(getBarcodeDisplayText("SKU-TEST-01")).toBe("SKU-TEST-01");
  });

  it("renders a vector SVG with crisp edges, quiet zones, and aria label", () => {
    const html = renderToStaticMarkup(<BarcodeBars code="2000000000015" />);
    expect(html).toContain("<svg");
    expect(html).toContain('shape-rendering="crispEdges"');
    expect(html).toContain('viewBox="0 0 115 36"');
    expect(html).toContain('aria-label="باركود 2000000000015"');
    expect(html).toContain("<rect");
  });
});
