/**
 * Loading-root round: page-matched skeletons. Analytics must render the
 * full final geometry (6 KPI + 9 cards at final spans) in ONE stage —
 * the old half-skeleton (6 KPI half-width + 3 white cards) is the
 * "empty white cards" stage HAMED saw. Dashboard = 5 KPI + attention +
 * chart/inventory. Boot tone must use the explicit bsk-* palette.
 */
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AnalyticsSkeleton, DashboardSkeleton, RoutePageSkeleton } from "./PageSkeletons";

const count = (html, needle) => html.split(needle).length - 1;

describe("page-matched skeletons", () => {
  it("analytics skeleton is the full 6 KPI + 9 card geometry", () => {
    const html = renderToStaticMarkup(<AnalyticsSkeleton />);
    expect(html).toContain('data-testid="analytics-skeleton"');
    // 6 KPI cells at final span.
    expect(count(html, "lg:col-span-2")).toBe(6);
    // 9 cards: 6/3/3 + 4/4/4 + 4/4/4.
    expect(count(html, "lg:col-span-6")).toBe(1);
    expect(count(html, "lg:col-span-3")).toBe(2);
    expect(count(html, "lg:col-span-4")).toBe(6);
    // Grey bars inside the cells, never empty white cards.
    expect(html).toContain("bg-muted");
    expect(html).toContain("animate-pulse");
  });

  it("analytics in-page loading state uses the same grids without chrome", () => {
    const html = renderToStaticMarkup(<AnalyticsSkeleton chrome={false} />);
    expect(count(html, "lg:col-span-2")).toBe(6);
    expect(count(html, "lg:col-span-4")).toBe(6);
    expect(html).not.toContain('data-testid="analytics-skeleton"');
  });

  it("dashboard skeleton is 5 KPI + attention + chart/inventory grid", () => {
    const html = renderToStaticMarkup(<DashboardSkeleton />);
    expect(html).toContain('data-testid="dashboard-skeleton"');
    expect(html).toContain("xl:grid-cols-5");
    expect(html).toContain("xl:col-span-2");
    expect(html).toContain("h-[200px]");
  });

  it("boot tone uses the explicit bsk palette, never theme tokens", () => {
    const html = renderToStaticMarkup(<RoutePageSkeleton pathname="/analytics" boot />);
    expect(html).toContain("bsk-card");
    expect(html).toContain("bsk-bar");
    expect(html).not.toContain("bg-card");
    expect(html).not.toContain("bg-muted");
  });

  it("route picker matches page skeletons and falls back generic", () => {
    expect(renderToStaticMarkup(<RoutePageSkeleton pathname="/dashboard" />)).toContain(
      'data-testid="dashboard-skeleton"',
    );
    expect(renderToStaticMarkup(<RoutePageSkeleton pathname="/analytics/profit" />)).toContain(
      'data-testid="analytics-skeleton"',
    );
    expect(renderToStaticMarkup(<RoutePageSkeleton pathname="/customers" />)).not.toContain(
      "data-testid=",
    );
    // Settings is page-matched now, not the generic cards (review2).
    const settings = renderToStaticMarkup(<RoutePageSkeleton pathname="/settings/channels" />);
    expect(settings).toContain('data-testid="settings-skeleton"');
    expect(count(settings, "min-h-[52px]")).toBe(10);
    const settingsBoot = renderToStaticMarkup(
      <RoutePageSkeleton pathname="/settings" boot />,
    );
    expect(settingsBoot).toContain("bsk-card");
    expect(settingsBoot).not.toContain("bg-card");
  });
});
