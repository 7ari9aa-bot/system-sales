import React, { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, X } from "lucide-react";
import { abbrevNumber, hourLabel, num } from "./format";

/** Card shell: the whole card is one button opening its drawer. */
export function Card({ icon: Icon, title, detail, problem, className = "", onOpen, children, label }) {
  return (
    <button
      type="button"
      className={`hp-card ${problem ? "is-problem" : ""} ${className}`}
      onClick={onOpen}
      aria-haspopup="dialog"
      aria-label={label || title}
    >
      <span className="hp-card-head">
        {Icon ? (
          <span className="hp-chip" aria-hidden="true">
            <Icon />
          </span>
        ) : null}
        <span className="hp-card-title">{title}</span>
        <span className="hp-detail">
          {detail}
          <ArrowLeft aria-hidden="true" />
        </span>
      </span>
      {children}
    </button>
  );
}

export function Row({ badge, badgeTone = "neutral", label, sub, value, time, dot }) {
  return (
    <span className="hp-row">
      {time ? <span className="hp-time num">{time}</span> : null}
      {dot ? <span className={`hp-tdot ${dot === "bad" ? "is-bad" : dot === "warn" ? "is-warn" : ""}`} aria-hidden="true" /> : null}
      {badge ? <span className={`hp-badge hp-badge-${badgeTone}`}>{badge}</span> : null}
      <span className="hp-row-label" title={typeof label === "string" ? label : undefined}>
        {label}
        {sub ? <span className="hp-row-sub">{sub}</span> : null}
      </span>
      {value != null ? <span className="hp-row-val num">{value}</span> : null}
    </span>
  );
}

/**
 * Moderate-detail drawer: focus moves in on open, Tab cycles inside,
 * Escape and the scrim close it, and focus returns to the card that
 * opened it.
 */
