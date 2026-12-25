import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read=(p)=>readFileSync(new URL(p,import.meta.url),"utf8");
describe("live16a dashboard stability",()=>{
 it("mounted dashboard subscribes to SWR revalidation",()=>{const s=read("./hooks/useSalesStats.js");expect(s).toContain('subscribeCache("/analytics/dashboard"');expect(s).toContain("subscribeCache(path");expect(read("./hooks/useUsageSummary.js")).toContain('subscribeCache("/ai/usage/summary"');});
 it("loading KPIs are skeletons not dashes",()=>{const s=read("./apparel/dashboard/homepage/Homepage.jsx");expect(s).not.toContain('? "—"');expect(s).toContain("HomepageSkeleton");expect(read("./apparel/dashboard/homepage/HomepageParts.jsx")).toContain("hp-skeleton");});
 it("bell shows latest five, badge counts unread, loads cannot race",()=>{const s=read("./components/dashboard/Header.jsx");expect(s).toContain("slice(0, 5)");expect(s).toContain("summaryResult.value?.unread");expect(s).toContain("seq !== loadSeqRef.current");expect(s).not.toContain("kindFilter");});
 it("greeting gap, sidebar titles, voice inset",()=>{expect(read("./components/dashboard/Header.jsx")).toContain("gap-1.5 font-display");expect(read("./components/dashboard/Sidebar.jsx")).toContain("title={item.label}");expect(read("./voice/FloatingVoiceCall.jsx")).toContain("bottom-24 right-8");});
});
