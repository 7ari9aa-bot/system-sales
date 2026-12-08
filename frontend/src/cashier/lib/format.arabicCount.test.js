// UX pass part 2, finding 15: «0موردًا» / «0من10صور» — Arabic count phrases
// need real number agreement (0/1/2/3-10/11+) and a space that cannot
// collapse in RTL flow. arabicCount is the one helper screens use.
import { describe, expect, it } from "vitest";
import { arabicCount } from "./format";

const supplier = { zero: "لا موردين", one: "مورد واحد", two: "موردان", few: "موردين", many: "موردًا" };

describe("arabicCount", () => {
  it("agrees with the number", () => {
    expect(arabicCount(0, supplier)).toBe("لا موردين");
    expect(arabicCount(1, supplier)).toBe("مورد واحد");
    expect(arabicCount(2, supplier)).toBe("موردان");
    expect(arabicCount(5, supplier)).toBe("5 موردين");
    expect(arabicCount(11, supplier)).toBe("11 موردًا");
    expect(arabicCount(100, supplier)).toBe("100 موردًا");
  });
});
