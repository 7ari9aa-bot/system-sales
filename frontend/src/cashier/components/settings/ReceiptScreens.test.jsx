import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import definitions from "./receiptDefinitions.fixture.json";
import { Field } from "./ShopPolicySettings";
import { SHOP_PROFILE_KEYS } from "./ShopProfileForm";
import { policyDefinitions } from "@/cashier/api/shopPolicy";

// The definitions are the server's own reply for the business and print domains (taken from the
// settings registry), so these tests draw exactly what an owner would be offered.
const shown = (domain, keys) => policyDefinitions(definitions, { domain, keys });
const draw = (def, value) => renderToStaticMarkup(<Field def={def} value={value} text={value ?? ""} error={null} onChange={() => {}} />);

describe("the shop profile screen", () => {
  const defs = shown("business", SHOP_PROFILE_KEYS);
  it("offers every detail the receipt prints, in order, and nothing else", () => {
    expect(defs.map((d) => d.key)).toEqual(SHOP_PROFILE_KEYS);
    expect(defs).toHaveLength(10);
  });
  it("does not offer the industry choice", () => {
    expect(defs.map((d) => d.key)).not.toContain("business.vertical");
  });
  it("each detail is a text box that keeps what was typed", () => {
    for (const d of defs) {
      const html = draw(d, "007");
      expect(html).toContain('type="text"');
      expect(html).toContain('value="007"');
    }
  });
});
