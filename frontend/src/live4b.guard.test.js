import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL(p,import.meta.url),"utf8");
describe("live4-b shifts/sales truth",()=>{
 it("shift pieces come from report, sales labelled before returns, loading not zero",()=>{
  expect(read("./cashier/api/shiftAdapter.js")).toContain("report?.sales?.pieces ?? totals?.pieces ?? null");
  expect(read("./cashier/components/shifts/shiftColumns.jsx")).toContain("المبيعات قبل المرتجعات");
  expect(read("./cashier/routes/_authed/shifts.jsx")).toContain('statsUnknown ? "—"');
 });
});
