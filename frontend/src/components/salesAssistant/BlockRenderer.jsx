/** Render blocks for an assistant turn — the CLOSED server vocabulary.
 *  Each block type gets the same visual treatment as the dashboard's own
 *  stat cards (font-display tabular-nums, tone tiles) — the chat must read
 *  as the product, not a terminal. Money arrives as strings and is grouped
 *  for DISPLAY only; never parsed into math. Unknown types render nothing. */

import React from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Banknote,
  Info,
  Package,
  RotateCcw,
  ShoppingBag,
  Sparkles,
  TrendingUp,
  Truck,
  Users,
} from "lucide-react";
import { Badge } from "@/components/dashboard/ui";
import { useI18n, useT } from "@/lib/i18n";
import { labelLabel, metricLabel, noticeText, periodLabel, unitLabel } from "./kpiWords";

// Lazy: chart code stays out of every bundle that merely imports the block
// vocabulary (the voice screen is in the initial bundle; its margin is bytes).
const ChartBlocks = React.lazy(() => import("./ChartBlocks"));

const METRIC_ICONS = [
  ["revenue", Banknote],
  ["sales", TrendingUp],
  ["orders", ShoppingBag],
  ["aov", Banknote],
  ["refund", RotateCcw],
  ["returns", RotateCcw],
  ["customer", Users],
  ["shipping", Truck],
  ["fulfillment", Truck],
  ["stock", Package],
  ["inventory", Package],
];

const groupDigits = (value) => {
  if (typeof value !== "string" || !/^-?\d+(\.\d+)?$/.test(value.trim())) return value;
  const [intPart, decPart] = value.trim().split(".");
  const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return decPart !== undefined ? `${grouped}.${decPart}` : grouped;
};

function metricIcon(metric) {
  const needle = (metric || "").toLowerCase();
  for (const [frag, Icon] of METRIC_ICONS) {
    if (needle.includes(frag)) return Icon;
  }
  return Sparkles;
}

// A card that looks like a button must act like one: known metrics link to
// the screen that owns the number; anything else renders flat, no shadow.
const METRIC_ROUTES = [
  [["stock", "inventory", "variant_available", "product_available", "product_stock"], "/cashier/inventory"],
  [["refund", "returns"], "/cashier/returns/log"],
  [["customer"], "/customers"],
  [["revenue", "sales", "orders", "aov", "collected"], "/cashier/sales"],
];
function metricRoute(metric) {
  const needle = (metric || "").toLowerCase();
  for (const [frags, route] of METRIC_ROUTES) {
    if (frags.some((f) => needle.includes(f))) return route;
  }
  return null;
}

function KpiCard({ block }) {
  const t = useT();
  const { lang } = useI18n();
  const Icon = metricIcon(block.metric);
  const unit = unitLabel(block.unit, lang);
  const windowText = periodLabel(block, t, lang);
  const route = metricRoute(block.metric);
  const body = (
    <>
      <div className="flex items-center justify-between gap-3">
        <span className="h-8 w-8 shrink-0 rounded-lg grid place-items-center bg-primary/10 text-primary">
          <Icon className="h-4 w-4" />
        </span>
        {windowText ? (
          <Badge tone="muted">
            <span className="whitespace-normal text-center leading-tight">{windowText}</span>
          </Badge>
        ) : null}
      </div>
      <div className="mt-2.5 font-display text-[20px] font-semibold tabular-nums leading-none">
        {groupDigits(block.value)}
        {unit ? <span className="text-[12px] font-medium text-muted-foreground"> {unit}</span> : null}
      </div>
      <div title={metricLabel(block.metric, t, lang) || labelLabel(block.label, lang) || undefined}
        className="mt-1.5 text-[11.5px] text-muted-foreground leading-tight truncate">
        {metricLabel(block.metric, t, lang) || labelLabel(block.label, lang) || t("kpi.metric.unnamed")}
      </div>
    </>
  );
  if (!route) {
    return <div className="rounded-2xl border border-border bg-card p-3 min-w-0">{body}</div>;
  }
  return (
    <Link
      to={route}
      className="block rounded-2xl border border-border bg-card shadow-card p-3 min-w-0 transition hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
    >
      {body}
    </Link>
  );
}

const CONFIDENCE_TONE = { HIGH: "success", MEDIUM: "primary", LOW: "muted" };

