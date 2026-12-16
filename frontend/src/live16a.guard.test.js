import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read=(p)=>readFileSync(new URL(p,import.meta.url),"utf8");
describe("live16a dashboard stability",()=>{
 it("mounted dashboard subscribes to SWR revalidation",()=>{const s=read("./hooks/useSalesStats.js");expect(s).toContain('subscribeCache("/analytics/dashboard"');expect(s).toContain("subscribeCache(path");expect(read("./hooks/useUsageSummary.js")).toContain('subscribeCache("/ai/usage/summary"');});
 it("loading KPIs are skeletons not dashes",()=>{const s=read("./apparel/dashboard/components/ApparelPulse.jsx");expect(s).not.toContain('? "—"');expect(s).toContain("<Skeleton");});
 it("notification tabs count totals (live20-a) and loads cannot race",()=>{const s=read("./components/dashboard/Header.jsx");expect(s).toContain("({summary.total})");expect(s).toContain("summary.unread !== summary.total");expect(s).toContain("({entry.total})");expect(s).not.toContain("entry.unread ?? entry.total");expect(s).toContain("seq !== loadSeqRef.current");});
 it("greeting gap, sidebar titles, voice inset",()=>{expect(read("./components/dashboard/Header.jsx")).toContain("gap-1.5 font-display");expect(read("./components/dashboard/Sidebar.jsx")).toContain("title={item.label}");expect(read("./voice/FloatingVoiceCall.jsx")).toContain("bottom-24 right-8");});
});
