import { describe, expect, test } from "vitest";
import { contextMenuPosition } from "./contextMenuPosition";

const view = { viewportWidth: 1920, viewportHeight: 852 };

describe("contextMenuPosition", () => {
  test("opens at the cursor when there is room", () => {
    expect(contextMenuPosition({ x: 600, y: 300, width: 340, height: 220, ...view }))
      .toEqual({ left: 600, top: 300 });
  });
  test("flips back inside the right and bottom edges", () => {
    const p = contextMenuPosition({ x: 1900, y: 830, width: 340, height: 220, ...view });
    expect(p.left + 340).toBeLessThanOrEqual(1920 - 8);
    expect(p.top + 220).toBeLessThanOrEqual(852 - 8);
  });
  test("never goes above or left of the margin", () => {
    expect(contextMenuPosition({ x: 0, y: 0, width: 340, height: 220, ...view }))
      .toEqual({ left: 8, top: 8 });
  });
});
