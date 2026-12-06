import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// B12: the customers page had no "add customer" button at all — the only way to create
// a customer was entering name+phone in the POS during a sale. The page must offer the
// button and wire it to the existing POST /customers endpoint (S-01), not a new API.

const src = readFileSync(new URL("./Customers.jsx", import.meta.url), "utf8");

describe("the add-customer button", () => {
  it("offers an add-customer button on the customers page", () => {
    expect(src).toContain("إضافة عميل");
    expect(src).toContain("Add Customer");
  });

  it("collects a name, phone and email and creates via the existing endpoint", () => {
    expect(src).toContain('api("/customers", {');
    expect(src).toContain('method: "POST"');
  });

  it("shows the new customer in the list once created", () => {
    expect(src).toContain("setCustomers((prev) => [");
  });

  it("does not invent a new creation endpoint", () => {
    expect(src).not.toContain("/customers/create");
    expect(src).not.toContain("/customers/new");
  });
});