export function Drawer({ drawer, closeLabel, onClose }) {
  const panelRef = useRef(null);
  const closeRef = useRef(null);
  const openerRef = useRef(null);
  const open = Boolean(drawer);

  useEffect(() => {
    if (!open) return undefined;
    openerRef.current = document.activeElement;
    const frame = requestAnimationFrame(() => closeRef.current?.focus());
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      cancelAnimationFrame(frame);
      document.body.style.overflow = previousOverflow;
      if (openerRef.current && document.contains(openerRef.current)) {
        openerRef.current.focus();
      }
    };
  }, [open, drawer?.key]);

  if (!drawer) return null;

  const onKeyDown = (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = panelRef.current?.querySelectorAll(
      'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    if (!focusable || focusable.length === 0) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  };

  return (
    <>
      <div className="hp-scrim is-open" onClick={onClose} aria-hidden="true" />
      <aside
        ref={panelRef}
        className="hp-drawer is-open"
        role="dialog"
        aria-modal="true"
        aria-labelledby="hp-drawer-title"
        onKeyDown={onKeyDown}
      >
        <button
          ref={closeRef}
          type="button"
          className="hp-drawer-close"
          onClick={onClose}
          aria-label={closeLabel}
        >
          <X aria-hidden="true" />
        </button>
        <h2 id="hp-drawer-title">{drawer.title}</h2>
        {drawer.basis ? <p className="hp-drawer-basis">{drawer.basis}</p> : null}
        <dl className="hp-facts">
          {drawer.facts.map((fact, index) => (
            <div className="hp-fact" key={`${fact.label}-${index}`}>
              <dt>{fact.label}</dt>
              <dd className="num">{fact.value}</dd>
            </div>
          ))}
        </dl>
        {drawer.links?.length ? (
          <div className="hp-drawer-actions">
            {drawer.links.map((link, index) =>
              link.onClick ? (
                <button
                  key={link.label}
                  type="button"
                  className={`hp-btn ${index === 0 ? "hp-btn-primary" : "hp-btn-secondary"}`}
                  onClick={link.onClick}
                >
                  {link.label}
                </button>
              ) : (
                <Link
                  key={link.label}
                  to={link.to}
                  className={`hp-btn ${index === 0 ? "hp-btn-primary" : "hp-btn-secondary"}`}
                >
                  {link.label}
                </Link>
              ),
            )}
          </div>
        ) : null}
      </aside>
    </>
  );
}

/**
 * Hourly net bars, model geometry (homepage-command-lessons): a
 * 1280x100 plot, chronological left-to-right in both languages with
 * the value axis on the left, peak and current hour labelled directly
 * above their bars and the current slot named on the axis. The svg
 * renders at full card width with height from its aspect ratio —
 * a fixed CSS height letterboxed the plot into the card's centre
 * with voids either side (live defect 2026-12-25). An all-zero day
 * uses a shorter plot (64) so the flat baseline stays compact.
 */
export function HourlyChart({ hourly, currentHour, lang, ariaLabel, peakLabel, nowLabel, emptyLabel }) {
  const rows = [...(hourly || [])].sort((a, b) => num(a.hour) - num(b.hour));
  if (!rows.length) return null;
  const isRtl = lang !== "en";
  const values = rows.map((row) => num(row.net));
  const max = Math.max(...values, 0);
  const min = Math.min(...values, 0);
  const allZero = values.every((value) => value === 0);
  const peakIndex = values.indexOf(Math.max(...values));
  const width = 1280;
  const height = allZero ? 64 : 100;
  const base = allZero ? 44 : 80;
  const top = allZero ? 10 : 16;
  const plotLeft = 56;
  const plotRight = width - 8;
  const slot = (plotRight - plotLeft) / rows.length;
  const barWidth = Math.min(76, slot * 0.62);
  const slotX = (index) => plotLeft + index * slot + (slot - barWidth) / 2;
  const scale = (value) => {
    if (value >= 0) return max > 0 ? (value / max) * (base - top) : 0;
    return min < 0 ? (value / Math.abs(min)) * (height - 12 - base) : 0;
  };
  // Every second hour on a full day: every third left the axis
  // sparse against a full-width plot (live defect 2026-12-25).
  const labelEvery = rows.length > 10 ? 2 : 1;
  const grid = allZero
    ? [
        { y: top, label: null },
        { y: (top + base) / 2, label: null },
        { y: base, label: abbrevNumber(0, lang) },
      ]
    : (max > 0 ? [max, max / 2, 0] : [0, min / 2, min]).map((gridValue) => ({
        y: base - scale(gridValue),
        label: abbrevNumber(gridValue, lang),
      }));
  const nowIndex = rows.findIndex((row) => currentHour != null && num(row.hour) === currentHour);
  const shortHour = (hour, index) => {
    if (index === nowIndex) return isRtl ? "الآن" : "Now";
    const h = ((Math.round(num(hour)) % 24) + 24) % 24;
    if (!isRtl) return hourLabel(hour, lang);
    if (h === 0) return "12";
    if (h < 12) return index === 0 ? `${h}ص` : `${h}`;
    if (h === 12) return "12";
    return `${h - 12}`;
  };

  return (
    <span className={`hp-chart-wrap ${allZero ? "is-empty" : ""}`}>
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet" role="img" aria-label={ariaLabel}>
        {grid.map((line, index) => (
          <g key={index}>
            <line className="hp-chart-grid" x1={plotLeft} x2={plotRight} y1={line.y} y2={line.y} />
            {line.label != null ? (
              <text className="hp-chart-axis" x={plotLeft - 8} y={line.y + 4} textAnchor="end">
                {line.label}
              </text>
            ) : null}
          </g>
        ))}
        {allZero && emptyLabel ? (
          <text
            className="hp-chart-empty"
            x={width / 2}
            y={(top + base) / 2 - 6}
            textAnchor="middle"
            direction={isRtl ? "rtl" : "ltr"}
          >
            {emptyLabel}
          </text>
        ) : null}
        {rows.map((row, index) => {
          const value = num(row.net);
          const barHeight = Math.abs(scale(value));
          const x = slotX(index);
          const stub = value === 0 ? 3 : 0;
          const y = value >= 0 ? base - Math.max(barHeight, stub) : base;
          const isPeak = index === peakIndex && value > 0;
          const isNow = index === nowIndex;
          return (
            <g key={`${row.hour}-${index}`}>
              <rect
                className={`hp-chart-bar ${value === 0 ? "is-zero" : ""} ${isPeak ? "is-peak" : isNow ? "is-now" : ""}`}
                data-hour={row.hour}
                data-now={isNow || undefined}
                x={x}
                y={y}
                width={barWidth}
                height={Math.max(barHeight, stub, value === 0 ? 0 : 2)}
                rx="4"
              />
              {isPeak ? (
                <text className="hp-chart-label" x={x + barWidth / 2} y={Math.max(y - 8, 12)} textAnchor="middle">
                  {peakLabel}
                </text>
              ) : null}
              {isNow && !isPeak && !allZero ? (
                <text className="hp-chart-label" x={x + barWidth / 2} y={Math.max(y - 8, 12)} textAnchor="middle">
                  {nowLabel}
                </text>
              ) : null}
              {index % labelEvery === 0 || isNow ? (
                <text className="hp-chart-axis" x={x + barWidth / 2} y={base + 18} textAnchor="middle">
                  {shortHour(row.hour, index)}
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
    </span>
  );
}
