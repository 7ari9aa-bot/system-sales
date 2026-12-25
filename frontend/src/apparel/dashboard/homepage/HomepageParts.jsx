import React, { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, X } from "lucide-react";
import { abbrevNumber, exactMoney, formatCount, hourLabel, num } from "./format";
import { useI18n, useT } from "@/lib/i18n";

/** Card shell: the whole card is one button opening its drawer. */
export function Card({ icon: Icon, title, detail, problem, className = "", onOpen, children, label }) {
  return (
    <button
      type="button"
      className={`hp-card ${problem ? "is-problem" : ""} ${className}`}
      onClick={onOpen}
      aria-haspopup="dialog"
      // No aria-label by default: it replaced the card's whole content
      // as the accessible name, so a screen reader heard the title and
      // never the numbers inside (UX-01). The name now comes from the
      // content — title, value, basis — unless a caller passes label.
      aria-label={label || undefined}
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
        className={`hp-drawer is-open hp-drawer-${drawer.key || "generic"}`}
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
        {drawer.body}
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
 * Hourly net bars: a comfortable 1280x240 plot (190 all-zero) so the
 * chart actually takes its space in the wide card instead of a flat
 * line in a strip (HAMED live 2026-12-25). Chronological
 * left-to-right, value axis left with five labelled gridlines, peak
 * and current hour labelled above their bars. Height comes from the
 * viewBox aspect at full card width — never a fixed CSS height.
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
  const height = allZero ? 190 : 240;
  const top = 30;
  const axisReserve = 34;
  const negReserve = min < 0 ? 54 : 0;
  const base = height - axisReserve - negReserve;
  // Axis reserve follows the longest grid label ("1.28 مليون" needs
  // more than the old fixed 48 units and was clipped at the SVG edge).
  const axisLabels = (allZero ? [0] : [max, max / 2, 0, min]).map((v) => abbrevNumber(v, lang));
  const plotLeft = Math.max(56, Math.max(...axisLabels.map((l) => String(l).length)) * 9 + 18);
  const plotRight = width - 8;
  const slot = (plotRight - plotLeft) / rows.length;
  const barWidth = Math.min(76, slot * 0.66);
  const slotX = (index) => plotLeft + index * slot + (slot - barWidth) / 2;
  const scale = (value) => {
    if (value >= 0) return max > 0 ? (value / max) * (base - top) : 0;
    return min < 0 ? (value / Math.abs(min)) * (negReserve - 8) : 0;
  };
  // Every second hour on a full day: every third left the axis
  // sparse against a full-width plot (live defect 2026-12-25).
  const labelEvery = rows.length > 10 ? 2 : 1;
  const grid = allZero
    ? [0, 0.25, 0.5, 0.75, 1].map((f) => ({
        y: top + f * (base - top),
        label: f === 1 ? abbrevNumber(0, lang) : null,
      }))
    : (max > 0 ? [max, (max * 3) / 4, max / 2, max / 4, 0] : [0, min / 2, min]).map((gridValue) => ({
        y: base - scale(gridValue),
        label: abbrevNumber(gridValue, lang),
      }));
  const nowIndex = rows.findIndex((row) => currentHour != null && num(row.hour) === currentHour);
  const shortHour = (hour, index) => {
    if (index === nowIndex) return isRtl ? "الآن" : "Now";
    const h = ((Math.round(num(hour)) % 24) + 24) % 24;
    if (!isRtl) return hourLabel(hour, lang);
    // Suffix at every period boundary, not only the first label:
    // a bare "12" or "3" after noon read as morning.
    if (h === 0) return "12ص";
    if (h < 12) return index === 0 ? `${h}ص` : `${h}`;
    if (h === 12) return "12م";
    return h === 13 ? "1م" : `${h - 12}`;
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
            y={(top + base) / 2}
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
          const stub = value === 0 ? 4 : 0;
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
                <text className="hp-chart-label" x={Math.min(Math.max(x + barWidth / 2, plotLeft + 34), width - 42)} y={Math.max(y - 10, 16)} textAnchor="middle">
                  {peakLabel}
                </text>
              ) : null}
              {isNow && !isPeak && !allZero ? (
                <text className="hp-chart-label" x={Math.min(Math.max(x + barWidth / 2, plotLeft + 34), width - 42)} y={Math.max(y - 10, 16)} textAnchor="middle">
                  {nowLabel}
                </text>
              ) : null}
              {index % labelEvery === 0 || isNow ? (
                <text className="hp-chart-axis" x={x + barWidth / 2} y={base + negReserve + 22} textAnchor="middle">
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

export function HomepageSkeleton() {
  const t = useT();
  const { lang } = useI18n();
  return (
    <div
      dir={lang !== "en" ? "rtl" : "ltr"}
      className="hp"
      role="status"
      aria-busy="true"
      aria-label={t("home.command.loading")}
      data-testid="homepage-skeleton"
    >
      <div className="hp-skeleton" style={{ width: "38%" }} />
      <div className="hp-status">
        <div className="hp-skeleton" />
        <div className="hp-skeleton" />
      </div>
      <section className="hp-grid hp-row-hero">
        <div className="hp-skeleton" style={{ minHeight: 148 }} />
        <div className="hp-skeleton" style={{ minHeight: 148 }} />
      </section>
      <div className="hp-skeleton" style={{ minHeight: 168 }} />
      <section className="hp-grid hp-row-3">
        <div className="hp-skeleton" style={{ minHeight: 180 }} />
        <div className="hp-skeleton" style={{ minHeight: 180 }} />
        <div className="hp-skeleton" style={{ minHeight: 180 }} />
      </section>
      <section className="hp-grid hp-row-3">
        <div className="hp-skeleton" style={{ minHeight: 180 }} />
        <div className="hp-skeleton" style={{ minHeight: 180 }} />
        <div className="hp-skeleton" style={{ minHeight: 180 }} />
      </section>
    </div>
  );
}

/** Open order work on the summary screen: stage counts, stuck,
 * deposit-blocked and COD cash — absent entirely when there is no
 * work (or no orders:read), never zero filler. */
export function OrdersWorkStrip({ work, currency }) {
  const t = useT();
  const { lang } = useI18n();
  const stages = work?.stages || null;
  const entries = stages
    ? ["confirm", "pick", "ship", "cod", "problem"]
        .map((stage) => ({ stage, n: num(stages[stage]) }))
        .filter((entry) => entry.n > 0)
    : [];
  const codAwaiting = Object.entries(work?.cod_awaiting_settlement_by_currency || {})
    .filter(([, amount]) => num(amount) > 0);
  const stuckTotal = num(work?.stuck?.total);
  const stuckStage = ["confirm", "pick", "ship"].reduce(
    (best, stage) => (num(work?.stuck?.by_stage?.[stage]) > num(work?.stuck?.by_stage?.[best]) ? stage : best),
    "confirm",
  );
  const depositBlocked = num(work?.deposit_blocked);
  if (!entries.length && !codAwaiting.length && !stuckTotal && !depositBlocked) return null;
  return (
    <nav className="hp-orders-work" data-testid="homepage-orders-work" aria-label={t("home.command.ordersWork.title")}>
      <span className="hp-orders-work-title">{t("home.command.ordersWork.title")}</span>
      {entries.map(({ stage, n }) => (
        <Link key={stage} to={`/orders?stage=${stage}`}
          className={`hp-orders-work-item ${stage === "problem" ? "is-problem" : ""}`}>
          {t(stage === "cod" ? "home.command.ordersWork.codCount" : `home.command.ordersWork.${stage}`, { n: formatCount(n) })}
        </Link>
      ))}
      {stuckTotal > 0 ? (
        <Link to={`/orders?stage=${stuckStage}`} className="hp-orders-work-item is-problem" data-testid="homepage-orders-stuck">
          {t("home.command.ordersWork.stuck", { n: formatCount(stuckTotal), hours: formatCount(Math.round(num(work.stuck.oldest_hours))) })}
        </Link>
      ) : null}
      {depositBlocked > 0 ? (
        <Link to="/orders?stage=confirm" className="hp-orders-work-item is-cod" data-testid="homepage-orders-deposit">
          {work.deposit_shortfall != null
            ? t("home.command.ordersWork.deposit", { n: formatCount(depositBlocked), amount: exactMoney(work.deposit_shortfall, lang, currency) })
            : t("home.command.ordersWork.depositCount", { n: formatCount(depositBlocked) })}
        </Link>
      ) : null}
      {codAwaiting.map(([code, amount]) => (
        <Link key={code} to="/orders?stage=cod" className="hp-orders-work-item is-cod">
          {t("home.command.ordersWork.cod", { amount: exactMoney(amount, lang, code) })}
        </Link>
      ))}
    </nav>
  );
}