function FindingsCard({ items }) {
  const t = useT();
  return (
    <div className="border border-border overflow-hidden">
      <div className="px-3.5 py-2 bg-surface text-[11.5px] font-medium text-muted-foreground">
        {t("salesAssistant.findingsTitle")}
      </div>
      <ul className="divide-y divide-border">
        {(items ?? []).map((f, j) => (
          <li key={j} className="px-3.5 py-2.5 flex items-start gap-3">
            <span
              className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${
                f.confidence === "HIGH"
                  ? "bg-success"
                  : f.confidence === "MEDIUM"
                    ? "bg-primary"
                    : "bg-muted-foreground/50"
              }`}
            />
            <div className="min-w-0 flex-1">
              <p dir="auto" className="text-[13px] leading-6 break-words">{f.statement}</p>
              <div className="mt-1 flex flex-wrap items-center gap-3">
                <Badge tone={CONFIDENCE_TONE[f.confidence] || "muted"}>
                  {t("salesAssistant.confidence")}:{" "}
                  {t(`salesAssistant.confidence.${f.confidence}`, f.confidence)}
                </Badge>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function BlockRenderer({ blocks, onChip }) {
  const t = useT();
  if (!Array.isArray(blocks) || blocks.length === 0) return null;
  // Server order is the answer's order: render blocks where they arrive,
  // grouping only consecutive KPI cards into their grid.
  const groups = [];
  for (const b of blocks) {
    if (!b || typeof b !== "object") continue;
    // "text" is the answer itself (MessageList shows it formatted) and
    // "refs" are run ids for engineers, not for the owner.
    if (b.type === "text" || b.type === "refs") continue;
    const last = groups[groups.length - 1];
    if (b.type === "kpi" && last?.kind === "kpis") last.items.push(b);
    else if (b.type === "kpi") groups.push({ kind: "kpis", items: [b] });
    else groups.push({ kind: "block", block: b });
  }
  return (
    <div className="space-y-4 min-w-0">
      {groups.map((group, gi) => {
        if (group.kind === "kpis") {
          return (
            // Columns follow the card count, edge to edge with hairlines:
            // the old fixed three columns stranded the fourth (net) card
            // beside two empty columns (live 2026-12-09).
            <div
              key={`kpis-${gi}`}
              data-testid="kpi-grid"
              className={`grid gap-5 ${
                group.items.length === 1
                  ? "grid-cols-1"
                  : group.items.length === 2
                    ? "sm:grid-cols-2"
                    : group.items.length === 3
                      ? "sm:grid-cols-3"
                      : "sm:grid-cols-2 xl:grid-cols-4"
              }`}
            >
              {group.items.map((b, i) => <KpiCard key={`kpi-${i}`} block={b} />)}
            </div>
          );
        }
        const b = group.block;
        switch (b.type) {
          case "findings":
            return <FindingsCard key={`f-${gi}`} items={b.items} />;
          case "chart":
          case "metric_chart":
            return (
              <React.Suspense key={`c-${gi}`} fallback={<div aria-hidden className="min-h-[120px]" />}>
                <ChartBlocks blocks={[b]} />
              </React.Suspense>
            );
          case "citations":
            return (
              <p key={`cite-${gi}`} data-testid="assistant-citations" className="text-[11.5px] leading-6 text-muted-foreground">
                <span className="font-medium">{t("salesAssistant.citations")}:</span>{" "}
                {(b.items ?? []).map((item) => item.label || item.tool).filter(Boolean).join(" · ")}
              </p>
            );
          case "clarifying_chips": {
            const chips = Array.isArray(b.chips) ? b.chips.filter((c) => c?.label && c?.value) : [];
            if (!chips.length) return null;
            return (
              <div key={`chips-${gi}`} className="space-y-2">
                {b.question ? (
                  <p dir="auto" className="text-[12.5px] text-muted-foreground">{b.question}</p>
                ) : null}
                <div className="flex flex-wrap gap-2">
                  {chips.map((chip, ci) => (
                    <button
                      key={`chip-${ci}`}
                      type="button"
                      dir="auto"
                      disabled={!onChip}
                      onClick={() => onChip?.(chip.value)}
                      className="rounded-full border border-border bg-surface px-3 py-1.5 text-[12.5px] font-medium text-foreground transition-colors hover:bg-muted disabled:opacity-60"
                    >
                      {chip.label}
                    </button>
                  ))}
                </div>
              </div>
            );
          }
          case "notice":
            return (
              <div
                key={`n-${gi}`}
                className={
                  b.severity === "warning"
                    ? "flex items-start gap-3 bg-warning/10 text-warning px-3.5 py-2.5 text-[12.5px] leading-6"
                    : "flex items-start gap-3 bg-surface text-muted-foreground px-3.5 py-2.5 text-[12.5px] leading-6"
                }
              >
                {b.severity === "warning" ? (
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                ) : (
                  <Info className="h-4 w-4 shrink-0 mt-0.5" />
                )}
                <span dir="auto" className="min-w-0 break-words">{noticeText(b.message, t) || b.message}</span>
              </div>
            );
          default:
            // Unknown type: say so honestly instead of silently dropping
            // part of the answer; never invent a renderer for it.
            return (
              <p key={`u-${gi}`} role="status"
                className="rounded-2xl bg-surface px-3.5 py-2.5 text-[12.5px] text-muted-foreground">
                {t("salesAssistant.unknownBlock")}
              </p>
            );
        }
      })}
    </div>
  );
}
