import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  BarChart3,
  Clock,
  MonitorSmartphone,
  Plus,
  Shirt,
  Sparkles,
  Truck,
  Wallet,
} from "lucide-react";
import { apiCached, isWorkspaceUnavailableError, peekCache, subscribeCache } from "@/lib/api";
import { subscribeRealtime } from "@/lib/realtimeHub";
import { useI18n, useT } from "@/lib/i18n";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import useUsageSummary from "@/hooks/useUsageSummary";
import WorkspaceUnavailableNotice from "@/components/dashboard/WorkspaceUnavailableNotice";
import { Card, Drawer, HourlyChart, Row } from "./HomepageParts";
import {
  CHANNEL_KEYS,
  KIND_KEYS,
  abbrevMoney,
  abbrevNumber,
  addMoney,
  exactMoney,
  formatBusinessDate,
  formatCount,
  formatDay,
  formatTime,
  hourInZone,
  hourLabel,
  isDelayed,
  num,
} from "./format";
import "./homepage.css";

export const HOMEPAGE_PATH = "/analytics/homepage";

const LINKS = {
  sales: "/cashier/sales",
  shifts: "/cashier/shifts",
  reports: "/cashier/reports",
  inventory: "/cashier/inventory",
  suppliers: "/cashier/suppliers",
  customers: "/customers",
  purchases: "/cashier/purchases",
  pos: "/cashier/pos",
  assistant: "/sales-assistant",
  marketing: "/brand-marketing",
  activityLog: "/cashier/activity-log",
};

function firstSteps(t, keys) {
  return (
    <span className="hp-rows">
      {keys.map(([label, sub], index) => (
        <Row
          key={label}
          label={t(label)}
          sub={sub ? t(sub) : undefined}
          value={index === 0 ? t("home.command.step.start") : t("home.command.step.next")}
        />
      ))}
    </span>
  );
}

/** Empty card: one honest line, nothing else. Separator rows with
 *  no values under it read as filler and stretch the card past its
 *  content (live defect 2026-12-25); the card shrinks to this line
 *  and the drawer still explains what fills it. */
function emptyLine(t, emptyKey) {
  return <span className="hp-empty">{t(emptyKey)}</span>;
}

/**
 * The shop command centre: today's money, the shift, hourly sales, sizes
 * on the move, near dues, incoming goods, channels, the assistant and
 * today's timeline — one dynamic summary, problems surfacing inside
 * their natural card. Sections the server withholds (null, by
 * permission) are absent and the grid reflows around them.
 */
