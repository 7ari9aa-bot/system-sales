import { describe, expect, it } from "vitest";
import {
  MAX_COLORS_PER_PRODUCT,
  MAX_SIZES_PER_PRODUCT,
  MAX_VARIANTS_PER_PRODUCT,
  variantCount,
  variantLimitProblem,
} from "./productLimits";

describe("variant limits", () => {
  it("uses the same ceiling the backend enforces", () => {
    expect(MAX_VARIANTS_PER_PRODUCT).toBe(500);
  });

  it("counts colour × size before anything is generated", () => {
    expect(variantCount(["أسود", "أبيض"], ["S", "M", "L"])).toBe(6);
  });

  it("refuses the 200 × 60 matrix the shop settings allow", () => {
    const colors = Array.from({ length: MAX_COLORS_PER_PRODUCT }, (_, i) => `لون${i}`);
    const sizes = Array.from({ length: MAX_SIZES_PER_PRODUCT }, (_, i) => `مقاس${i}`);
    const problem = variantLimitProblem(colors, sizes);
    expect(problem).toContain("12000");
    expect(problem).toContain("500");
  });

  it("lets a normal clothing matrix through", () => {
    expect(variantLimitProblem(["أسود", "كحلي"], ["S", "M", "L", "XL"])).toBe(null);
  });

  it("asks for at least one colour and one size", () => {
    expect(variantLimitProblem([], ["M"])).toBeTruthy();
  });
});

describe("variant limits with a third axis (G12)", () => {
  it("counts colour × size × third", () => {
    expect(variantCount(["أسود"], ["S", "M"], ["30", "32"])).toBe(4);
    expect(variantCount(["أسود"], ["S", "M"])).toBe(2);
  });

  it("refuses a cube over the ceiling and names the third axis", () => {
    const colors = Array.from({ length: 20 }, (_, i) => `لون${i}`);
    const sizes = Array.from({ length: 10 }, (_, i) => `مقاس${i}`);
    const thirds = Array.from({ length: 3 }, (_, i) => `طول${i}`);
    const problem = variantLimitProblem(colors, sizes, thirds);
    expect(problem).toContain("600");
    expect(problem).toContain("المحور الثالث");
  });
});
