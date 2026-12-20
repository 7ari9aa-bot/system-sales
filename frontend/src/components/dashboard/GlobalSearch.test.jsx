import { describe, expect, it } from "vitest";
import { hrefForHit } from "./GlobalSearch";

// Review team 2: picking a search result landed on the unfiltered list
// (inventory/customers), losing the entity the owner just searched for.
describe("GlobalSearch result destinations", () => {
  it("opens the product itself", () => {
    expect(hrefForHit({ entity_type: "product", entity_id: "p-1" })).toBe("/cashier/products/p-1/edit");
  });
  it("opens the customer itself", () => {
    expect(hrefForHit({ entity_type: "customer", entity_id: "c-1" })).toBe("/customers?customer=c-1");
  });
  it("opens the order and the conversation themselves", () => {
    expect(hrefForHit({ entity_type: "order", entity_id: "o 1" })).toBe("/orders?order=o%201");
    expect(hrefForHit({ entity_type: "conversation", entity_id: "c1" })).toBe("/inbox?conversation=c1");
  });
  it("unknown types fall back to the dashboard, ids are encoded", () => {
    expect(hrefForHit({ entity_type: "mystery", entity_id: "o 1" })).toBe("/dashboard");
    expect(hrefForHit({ entity_type: "product", entity_id: "a/b" })).toBe("/cashier/products/a%2Fb/edit");
  });
});
