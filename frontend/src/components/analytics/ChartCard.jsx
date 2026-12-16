import React from "react";
import { useOptionalT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * كرت رسم بياني بيتبني من spec — نفس المكوّن لصفحة التحليلات وللشات
 * (المساعد يبعت spec والواجهة ترسم؛ مفيش رسم من عند الموديل).
 *
 * spec = {
 *   type: "line" | "bar" | "size-strip" | "donut",
 *   title?, subtitle?,
 *   points: [{ label, value, share? }],
 *   formatValue?: (value) => string,
 * }
 *
 * قواعد ثابتة: donut بحد أقصى 5 شرائح (الباقي يتجمّع في "أخرى")،
 * size-strip خلايا بعرض ثابت عشان المقاسات ما تتزحمش، وكل رسم له
 * بديل نصي لقارئ الشاشة. الرسم SVG خفيف — مفيش مكتبة رسوم في الباندل.
 */

const MAX_DONUT_SLICES = 5;
const SLICE_COLORS = ["#2563eb", "#059669", "#d97706", "#7c3aed", "#64748b"];

export function donutSlices(points, otherLabel) {
  const clean = (points || []).filter((p) => p && Number(p.value) > 0);
  const total = clean.reduce((s, p) => s + Number(p.value), 0);
  if (total <= 0) return [];
  const sorted = [...clean].sort((a, b) => b.value - a.value);
  const head = sorted.slice(0, MAX_DONUT_SLICES - 1);
  const tail = sorted.slice(MAX_DONUT_SLICES - 1);
  const slices = sorted.length <= MAX_DONUT_SLICES ? sorted : [
    ...head,
    { label: otherLabel, value: tail.reduce((s, p) => s + Number(p.value), 0) },
  ];
  return slices.map((p, i) => ({
    label: p.label,
    value: Number(p.value),
    share: (Number(p.value) / total) * 100,
    color: SLICE_COLORS[i % SLICE_COLORS.length],
  }));
}

function LineChart({ points, formatValue }) {
  const W = 320, H = 110, PAD = 8;
  const values = points.map((p) => Number(p.value) || 0);
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const span = max - min || 1;
  const step = points.length > 1 ? (W - PAD * 2) / (points.length - 1) : 0;
  const xy = points.map((p, i) => [
    PAD + i * step,
    H - PAD - ((Number(p.value) - min) / span) * (H - PAD * 2),
  ]);
  const path = xy.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const first = points[0], last = points[points.length - 1];
  return (
    <div>
      {/* preserveAspectRatio="none": a wide card (hero/chat) must stretch the
          line to its edges, not centre a 320px drawing in a void. Dots are
          HTML so the stretch cannot turn them into ellipses. */}
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-[84px] w-full" role="img"
          aria-label={`${first.label}: ${formatValue(first.value)} — ${last.label}: ${formatValue(last.value)}`}>
          <path d={`${path} L${W - PAD},${H - PAD} L${PAD},${H - PAD} Z`} fill="currentColor" opacity="0.12" />
          <path d={path} fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        </svg>
        {xy.map(([x, y], i) => (
          <span key={i} aria-hidden="true"
            className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full bg-current"
            style={{
              left: `${(x / W) * 100}%`, top: `${(y / H) * 100}%`,
              width: i === xy.length - 1 ? 7 : 4, height: i === xy.length - 1 ? 7 : 4,
            }} />
        ))}
      </div>
      {/* Axis labels stay LTR to match the line's time direction. */}
      <div dir="ltr" className="flex justify-between text-[11px] text-muted-foreground">
        <span className="max-w-[45%] truncate">{first.label}</span>
        <span className="max-w-[45%] truncate">{last.label}</span>
      </div>
    </div>
  );
}

function BarChart({ points, formatValue }) {
  const max = Math.max(...points.map((p) => Math.abs(Number(p.value) || 0)), 1);
  return (
    <ul className="space-y-4">
      {points.slice(0, 7).map((p, i) => (
        <li key={i} className="flex items-center gap-3 text-[12px]">
          <span className="w-24 shrink-0 truncate text-muted-foreground" title={p.label}>{p.label}</span>
          <span className="h-3.5 min-w-0 flex-1 overflow-hidden rounded bg-surface">
            <span className="block h-full rounded bg-current opacity-80"
              style={{ width: `${Math.max(2, (Math.abs(Number(p.value)) / max) * 100)}%` }} />
          </span>
          <span className="w-28 shrink-0 text-end font-semibold tabular-nums">
            {formatValue(p.value)}
            {p.share != null && Number.isFinite(Number(p.share)) ? (
              // The share is a share of the whole, labelled as one — it
              // never replaces or re-units the value beside it.
              <span className="font-normal text-muted-foreground" title="النسبة من الكل">
                {" "}· {`\u2066${Math.round(Number(p.share) * 10) / 10}%\u2069`}
              </span>
            ) : null}
          </span>
        </li>
      ))}
    </ul>
  );
}

function SizeStrip({ points, formatValue }) {
  const max = Math.max(...points.map((p) => Math.abs(Number(p.value) || 0)), 1);
  return (
    <ul className="flex flex-wrap gap-3" aria-label={points.map((p) => `${p.label}: ${formatValue(p.value)}`).join("، ")}>
      {points.slice(0, 14).map((p, i) => {
        const intensity = Math.abs(Number(p.value)) / max;
        return (
          <li key={i} title={`${p.label}: ${formatValue(p.value)}`}
            className="flex min-w-[64px] max-w-[112px] flex-1 basis-[64px] flex-col items-center gap-0.5 rounded-lg border border-border px-1 py-1.5 text-center"
            style={{ backgroundColor: `color-mix(in srgb, currentColor ${Math.round(intensity * 28)}%, transparent)` }}>
            <span className="max-w-full truncate text-[12px] font-bold">{p.label}</span>
            <span className="max-w-full truncate text-[11px] tabular-nums text-muted-foreground">{formatValue(p.value)}</span>
          </li>
        );
      })}
    </ul>
  );
}

function DonutChart({ points, formatValue, otherLabel }) {
  const slices = donutSlices(points, otherLabel);
  const R = 42, C = 2 * Math.PI * R;
  let offset = 0;
  return (
    <div className="flex items-center gap-3">
      <svg viewBox="0 0 110 110" className="h-[88px] w-[88px] shrink-0 -rotate-90" role="img"
        aria-label={slices.map((s) => `${s.label} ${Math.round(s.share)}%`).join("، ")}>
        {slices.map((s, i) => {
          const len = (s.share / 100) * C;
          const el = (
            <circle key={i} cx="55" cy="55" r={R} fill="none" stroke={s.color} strokeWidth="16"
              strokeDasharray={`${Math.max(len - 1.5, 0)} ${C - len + 1.5}`}
              strokeDashoffset={-offset} />
          );
          offset += len;
          return el;
        })}
      </svg>
      <ul className="min-w-0 flex-1 space-y-1 text-[12px]">
        {slices.map((s, i) => (
          <li key={i} className="flex items-center gap-3">
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: s.color }} />
            <span className="min-w-0 flex-1 truncate" title={s.label}>{s.label}</span>
            <span className="shrink-0 font-semibold tabular-nums">{`\u2066${Math.round(s.share)}%\u2069`}</span>
            <span className="hidden shrink-0 tabular-nums text-muted-foreground [unicode-bidi:isolate] sm:inline">{formatValue(s.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ChartCard({ spec, embedded = false, className }) {
  const t = useOptionalT();
  const points = (spec?.points || []).filter((p) => p && p.value != null);
  const formatValue = spec?.formatValue || ((v) => String(v));
  const body = points.length === 0 ? (
    <p role="status" className="py-2 text-center text-[12.5px] text-muted-foreground">
      {t("analytics.chart.empty", "لا توجد بعد بيانات لهذا الرسم.")}
    </p>
  ) : spec.type === "bar" ? (
    <BarChart points={points} formatValue={formatValue} />
  ) : spec.type === "size-strip" ? (
    <SizeStrip points={points} formatValue={formatValue} />
  ) : spec.type === "donut" ? (
    <DonutChart points={points} formatValue={formatValue} otherLabel={t("analytics.chart.other", "أخرى")} />
  ) : (
    <LineChart points={points} formatValue={formatValue} />
  );

  if (embedded) return <div className={cn("text-primary", className)}>{body}</div>;
  return (
    <section className={cn("rounded-2xl border border-border rounded-2xl border border-border bg-card shadow-card p-4 text-foreground shadow-2xs", className)}>
      {spec?.title ? <h3 className="text-[14px] font-bold">{spec.title}</h3> : null}
      {spec?.subtitle ? <p className="mt-0.5 text-[12.5px] text-muted-foreground">{spec.subtitle}</p> : null}
      <div className="mt-3 text-primary">{body}</div>
    </section>
  );
}
