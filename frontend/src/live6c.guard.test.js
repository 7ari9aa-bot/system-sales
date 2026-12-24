import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("live6-c sales/support", () => {
  it("no filler in sales log or invoice detail", () => {
    expect(read("./cashier/routes/_authed/sales.$invoiceId.jsx")).not.toContain("TableFillerRows");
    expect(read("./cashier/components/sales/SalesLogTable.jsx")).not.toContain("data-filler-row");
  });
  it("invoice number is a link and safi is spaced", () => {
    const s = read("./cashier/routes/_authed/sales.index.jsx");
    expect(s).toContain("to={`/cashier/sales/${inv.id}");
    expect(s).toContain('{"صافي "}');
  });
  it("support prefills signed-in identity, help opens form", () => {
    expect(read("./pages/fhrist/Support.jsx")).toContain("initialEmail={prefill.email}");
    expect(read("./components/fihrist/IntakeForm.jsx")).toContain("initialEmail");
    expect(read("./components/dashboard/Header.jsx")).toContain('to: "/support#contact"');
  });
});
