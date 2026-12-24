import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
const read=(p)=>readFileSync(new URL(p,import.meta.url),"utf8");
describe("live21-a dashboard truth",()=>{
 it("Arabic currency is one RTL isolate (Arabic scan reads 450 ج.م)",()=>{
   const regional=read("./lib/regional.jsx");
   expect(regional).toContain("\\u2067${amount}\\u00A0${label}\\u2069");
   expect(regional).not.toContain("\\u202D${label}");
   expect(regional).not.toContain("\\u2066${new Intl.NumberFormat");
   const cashier=read("./cashier/lib/format.js");
   expect(cashier).toContain("\\u202D${sign}\\u202C");
 });
 it("homepage cards never vanish into a false all-clear",()=>{
   const s=read("./apparel/dashboard/homepage/Homepage.jsx");
   expect(s).not.toContain("return null");
   expect(s).not.toContain("home.attention");
   expect(s).toContain("home.command.timeline.title");
 });
 it("header greeting reserved, notifications one counts snapshot",()=>{
   const h=read("./components/dashboard/Header.jsx");
   expect(h).toContain('data-testid="header-greeting"');
   expect(h).toContain("w-[220px]");
   expect(h).not.toContain("/notifications/unread-count");
   expect(h).toContain("setUnreadCount(Number(summaryResult.value?.unread)");
 });
});
