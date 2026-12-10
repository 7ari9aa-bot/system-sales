import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL(p,import.meta.url),"utf8");
describe("live3-a dashboard+shifts",()=>{
 it("greeting not clipped, currency not orphaned",()=>{
  expect(read("./components/dashboard/Header.jsx")).toContain("whitespace-nowrap");
  expect(read("./components/dashboard/ui.jsx")).not.toContain("break-all");
 });
 it("chart loading is not false-empty and net total not duplicated",()=>{
  const s=read("./apparel/dashboard/components/ApparelSalesPerformance.jsx");
  expect(s).toContain("{chartPending ? (");
  expect(s).not.toContain('صافي المبيعات (30 يوم)');
 });
 it("shift pieces unknown is dash and Main till Arabic",()=>{
  expect(read("./cashier/components/shifts/ShiftDetailsDialog.jsx")).toContain('shift.pieces == null ? "—"');
  expect(read("./cashier/components/shifts/shiftColumns.jsx")).toContain("tillLabel({ name: r.registerName })");
 });
});
