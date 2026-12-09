import { describe, expect, it } from "vitest";
import { customerInitials, isTopCustomer } from "./customerIdentity";

describe("customerIdentity (B-28/B-45)", () => {
  it("one VIP threshold", () => {
    expect(isTopCustomer(1000)).toBe(true);
    expect(isTopCustomer(999.99)).toBe(false);
    expect(isTopCustomer(null)).toBe(false);
  });
  it("initials from first two words, surrogate-safe", () => {
    expect(customerInitials("أحمد الشريف")).toBe("أا");
    expect(customerInitials("Mona")).toBe("M");
    expect(customerInitials("")).toBe("—");
    expect(customerInitials("😀 Store")).toBe("😀S");
  });
});