export function HomepageView({ data, usage, showAssistant, onRetryUsage, ordersWork }) {
  const t = useT();
  const { lang } = useI18n();
  const isRtl = lang !== "en";
  const [drawerKey, setDrawerKey] = useState(null);

  const currency = data.currency || "EGP";
  const timeZone = data.timezone || undefined;
  const today = data.today || {};
  const firstDay = Boolean(data.first_day);
  const money = useCallback((value) => exactMoney(value, lang, currency), [lang, currency]);
  const abbrev = useCallback((value) => abbrevMoney(value, lang, currency), [lang, currency]);

  const shift = data.shift ?? null;
  const dues = data.dues ?? null;
  const sizes = data.sizes ?? null;
  const incoming = data.incoming ?? null;
  const timeline = Array.isArray(data.timeline) ? data.timeline : [];
  const channels = Array.isArray(today.channels) ? today.channels : [];
  const currentHour = hourInZone(data.as_of, timeZone);
  // Never draw hours that have not happened yet: the server already
  // stops at the current hour, and the empty/first-day filler below
  // used to pad a full 24h of future zero bars after "now".
  const hourly = (Array.isArray(today.hourly) ? today.hourly : []).filter(
    (row) => currentHour == null || num(row.hour) <= currentHour,
  );

  // Shop money is finance:read server-side: without it today.net (and
  // every money field) is null, and the money cards are absent — never
  // zero-filled. Operational counts still show.
  const showMoney = today.net != null;
  // "Near" is one definition on both ledgers, computed server-side:
  // overdue + due within 7 days. Far and dateless balances are named
  // in their own rows, never folded into this headline.
  const nearDues = dues
    ? addMoney([dues.supplier?.near_total ?? "0", dues.customer?.near_total ?? "0"])
    : "0";
  const duesOverdue = dues
    ? num(dues.supplier?.overdue) > 0 || num(dues.customer?.overdue_amount) > 0
    : false;
  const delayedOrders = incoming
    ? (incoming.orders || []).filter((order) => isDelayed(order, data.business_date))
    : [];
  const nextIncoming = incoming?.orders?.[0] || null;

  const delta = today.delta_pct == null ? null : num(today.delta_pct);
  const heroAbbrev = abbrev(today.net ?? "0");
  const peakHour = hourly.length
    ? hourly.reduce((best, row) => (num(row.net) > num(best.net) ? row : best), hourly[0])
    : null;
  const nowHour = hourly.find((row) => num(row.hour) === currentHour) || hourly[hourly.length - 1];

  const channelLabel = (channel) => {
    const key = CHANNEL_KEYS[String(channel || "").toLowerCase()];
    return key ? t(key) : String(channel || "");
  };
  const kindLabel = (event) => {
    const key = KIND_KEYS[String(event.kind || "").toLowerCase()];
    return key ? t(key) : event.label || String(event.kind || "");
  };

  // Each card's drawer is designed around its own work — an equation
  // for net sales, session cards for the shift, the chart itself,
  // stock bars for sizes, two ledgers for dues, receiving progress
  // for incoming, share bars for channels, a token split for the
  // assistant, a vertical timeline for the day. No generic
  // label/value profile repeated across cards (HAMED 2026-12-25).
  const drawers = useMemo(() => {
    const map = {};
    const pct = (part, whole) => (whole > 0 ? Math.min(100, Math.max(0, (part / whole) * 100)) : 0);
    const empty = (text) => <p className="hp-drawer-empty">{text}</p>;

    map.net = {
      title: t("home.command.hero.title"),
      basis: formatBusinessDate(data.as_of, lang, timeZone),
      body: firstDay ? (
        empty(t("home.command.hero.firstBasis"))
      ) : (
        <div className="hp-d-net">
          <div className="hp-d-net-hero">
            <span>{t("home.command.hero.netExact")}</span>
            <strong className="num">{money(today.net)}</strong>
            {delta != null ? (
              <em>{delta === 0 ? t("home.command.hero.deltaFlat") : t(delta > 0 ? "home.command.hero.deltaUp" : "home.command.hero.deltaDown", { p: Math.abs(delta).toFixed(delta % 1 ? 1 : 0) })}</em>
            ) : null}
          </div>
          {[
            // The equation reconciles: gross - refunded = net. An
            // exchange is already a return plus a sale inside those
            // two sums, and drawer cash-out already contains refund
            // cash — listing either again double-counted it.
            [t("home.command.hero.gross"), today.gross, ""],
            [t("home.command.hero.refunded"), today.refunded, "is-minus"],
          ].map(([label, value, tone]) => (
            <div className="hp-d-water" key={label}>
              <span>{label}</span>
              <span className="hp-d-bar"><i className={tone} style={{ width: `${pct(Math.abs(num(value)), Math.abs(num(today.gross)) || Math.abs(num(today.net)))}%` }} /></span>
              <b className="num">{tone ? "−" : ""}{money(value)}</b>
            </div>
          ))}
          <div className="hp-d-chips">
            {today.orders != null ? (
              <span>{t("home.command.hero.orders")} <b className="num">{formatCount(today.orders)}</b></span>
            ) : null}
            <span>{t("home.command.hero.aov")} <b className="num">{money(today.aov)}</b></span>
            {today.previous_same_time_net != null ? (
              <span>{t("home.command.hero.previous")} <b className="num">{money(today.previous_same_time_net)}</b></span>
            ) : null}
          </div>
        </div>
      ),
      links: [{ to: LINKS.sales, label: t("home.command.hero.goSales") }],
    };

    if (shift) {
      map.shift = {
        title: t("home.command.shift.title"),
        basis: t("home.command.shift.openCount", { n: formatCount(shift.open_count) }),
        body: (
          <div className="hp-d-shift">
            {shift.cash_in != null ? (
              <div className="hp-d-flow">
                <span className="is-in"><small>{t("home.command.shift.cashIn")}</small><b className="num">{money(shift.cash_in)}</b></span>
                <span className="hp-d-flow-arrow" aria-hidden="true">⇄</span>
                <span className="is-out"><small>{t("home.command.shift.cashOut")}</small><b className="num">{money(shift.cash_out)}</b></span>
              </div>
            ) : null}
            {(shift.sessions || []).map((session, index) => (
              <article className="hp-d-session" key={`${session.register_name}-${index}`}>
                <span className="hp-d-avatar" aria-hidden="true">{(session.cashier_name || "؟").trim().charAt(0)}</span>
                <div>
                  <strong>{session.cashier_name || "—"}</strong>
                  <small>{session.register_name || "—"} • {t("home.command.shift.openedAt")} <span className="num">{formatTime(session.opened_at, timeZone)}</span></small>
                </div>
              </article>
            ))}
            {!(shift.sessions || []).length ? empty(t("home.command.status.shiftClosed")) : null}
          </div>
        ),
        links: [{ to: LINKS.shifts, label: t("home.command.shift.go") }],
      };
    }

    map.chart = {
      title: t("home.command.chart.title"),
      basis: t("home.command.chart.basis", { time: formatTime(data.as_of, timeZone) }),
      body: hourly.length ? (
        <div className="hp-d-chart">
          <HourlyChart
            hourly={hourly}
            currentHour={currentHour}
            lang={lang}
            ariaLabel={t("home.command.chart.aria", {
              peak: peakHour ? abbrevMoney(peakHour.net, lang, currency).value : "",
              now: nowHour ? abbrevMoney(nowHour.net, lang, currency).value : "",
            })}
            peakLabel={t("home.command.chart.peak", { value: peakHour ? abbrevNumber(peakHour.net, lang) : "" })}
            nowLabel={t("home.command.chart.now", { value: nowHour ? abbrevNumber(nowHour.net, lang) : "" })}
            emptyLabel={t("home.command.chart.empty")}
          />
          {/* Peak/now are labelled on the bars themselves; the drawer
              adds only what the card cannot say (order count), never a
              second copy of the same figure. */}
          <div className="hp-d-chips">
            {today.orders != null ? (
              <span>{t("home.command.hero.orders")} <b className="num">{formatCount(hourly.reduce((sum, row) => sum + num(row.orders), 0))}</b></span>
            ) : null}
          </div>
          <div className="hp-d-hours">
            {[...hourly].sort((a, b) => num(a.hour) - num(b.hour)).map((row) => (
              <span key={row.hour} className={num(row.hour) === currentHour ? "is-now" : ""}>
                <small>{hourLabel(row.hour, lang)}</small>
                <b className="num">{abbrevNumber(row.net, lang)}</b>
                {row.orders != null ? <small className="num">{formatCount(row.orders)}</small> : null}
              </span>
            ))}
          </div>
        </div>
      ) : (
        empty(t("home.command.chart.empty"))
      ),
      links: [{ to: LINKS.reports, label: t("home.command.chart.goReports") }],
    };

    if (sizes) {
      map.sizes = {
        title: t("home.command.sizes.title"),
        basis: t("home.command.sizes.basisCounts", { out: formatCount(sizes.out), low: formatCount(sizes.low) }),
        body: (sizes.rows || []).length ? (
          <div className="hp-d-sizes">
            {sizes.rows.map((row) => {
              const status = String(row.status || "").toLowerCase();
              const isOut = status === "out" || num(row.on_hand) <= 0;
              const isLow = status === "low";
              return (
                <article className="hp-d-size" key={row.variant_id}>
                  <div className="hp-d-size-head">
                    <strong>{row.product_name}</strong>
                    <span className={`hp-badge hp-badge-${isOut ? "bad" : isLow ? "warn" : "neutral"}`}>
                      {isOut ? t("home.command.sizes.out") : isLow ? t("home.command.sizes.low") : t("home.command.sizes.stale")}
                    </span>
                  </div>
                  <div className="hp-d-size-meta">
                    {row.size ? <span className="hp-d-tag num">{row.size}</span> : null}
                    {row.color ? <span className="hp-d-tag">{row.color}</span> : null}
                    <span>{t("home.command.sizes.sold7", { n: formatCount(row.sold_7d) })}</span>
                    {num(row.returned_7d) > 0 ? <span>{t("home.command.sizes.returned7", { n: formatCount(row.returned_7d) })}</span> : null}
                    {row.coverage_days != null ? <span>{t("home.command.sizes.coverage", { n: String(Math.round(num(row.coverage_days) * 10) / 10) })}</span> : null}
                    {num(row.incoming) > 0 ? <span>{t("home.command.sizes.incoming", { n: formatCount(row.incoming) })}</span> : null}
                    {row.revenue_7d != null ? <b className="num">{money(row.revenue_7d)}</b> : null}
                  </div>
                  <div className="hp-d-stock" role="img" aria-label={t("home.command.sizes.onHand", { n: formatCount(row.on_hand) })}>
                    <i className={isOut ? "is-out" : isLow ? "is-low" : ""} style={{ width: `${pct(num(row.on_hand), num(row.on_hand) + num(row.sold_7d))}%` }} />
                    <span className="num">{formatCount(row.on_hand)}</span>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          empty(t("home.command.sizes.empty"))
        ),
        links: [{ to: LINKS.inventory, label: t("home.command.sizes.go") }],
      };
    }

    if (dues) {
      map.dues = {
        title: t("home.command.dues.title"),
        basis: t("home.command.dues.basis"),
        body: (
          <div className="hp-d-dues">
            {dues.supplier ? (
              <section>
                <header>
                  <h3>{t("home.command.dues.supplierTotal")}</h3>
                  <strong className="num">{money(dues.supplier.total)}</strong>
                  {num(dues.supplier.overdue) > 0 ? <em className="is-bad">{t("home.command.dues.supplierOverdue")} <span className="num">{money(dues.supplier.overdue)}</span></em> : null}
                  {num(dues.supplier.no_due_date_total) > 0 ? <em>{t("home.command.dues.supplierNoDate")} <span className="num">{money(dues.supplier.no_due_date_total)}</span></em> : null}
                </header>
                {(dues.supplier.documents || []).map((doc) => (
                  <div className="hp-d-due" key={doc.id}>
                    <div>
                      <strong>{doc.supplier_name}</strong>
                      <small>{[doc.number, doc.due_date ? t("home.command.dues.due", { date: formatDay(doc.due_date, lang, timeZone) }) : null].filter(Boolean).join(" • ")}</small>
                    </div>
                    {num(doc.days_overdue) > 0 ? <span className="hp-badge hp-badge-bad">{t("home.command.dues.overdueDays", { n: formatCount(doc.days_overdue) })}</span> : null}
                    <b className="num">{money(doc.balance)}</b>
                  </div>
                ))}
              </section>
            ) : null}
            {dues.customer ? (
              <section>
                <header>
                  <h3>{t("home.command.dues.customerOwed")}</h3>
                  <strong className="num">{money(dues.customer.total_owed)}</strong>
                  <em>{t("home.command.dues.customerNext7")} <span className="num">{money(dues.customer.due_next_7_days)}</span></em>
                  {num(dues.customer.overdue_amount) > 0 ? <em className="is-bad">{t("home.command.dues.customerOverdue")} <span className="num">{money(dues.customer.overdue_amount)}</span></em> : null}
                  {num(dues.customer.unscheduled_amount) > 0 ? <em>{t("home.command.dues.unscheduled")} <span className="num">{money(dues.customer.unscheduled_amount)}</span></em> : null}
                </header>
                {(dues.customer.items || []).map((item) => (
                  <div className="hp-d-due" key={item.customer_id}>
                    <div>
                      <strong>{item.customer_name}</strong>
                      <small>{t("home.command.dues.due", { date: formatDay(item.due_date, lang, timeZone) })}</small>
                    </div>
                    {item.overdue ? <span className="hp-badge hp-badge-bad">{t("home.command.dues.overdue")}</span> : null}
                    <b className="num">{money(item.remaining)}</b>
                  </div>
                ))}
              </section>
            ) : null}
            {!(dues.supplier?.documents || []).length && !(dues.customer?.items || []).length
              ? empty(t("home.command.dues.empty"))
              : null}
          </div>
        ),
        links: [
          ...(dues.supplier ? [{ to: LINKS.suppliers, label: t("home.command.dues.goSuppliers") }] : []),
          ...(dues.customer ? [{ to: LINKS.customers, label: t("home.command.dues.goCustomers") }] : []),
        ],
      };
    }

    if (incoming) {
      map.incoming = {
        title: t("home.command.incoming.title"),
        basis: t("home.command.incoming.basis"),
        body: (incoming.orders || []).length ? (
          <div className="hp-d-incoming">
            {incoming.orders.map((order) => {
              const delayed = isDelayed(order, data.business_date);
              return (
                <article className="hp-d-order" key={order.id}>
                  <div className="hp-d-order-head">
                    <strong>{[order.supplier_name, order.number].filter(Boolean).join(" • ")}</strong>
                    {delayed ? <span className="hp-badge hp-badge-bad">{t("home.command.incoming.delayed")}</span> : null}
                    <b className="num">{money(order.total)}</b>
                  </div>
                  <div className="hp-d-progress">
                    <i style={{ width: `${pct(num(order.received_pieces), num(order.pieces))}%` }} />
                  </div>
                  <small>
                    {order.expected_at ? `${t("home.command.incoming.expected", { date: formatDay(order.expected_at, lang, timeZone) })} • ` : ""}
                    {t("home.command.incoming.received", { received: formatCount(order.received_pieces), pieces: formatCount(order.pieces) })}
                    {order.status ? ` • ${order.status}` : ""}
                  </small>
                </article>
              );
            })}
          </div>
        ) : (
          empty(t("home.command.incoming.empty"))
        ),
        links: [{ to: LINKS.purchases, label: t("home.command.incoming.go") }],
      };
    }

    map.channels = {
      title: t("home.command.channels.title"),
      basis: t("home.command.channels.basis"),
      body: channels.length ? (
        <div className="hp-d-channels">
          {channels.map((row, index) => (
            <div className="hp-d-channel" key={`${row.channel}-${index}`}>
              <span className="hp-d-channel-name">{channelLabel(row.channel)}</span>
              <span className="hp-d-bar"><i style={{ width: `${pct(num(row.orders), channels.reduce((sum, r) => sum + num(r.orders), 0))}%` }} /></span>
              <b className="num">{formatCount(row.orders)}</b>
              {row.net != null ? <span className="num">{money(row.net)}</span> : null}
            </div>
          ))}
        </div>
      ) : (
        empty(t("home.command.channels.empty"))
      ),
      links: [{ to: LINKS.sales, label: t("home.command.channels.go") }],
    };

    if (showAssistant) {
      const inTokens = num(usage?.totals?.tokens_in);
      const outTokens = num(usage?.totals?.tokens_out);
      map.assistant = {
        title: t("home.command.assistant.title"),
        basis: usage?.days ? t("home.command.assistant.basis", { days: formatCount(usage.days) }) : undefined,
        body: usage?.totals ? (
          <div className="hp-d-assistant">
            <div className="hp-d-cost">
              <small>{t("home.command.assistant.cost")}</small>
              <strong className="num">{exactMoney(usage.totals.cost, lang, "USD")}</strong>
            </div>
            <div className="hp-d-tokens" role="img" aria-label={t("home.command.assistant.tokens")}>
              <i className="is-in" style={{ width: `${pct(inTokens, inTokens + outTokens)}%` }} />
              <i className="is-out" style={{ width: `${pct(outTokens, inTokens + outTokens)}%` }} />
            </div>
            <div className="hp-d-chips">
              <span>{t("home.command.assistant.tokensIn")} <b className="num">{formatCount(inTokens)}</b></span>
              <span>{t("home.command.assistant.tokensOut")} <b className="num">{formatCount(outTokens)}</b></span>
              <span>{t("home.command.assistant.tokens")} <b className="num">{formatCount(inTokens + outTokens)}</b></span>
            </div>
          </div>
        ) : (
          empty(usage?.error ? t("home.command.assistant.error") : t("home.command.assistant.loading"))
        ),
        links: [
          { to: LINKS.assistant, label: t("home.command.assistant.goAssistant") },
          { to: LINKS.marketing, label: t("home.command.assistant.goMarketing") },
          ...(usage?.error && onRetryUsage
            ? [{ label: t("home.command.retry"), onClick: onRetryUsage }]
            : []),
        ],
      };
    }

    map.timeline = {
      title: t("home.command.timeline.title"),
      basis: t("home.command.timeline.basis"),
      body: timeline.length ? (
        <ol className="hp-d-timeline">
          {timeline.map((event, index) => {
            const kind = String(event.kind || "").toLowerCase();
            const bad = ["refund", "return", "expense", "stock_out"].includes(kind);
            return (
              <li key={`${event.at}-${index}`} className={bad ? "is-bad" : ""}>
                <span className="hp-d-tl-time num">{formatTime(event.at, timeZone)}</span>
                <span className="hp-d-tl-dot" aria-hidden="true" />
                <div>
                  <strong>{kindLabel(event)}</strong>
                  {event.label ? <small>{event.label}</small> : null}
                </div>
                {event.amount != null ? <b className="num">{money(event.amount)}</b> : null}
              </li>
            );
          })}
        </ol>
      ) : (
        empty(t("home.command.timeline.empty"))
      ),
      links: [{ to: LINKS.activityLog, label: t("home.command.timeline.go") }],
    };
    return map;
    // channelLabel/kindLabel close over t; t identity tracks language.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, dues, firstDay, hourly, incoming, lang, money, onRetryUsage, shift, showAssistant, sizes, t, timeZone, timeline, today, usage, channels, currentHour, peakHour, nowHour, currency, delta]);


  const open = (key) => () => setDrawerKey(key);
  const duesAbbrev = abbrev(nearDues);
  const duesEmpty =
    !(dues?.supplier?.documents || []).length &&
    !(dues?.customer?.items || []).length &&
    num(nearDues) === 0 &&
    num(dues?.supplier?.total) === 0 &&
    num(dues?.customer?.total_owed) === 0;
  const tokensIn = num(usage?.totals?.tokens_in);
  const tokensOut = num(usage?.totals?.tokens_out);
  // Breakdown only when both sides are real: with one side zero the
  // total already equals the other side, and repeating it as a
  // second row is the duplicate 1,334 seen live.
  const showTokenBreakdown = tokensIn > 0 && tokensOut > 0;
  const shiftAbbrev = abbrev(shift?.cash_in ?? "0");
  const totalChannelOrders = channels.reduce((sum, row) => sum + num(row.orders), 0);

  // PM01: the merchant's open order work belongs on the summary screen
  // (what do I do now), not only inside /orders. Counts come from the
  // same /orders/stages endpoint the queue uses, so they cannot drift
  // from the stages they link to. Absent entirely when there is no work
  // (or no orders:read — the endpoint withholds it), never zero filler.
  const workStages = ordersWork?.stages || null;
  const workEntries = workStages
    ? ["confirm", "pick", "ship", "problem"]
        .map((stage) => ({ stage, n: num(workStages[stage]) }))
        .filter((entry) => entry.n > 0)
    : [];
  const codAwaiting = Object.entries(ordersWork?.cod_awaiting_settlement_by_currency || {})
    .filter(([, amount]) => num(amount) > 0);
  const ordersWorkStrip = workEntries.length || codAwaiting.length ? (
    <nav className="hp-orders-work" data-testid="homepage-orders-work" aria-label={t("home.command.ordersWork.title")}>
      <span className="hp-orders-work-title">{t("home.command.ordersWork.title")}</span>
      {workEntries.map(({ stage, n }) => (
        <Link
          key={stage}
          to={`/orders?stage=${stage}`}
          className={`hp-orders-work-item ${stage === "problem" ? "is-problem" : ""}`}
        >
          {t(`home.command.ordersWork.${stage}`, { n: formatCount(n) })}
        </Link>
      ))}
      {codAwaiting.map(([code, amount]) => (
        <Link key={code} to="/orders?stage=cod" className="hp-orders-work-item is-cod">
          {t("home.command.ordersWork.cod", { amount: exactMoney(amount, lang, code) })}
        </Link>
      ))}
    </nav>
  ) : null;

  return (
    <div dir={isRtl ? "rtl" : "ltr"} className="hp" data-testid="homepage-command-centre">
      <header className="hp-header">
        <h1>{t("home.command.title")}</h1>
        <span className="hp-live">
          <span className="hp-dot" aria-hidden="true" />
          {t("home.command.live")} • {formatBusinessDate(data.as_of, lang, timeZone)} •{" "}
          <span className="num">{formatTime(data.as_of, timeZone)}</span>
        </span>
        <span className="hp-head-actions">
          {incoming ? (
            <Link to={LINKS.purchases} className="hp-btn hp-btn-secondary">
              <Truck aria-hidden="true" />
              {t("home.command.registerSupply")}
            </Link>
          ) : null}
          <Link to={LINKS.pos} className="hp-btn hp-btn-primary">
            <Plus aria-hidden="true" />
            {t("home.command.newSale")}
          </Link>
        </span>
      </header>

      <div className="hp-status">
        {shift ? (
          <span className={`hp-status-item ${num(shift.open_count) > 0 || firstDay ? "" : "is-problem"}`}>
            <Clock aria-hidden="true" />
            <span>
              {num(shift.open_count) > 0
                ? shift.sessions?.length === 1
                  ? t("home.command.status.shiftOpen", {
                      name: shift.sessions[0].cashier_name || "",
                      time: formatTime(shift.sessions[0].opened_at, timeZone),
                    })
                  : t("home.command.status.shiftOpenCount", { n: formatCount(shift.open_count) })
                : firstDay
                  ? t("home.command.first.openShift")
                  : t("home.command.status.shiftClosed")}
            </span>
          </span>
        ) : null}
        {incoming ? (
          <span className={`hp-status-item ${delayedOrders.length ? "is-problem" : ""}`}>
            <Truck aria-hidden="true" />
            <span>
              {delayedOrders.length
                ? t("home.command.status.incomingDelayed", {
                    date: formatDay(delayedOrders[0].expected_at, lang, timeZone),
                  })
                : nextIncoming
                  ? t("home.command.status.incomingNext", {
                      date: formatDay(nextIncoming.expected_at, lang, timeZone),
                    })
                  : firstDay
                    ? t("home.command.first.registerSupply")
                    : t("home.command.status.incomingNone")}
            </span>
          </span>
        ) : null}
      </div>

      {ordersWorkStrip}

      <section className={`hp-grid hp-row-hero ${shift && (showMoney || firstDay) ? "" : "is-single"}`}>
        {showMoney || firstDay ? (
        <Card
          title={t("home.command.hero.title")}
          detail={t("home.command.details")}
          className="hp-hero"
          onOpen={open("net")}
        >
          {firstDay ? (
            <>
              <span className="hp-hero-line">
                <span className="hp-value">
                  {t("home.command.hero.firstValue")}
                  <span className="hp-unit">{t("home.command.hero.firstUnit")}</span>
                </span>
              </span>
              <span className="hp-basis">{t("home.command.hero.firstBasis")}</span>
              {firstSteps(t, [
                ["home.command.first.openShift", "home.command.first.openShiftSub"],
                ["home.command.first.registerSupply", "home.command.first.registerSupplySub"],
              ])}
            </>
          ) : (
            <>
              <span className="hp-hero-line">
                <span className="hp-value">
                  <span className="num">{heroAbbrev.value}</span>
                  <span className="hp-unit">{heroAbbrev.unit}</span>
                </span>
                {delta != null ? (
                  <span className={`hp-delta ${delta < 0 ? "is-down" : delta > 0 ? "is-up" : ""}`}>
                    {delta === 0
                      ? t("home.command.hero.deltaFlat")
                      : t(delta > 0 ? "home.command.hero.deltaUp" : "home.command.hero.deltaDown", {
                          p: Math.abs(delta).toFixed(delta % 1 ? 1 : 0),
                        })}
                  </span>
                ) : null}
              </span>
              <span className="hp-basis">
                {t("home.command.hero.basis", {
                  time: formatTime(data.as_of, timeZone),
                  orders: formatCount(today.paid_orders ?? today.orders),
                  aov: money(today.aov),
                })}
              </span>
              <span className="hp-equation">
                <span>
                  <span>{t("home.command.hero.sales")}</span>
                  <b className="num">{abbrevNumber(today.gross, lang)}</b>
                </span>
                <span>
                  <span>{t("home.command.hero.returns")}</span>
                  <b className="num">−{abbrevNumber(today.refunded, lang)}</b>
                </span>
                <span>
                  <span>= {t("home.command.hero.net")}</span>
                  <b className="num">{abbrevNumber(today.net, lang)}</b>
                </span>
              </span>
            </>
          )}
        </Card>
        ) : null}

        {shift ? (
          <Card
            icon={Wallet}
            title={t("home.command.shift.title")}
            detail={t("home.command.details")}
            className="hp-shift-card"
            problem={!firstDay && num(shift.open_count) === 0}
            onOpen={open("shift")}
          >
            {firstDay || num(shift.open_count) === 0 ? (
              <>
                <span className="hp-value">
                  {firstDay ? t("home.command.first.openShift") : t("home.command.shift.closedValue")}
                </span>
                <span className="hp-basis">{t("home.command.shift.closedBasis")}</span>
                {firstDay
                  ? firstSteps(t, [
                      ["home.command.first.openShift", "home.command.first.openShiftSub"],
                      ["home.command.first.registerSupply", "home.command.first.registerSupplySub"],
                    ])
                  : null}
              </>
            ) : shift.cash_in != null ? (
              <>
                <span className="hp-value">
                  <span className="num">{shiftAbbrev.value}</span>
                  <span className="hp-unit">
                    {shiftAbbrev.unit} {t("home.command.shift.cashIn")}
                  </span>
                </span>
                <span className="hp-basis">
                  {shift.sessions?.length === 1
                    ? t("home.command.shift.basis", {
                        name: shift.sessions[0].cashier_name || "",
                        time: formatTime(shift.sessions[0].opened_at, timeZone),
                      })
                    : t("home.command.shift.basisCount", {
                        n: formatCount(shift.open_count),
                      })}
                </span>
                <span className="hp-rows">
                  <Row
                    label={t("home.command.shift.cashOut")}
                    value={`−${abbrev(shift.cash_out).value}\u00A0${abbrev(shift.cash_out).unit}`}
                  />
                </span>
              </>
            ) : (
              <>
                {/* No finance:read: who is on which till since when —
                    operational, and nothing a blind count can price. */}
                <span className="hp-value">
                  {shift.sessions?.length === 1
                    ? shift.sessions[0].cashier_name || shift.sessions[0].register_name || "—"
                    : t("home.command.shift.basisCount", { n: formatCount(shift.open_count) })}
                </span>
                <span className="hp-rows">
                  {(shift.sessions || []).slice(0, 3).map((session, index) => (
                    <Row
                      key={`${session.register_name}-${index}`}
                      label={session.register_name || "—"}
                      sub={`${t("home.command.shift.openedAt")} ${formatTime(session.opened_at, timeZone)}`}
                      value={session.cashier_name || undefined}
                    />
                  ))}
                </span>
              </>
            )}
          </Card>
        ) : null}
      </section>

      {showMoney || firstDay ? (
      <Card
        icon={BarChart3}
        className="hp-chart-card"
        title={t("home.command.chart.title")}
        detail={t("home.command.details")}
        onOpen={open("chart")}
      >
        <>
            <HourlyChart
              hourly={hourly.length && !firstDay ? hourly : Array.from({ length: (currentHour ?? 23) + 1 }, (_, hour) => ({ hour, net: "0", gross: "0", refunded: "0", orders: 0 }))}
              currentHour={currentHour}
              lang={lang}
              ariaLabel={t("home.command.chart.aria", {
                peak: peakHour ? abbrevMoney(peakHour.net, lang, currency).value : "",
                now: nowHour ? abbrevMoney(nowHour.net, lang, currency).value : "",
              })}
              peakLabel={t("home.command.chart.peak", {
                value: peakHour ? abbrevNumber(peakHour.net, lang) : "",
              })}
              nowLabel={t("home.command.chart.now", {
                value: nowHour ? abbrevNumber(nowHour.net, lang) : "",
              })}
              emptyLabel={t("home.command.chart.empty")}
            />
            <span className="hp-basis">
              {hourly.length && !firstDay
                ? t("home.command.chart.basis", { time: formatTime(data.as_of, timeZone) })
                : firstDay
                  ? t("home.command.chart.firstEmpty")
                  : t("home.command.chart.empty")}
            </span>
        </>
      </Card>
      ) : null}

      <section className="hp-grid hp-row-3">
        {sizes ? (
          <Card
            icon={Shirt}
            title={t("home.command.sizes.title")}
            detail={t("home.command.sizes.detail")}
            problem={!firstDay && num(sizes.out) > 0}
            onOpen={open("sizes")}
          >
            {firstDay ? (
              firstSteps(t, [
                ["home.command.first.addProducts", "home.command.first.addProductsSub"],
                ["home.command.first.printBarcode", "home.command.first.printBarcodeSub"],
                ["home.command.first.openCashier", "home.command.first.openCashierSub"],
              ])
            ) : (sizes.rows || []).length ? (
              <>
                <span className="hp-basis">{t("home.command.sizes.basis")}</span>
                <span className="hp-rows">
                    {sizes.rows.slice(0, 3).map((row) => {
                      const status = String(row.status || "").toLowerCase();
                      const isOut = status === "out" || num(row.on_hand) <= 0;
                      const isLow = status === "low";
                      return (
                        <Row
                          key={row.variant_id}
                          badge={isOut ? t("home.command.sizes.out") : isLow ? t("home.command.sizes.low") : t("home.command.sizes.stale")}
                          badgeTone={isOut ? "bad" : isLow ? "warn" : "neutral"}
                          label={[row.product_name, row.size, row.color].filter(Boolean).join(" ")}
                          sub={`${t("home.command.sizes.sold7", { n: formatCount(row.sold_7d) })}${num(row.returned_7d) > 0 ? ` • ${t("home.command.sizes.returned7", { n: formatCount(row.returned_7d) })}` : ""}${row.coverage_days != null ? ` • ${t("home.command.sizes.coverage", { n: String(Math.round(num(row.coverage_days) * 10) / 10) })}` : ""}${num(row.incoming) > 0 ? ` • ${t("home.command.sizes.incoming", { n: formatCount(row.incoming) })}` : ""}`}
                          value={num(row.on_hand) === 0 ? "0" : t("home.command.sizes.onHand", { n: formatCount(row.on_hand) })}
                        />
                      );
                    })}
                </span>
              </>
            ) : (
              emptyLine(t, "home.command.sizes.empty")
            )}
          </Card>
        ) : null}

        {dues ? (
          <Card
            icon={Wallet}
            title={t("home.command.dues.title")}
            detail={t("home.command.details")}
            problem={!firstDay && duesOverdue}
            onOpen={open("dues")}
          >
            {firstDay ? (
              firstSteps(t, [
                ["home.command.first.registerSupply", null],
                ["home.command.first.setDueDate", null],
                ["home.command.first.customerInstalments", null],
              ])
            ) : duesEmpty ? (
              emptyLine(t, "home.command.dues.empty")
            ) : (
              <>
                <span className="hp-value">
                  <span className="num">{duesAbbrev.value}</span>
                  <span className="hp-unit">
                    {duesAbbrev.unit} {t("home.command.dues.near")}
                  </span>
                </span>
                <span className="hp-basis">{t("home.command.dues.basis")}</span>
                <span className="hp-rows">
                  {(dues.supplier?.documents || []).slice(0, 1).map((doc) => (
                    <Row
                      key={doc.id}
                      badge={num(doc.days_overdue) > 0 ? t("home.command.dues.overdueDays", { n: formatCount(doc.days_overdue) }) : undefined}
                      badgeTone="bad"
                      label={doc.supplier_name}
                      sub={doc.due_date ? t("home.command.dues.due", { date: formatDay(doc.due_date, lang, timeZone) }) : doc.number}
                      value={`${abbrev(doc.balance).value}\u00A0${abbrev(doc.balance).unit}`}
                    />
                  ))}
                  {num(dues.customer?.near_total) > 0 ? (
                    <Row
                      badge={num(dues.customer?.overdue_amount) > 0 ? t("home.command.dues.overdue") : undefined}
                      badgeTone="bad"
                      label={t("home.command.dues.customerNear")}
                      value={`${abbrev(dues.customer.near_total).value}\u00A0${abbrev(dues.customer.near_total).unit}`}
                    />
                  ) : null}
                  {num(dues.customer?.unscheduled_amount) > 0 ? (
                    <Row
                      label={t("home.command.dues.unscheduled")}
                      value={`${abbrev(dues.customer.unscheduled_amount).value}\u00A0${abbrev(dues.customer.unscheduled_amount).unit}`}
                    />
                  ) : num(dues.supplier?.no_due_date_total) > 0 ? (
                    <Row
                      label={t("home.command.dues.supplierNoDate")}
                      value={`${abbrev(dues.supplier.no_due_date_total).value}\u00A0${abbrev(dues.supplier.no_due_date_total).unit}`}
                    />
                  ) : null}
                  {num(dues.customer?.unscheduled_amount) > 0 ||
                  num(dues.supplier?.no_due_date_total) > 0
                    ? null
                    : (dues.supplier?.documents || []).slice(1, 2).map((doc) => (
                    <Row
                      key={doc.id}
                      badge={num(doc.days_overdue) > 0 ? t("home.command.dues.overdueDays", { n: formatCount(doc.days_overdue) }) : undefined}
                      badgeTone="bad"
                      label={doc.supplier_name}
                      sub={doc.due_date ? t("home.command.dues.due", { date: formatDay(doc.due_date, lang, timeZone) }) : doc.number}
                      value={`${abbrev(doc.balance).value}\u00A0${abbrev(doc.balance).unit}`}
                    />
                      ))}
                  {num(dues.customer?.unscheduled_amount) > 0 ||
                  num(dues.supplier?.no_due_date_total) > 0
                    ? null
                    : !(dues.supplier?.documents || [])[1]
                    ? (dues.customer?.items || []).slice(0, 1).map((item) => (
                        <Row
                          key={item.customer_id}
                          badge={item.overdue ? t("home.command.dues.overdue") : undefined}
                          badgeTone="bad"
                          label={item.customer_name}
                          sub={t("home.command.dues.due", { date: formatDay(item.due_date, lang, timeZone) })}
                          value={`${abbrev(item.remaining).value}\u00A0${abbrev(item.remaining).unit}`}
                        />
                      ))
                    : null}
                </span>
              </>
            )}
          </Card>
        ) : null}

        {incoming ? (
          <Card
            icon={Truck}
            title={t("home.command.incoming.title")}
            detail={t("home.command.incoming.detail")}
            problem={!firstDay && (delayedOrders.length > 0 || num(incoming.overdue_promise_orders) > 0)}
            onOpen={open("incoming")}
          >
            {firstDay ? (
              firstSteps(t, [
                ["home.command.first.registerSupply", "home.command.first.registerSupplySub"],
                ["home.command.first.addSupplier", "home.command.first.addSupplierSub"],
                ["home.command.first.connectChannel", null],
              ])
            ) : (incoming.orders || []).length ? (
              <>
                <span className="hp-basis">{t("home.command.incoming.basis")}</span>
                {num(incoming.overdue_promise_orders) > 0 ? (
                  <span className="hp-basis hp-basis-problem" data-testid="homepage-incoming-broken-promise">
                    {t("home.command.incoming.promiseBroken", { n: formatCount(incoming.overdue_promise_orders), pieces: formatCount(incoming.overdue_promise_pieces) })}
                  </span>
                ) : num(incoming.due_today_orders) > 0 ? (
                  <span className="hp-basis">{t("home.command.incoming.promiseToday", { n: formatCount(incoming.due_today_orders) })}</span>
                ) : num(incoming.no_promise_orders) > 0 ? (
                  <span className="hp-basis">{t("home.command.incoming.noPromise", { n: formatCount(incoming.no_promise_orders) })}</span>
                ) : null}
                <span className="hp-rows">
                    {incoming.orders.slice(0, 3).map((order) => {
                      const delayed = isDelayed(order, data.business_date);
                      return (
                        <Row
                          key={order.id}
                          badge={delayed ? t("home.command.incoming.delayed") : undefined}
                          badgeTone="bad"
                          label={[order.supplier_name, order.number].filter(Boolean).join(" • ")}
                          sub={`${order.expected_at ? `${t("home.command.incoming.expected", { date: formatDay(order.expected_at, lang, timeZone) })} • ` : ""}${t("home.command.incoming.received", { received: formatCount(order.received_pieces), pieces: formatCount(order.pieces) })}`}
                          value={t("home.command.sizes.onHand", { n: formatCount(order.pieces) })}
                        />
                      );
                    })}
                </span>
              </>
            ) : (
              emptyLine(t, "home.command.incoming.empty")
            )}
          </Card>
        ) : null}
      </section>

      <section className="hp-grid hp-row-3">
        {today.orders != null ? (
        <Card
          icon={MonitorSmartphone}
          title={t("home.command.channels.title")}
          detail={t("home.command.details")}
          onOpen={open("channels")}
        >
          {firstDay ? (
            firstSteps(t, [
              ["home.command.first.openCashier", "home.command.first.openCashierSub"],
              ["home.command.first.connectChannel", null],
            ])
          ) : channels.length ? (
            <>
              <span className="hp-value">
                <span className="num">{formatCount(today.orders)}</span>
                <span className="hp-unit">{t("home.command.channels.ordersToday")}</span>
              </span>
              <span className="hp-stack" aria-hidden="true">
                {channels.map((row, index) => (
                  <i
                    key={`${row.channel}-${index}`}
                    style={{
                      width: `${totalChannelOrders > 0 ? (num(row.orders) / totalChannelOrders) * 100 : 0}%`,
                    }}
                  />
                ))}
              </span>
              <span className="hp-legend">
                {channels.slice(0, 4).map((row, index) => (
                  <span key={`${row.channel}-${index}`}>
                    <span>{channelLabel(row.channel)}</span>
                    <b className="num">{formatCount(row.orders)}</b>
                  </span>
                ))}
              </span>
            </>
          ) : num(today.orders) > 0 ? (
            <>
              <span className="hp-value">
                <span className="num">{formatCount(today.orders)}</span>
                <span className="hp-unit">{t("home.command.channels.ordersToday")}</span>
              </span>
              <span className="hp-basis">{t("home.command.channels.ordersNoBreakdown")}</span>
            </>
          ) : (
            emptyLine(t, "home.command.channels.empty")
          )}
        </Card>
        ) : null}

        {showAssistant ? (
          <Card
            icon={Sparkles}
            title={t("home.command.assistant.title")}
            detail={t("home.command.details")}
            onOpen={open("assistant")}
          >
            {firstDay ? (
              <>
                <span className="hp-value">{t("home.command.assistant.firstValue")}</span>
                <span className="hp-basis">{t("home.command.assistant.firstBasis")}</span>
                {firstSteps(t, [
                  ["home.command.first.connectChannel", null],
                  ["home.command.first.reviewAssistant", null],
                ])}
              </>
            ) : usage?.totals ? (
              <>
                <span className="hp-value">
                  <span className="num">{abbrevMoney(usage.totals.cost, lang, "USD").value}</span>
                  <span className="hp-unit">{abbrevMoney(usage.totals.cost, lang, "USD").unit} {t("home.command.assistant.cost")}</span>
                </span>
                <span className="hp-basis">
                  {t("home.command.assistant.basis", { days: formatCount(usage.days) })}
                </span>
                <span className="hp-rows">
                  <Row
                    label={t("home.command.assistant.tokens")}
                    value={formatCount(tokensIn + tokensOut)}
                  />
                  {showTokenBreakdown ? (
                    <>
                      <Row
                        label={t("home.command.assistant.tokensIn")}
                        value={formatCount(tokensIn)}
                      />
                      <Row
                        label={t("home.command.assistant.tokensOut")}
                        value={formatCount(tokensOut)}
                      />
                    </>
                  ) : null}
                </span>
              </>
            ) : (
              emptyLine(t, usage?.error ? "home.command.assistant.error" : "home.command.assistant.loading")
            )}
          </Card>
        ) : null}

        <Card
          icon={Clock}
          title={t("home.command.timeline.title")}
          detail={t("home.command.timeline.detail")}
          onOpen={open("timeline")}
        >
          {firstDay ? (
            firstSteps(t, [
              ["home.command.first.welcome", "home.command.first.welcomeSub"],
              ["home.command.first.openShift", "home.command.first.openShiftSub"],
              ["home.command.first.registerSupply", "home.command.first.registerSupplySub"],
            ])
          ) : timeline.length ? (
            <>
              <span className="hp-basis">{t("home.command.timeline.basis")}</span>
              <span className="hp-rows">
                {timeline.slice(0, 3).map((event, index) => {
                  const kind = String(event.kind || "").toLowerCase();
                  return (
                    <Row
                      key={`${event.at}-${index}`}
                      time={formatTime(event.at, timeZone)}
                      dot={["refund", "return", "expense", "stock_out"].includes(kind) ? "bad" : "ok"}
                      label={kindLabel(event)}
                      sub={event.label || undefined}
                      value={event.amount != null ? `${abbrev(event.amount).value}\u00A0${abbrev(event.amount).unit}` : undefined}
                    />
                  );
                })}
              </span>
            </>
          ) : (
            emptyLine(t, "home.command.timeline.empty")
          )}
        </Card>
      </section>

      <Drawer
        drawer={drawerKey ? { key: drawerKey, ...drawers[drawerKey] } : null}
        closeLabel={t("home.command.close")}
        onClose={() => setDrawerKey(null)}
      />
    </div>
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

export default function Homepage() {
  const t = useT();
  const { lang } = useI18n();
  const [data, setData] = useState(() => peekCache(HOMEPAGE_PATH) || null);
  const [error, setError] = useState("");
  const [workspaceUnavailable, setWorkspaceUnavailable] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((current) => current + 1), []);

  // Assistant usage is billing-gated; without the grant the card is
  // absent and the request never fires (same rule as TokenIndicator).
  const [mayReadBilling, setMayReadBilling] = useState(false);
  useEffect(() => {
    let alive = true;
    loadSettingsAccess()
      .then((access) => alive && setMayReadBilling(access.permissions.has("billing:read")))
      .catch(() => alive && setMayReadBilling(false));
    return () => {
      alive = false;
    };
  }, []);
  const usage = useUsageSummary(mayReadBilling);
  const [ordersWork, setOrdersWork] = useState(null);
  useEffect(() => {
    let alive = true;
    apiCached("/orders/stages", attempt > 0 ? { ttlMs: 0 } : undefined)
      .then((payload) => alive && setOrdersWork(payload))
      .catch(() => alive && setOrdersWork(null));
    return () => { alive = false; };
  }, [attempt]);

  useEffect(() => {
    let alive = true;
    const cached = peekCache(HOMEPAGE_PATH);
    if (cached) setData(cached);
    setError("");
    setWorkspaceUnavailable(false);
    apiCached(HOMEPAGE_PATH, attempt > 0 ? { ttlMs: 0 } : undefined)
      .then((payload) => {
        if (!alive) return;
        setData(payload);
        setError("");
      })
      .catch((failure) => {
        if (!alive) return;
        if (isWorkspaceUnavailableError(failure)) {
          setWorkspaceUnavailable(true);
        } else if (!peekCache(HOMEPAGE_PATH)) {
          setError(failure?.message || "homepage");
        }
      });
    const unsubscribe = subscribeCache(HOMEPAGE_PATH, (payload) => alive && setData(payload));
    return () => {
      alive = false;
      unsubscribe();
    };
  }, [attempt]);

  // Live day: a sale on another till moves the figures without a reload.
  useEffect(() => {
    const refresh = () => {
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      apiCached(HOMEPAGE_PATH, { ttlMs: 0 }).catch(() => {});
    };
    const unsubscribe = subscribeRealtime(
      ["order.events", "pos_session.events", "message.events", "conversation.events"],
      refresh,
      { onReconnect: refresh },
    );
    document.addEventListener("visibilitychange", refresh);
    return () => {
      unsubscribe();
      document.removeEventListener("visibilitychange", refresh);
    };
  }, []);

  if (workspaceUnavailable) {
    return <WorkspaceUnavailableNotice onRetry={retry} />;
  }
  if (!data && !error) return <HomepageSkeleton />;
  if (!data) {
    return (
      <div dir={lang !== "en" ? "rtl" : "ltr"} className="hp" data-testid="homepage-error">
        <header className="hp-header">
          <h1>{t("home.command.title")}</h1>
        </header>
        <div className="hp-error" role="alert">
          <p>{t("home.command.loadError")}</p>
          <span className="hp-basis">{t("home.command.loadErrorHint")}</span>
          <button type="button" className="hp-btn hp-btn-primary" onClick={retry}>
            {t("home.command.retry")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <HomepageView
      data={data}
      usage={usage}
      showAssistant={mayReadBilling}
      onRetryUsage={usage?.retry}
      ordersWork={ordersWork}
    />
  );
}
