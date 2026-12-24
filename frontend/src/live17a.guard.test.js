import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { formatTokens } from "@/components/dashboard/TokenIndicator";
import { formatDayLabel } from "@/lib/dashboardData";

// Live dashboard review 2026-12-11 (live17-a): header menus overlapped,
// attention card duplicated stock, chart axis lied about time, KPI row
// read LTR inside an Arabic page, dollar/shirt icons, duplicate
// notification filter rows, collapsed sidebar badge lost its number,
// voice dismiss badge clipped at the edge.
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live17-a dashboard defects", () => {
  it("token menu is a Radix dropdown like bell/help (menus close each other, Escape works)", () => {
    const src = read("./components/dashboard/TokenIndicator.jsx");
    expect(src).toContain("DropdownMenu");
    expect(src).not.toContain('document.addEventListener("mousedown"');
    expect(src).toContain('navigate("/usage")');
  });

  it("token count compacts past a million (not 1012.6K)", () => {
    expect(formatTokens(1012650)).toBe("1.01M");
    expect(formatTokens(12500)).toBe("12.5K");
    expect(formatTokens(950)).toBe("950");
  });

  it("homepage has no attention card repeating stock; content follows UI direction", () => {
    const home = read("./apparel/dashboard/homepage/Homepage.jsx");
    expect(home).not.toContain("NeedsAttention");
    expect(home).not.toContain("home.attention");
    expect(home).toContain('dir={isRtl ? "rtl" : "ltr"}');
  });

  it("chart is linear (no invented between-day values) and tooltip date matches axis", () => {
    const chart = read("./components/dashboard/sections/SalesAreaChart.jsx");
    expect(chart).toContain('type="linear"');
    expect(chart).not.toContain('type="monotone"');
    expect(formatDayLabel("2026-12-08")).toBe("8/12");
    expect(read("./components/dashboard/sections/SalesPerformance.jsx")).toContain(
      "formatDayLabel(payload[0]?.payload?.label)",
    );
    // The homepage chart is hourly bars, labelled at the peak and now.
    const parts = read("./apparel/dashboard/homepage/HomepageParts.jsx");
    expect(parts).toContain("is-peak");
    expect(parts).toContain("is-now");
  });

  it("KPI icons match currency/orders and amounts never orphan the currency", () => {
    const home = read("./apparel/dashboard/homepage/Homepage.jsx");
    expect(home).not.toContain("DollarSign");
    expect(home).toContain("Wallet");
    expect(home).toContain("MonitorSmartphone");
    expect(read("./apparel/dashboard/homepage/homepage.css")).toContain("white-space: nowrap");
  });

  it("bell has one filter row (tabs), no digest duplicate, rows carry a time", () => {
    const header = read("./components/dashboard/Header.jsx");
    expect(header).not.toContain("notif-digest-");
    expect(header).not.toContain("/notifications/digest");
    expect(header).toContain("n.created_at");
  });

  it("collapsed sidebar badge keeps its number; voice badge sits inside the edge", () => {
    const sidebar = read("./components/dashboard/Sidebar.jsx");
    expect(sidebar).not.toContain("h-1.5 w-1.5 rounded-full bg-primary");
    expect(sidebar).toContain("item.badge > 99");
    const voice = read("./voice/FloatingVoiceCall.jsx");
    expect(voice).toContain("absolute -top-1 -right-1");
    expect(voice).not.toContain("absolute -top-2 -right-2");
  });
});
