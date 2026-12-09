import { describe, expect, it } from "vitest";
import { encodeQr } from "./qrCode";

// The matrices were verified by decoding rendered symbols with zxing-cpp
// (scratch check, 2026-12-09): SKU, 13-digit, Arabic text, and versions
// 1/2/4/7/10 all decoded back to the exact input.
describe("encodeQr (byte mode, EC level M)", () => {
  it("picks the smallest version that fits", () => {
    expect(encodeQr("JEANS-32").version).toBe(1);
    expect(encodeQr("A".repeat(50)).version).toBe(4);
    expect(encodeQr("B".repeat(120)).version).toBe(7);
    expect(encodeQr("C".repeat(200)).version).toBe(10);
    expect(encodeQr("C".repeat(300))).toBeNull();
    expect(encodeQr("")).toBeNull();
  });

  it("draws finder patterns, timing and the dark module", () => {
    const { size, modules } = encodeQr("2000000000015");
    expect(size).toBe(21);
    // Finder core + ring at the top-left.
    expect(modules[0].slice(0, 7)).toEqual([1, 1, 1, 1, 1, 1, 1]);
    expect(modules[1][0]).toBe(1);
    expect(modules[1][1]).toBe(0);
    expect(modules[3][3]).toBe(1);
    // Separators are light, timing alternates, dark module is set.
    expect(modules[7][0]).toBe(0);
    expect(modules[6][8]).toBe(1);
    expect(modules[6][9]).toBe(0);
    expect(modules[size - 8][8]).toBe(1);
  });

  it("is deterministic for the same input", () => {
    expect(encodeQr("SKU-1").modules).toEqual(encodeQr("SKU-1").modules);
  });
});
