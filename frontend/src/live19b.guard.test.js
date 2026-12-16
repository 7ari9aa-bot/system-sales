import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { chartTickInterval } from "./components/dashboard/sections/SalesAreaChart";
import { groupNotifications } from "./lib/notificationGrouping";
const read=(p)=>readFileSync(new URL(p,import.meta.url),"utf8");
describe("live19b dashboard",()=>{
 it("voice circle edge inset + visualViewport",()=>{const s=read("./voice/FloatingVoiceCall.jsx");expect(s).toContain("const MARGIN = 24");expect(s).toContain("visualViewport");});
 it("currency label bidi-pinned (live21a proof supersedes nested isolate)",()=>{const s=read("./lib/regional.jsx");expect(s).toContain("\\u2066${amount}\\u00A0\\u202D${label}\\u202C\\u2069");expect(s).toContain("\\u2067${amount}\\u00A0${label}\\u2069");});
 it("31-day axis ~7 ticks",()=>{expect(chartTickInterval(31)).toBe(4);expect(chartTickInterval(7)).toBe(0);});
 it("KPI equal height + sidebar min-h-0",()=>{expect(read("./components/dashboard/ui.jsx")).toContain("flex h-full min-w-0 flex-col");expect(read("./components/dashboard/Sidebar.jsx")).toContain("min-h-0 flex-1 overflow-y-auto");});
 it("duplicates collapse across date bands",()=>{const now=new Date(2026,11,11,12);const g=groupNotifications([1,2,3].map((id,i)=>({id,kind:"low_stock",title_ar:"مخزون",body_ar:`هودي ${i}`,action_url:"/inventory",created_at:new Date(2026,11,11-i,9).toISOString(),read_at:null})),now);expect(g).toHaveLength(1);expect(g[0].rows[0].count).toBe(3);});
 it("bidi isolates Latin/number runs",()=>{expect(read("./lib/bidiText.jsx")).toContain("[A-Za-z]");});
});
