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

/** Empty-card workflow rows: what fills this card, from where, and
 *  the next real action — distributed over the card height instead
 *  of one centred line in a void (HAMED 2026-12-24). */
function emptySteps(t, emptyKey, keys) {
  return (
    <>
      <span className="hp-empty">{t(emptyKey)}</span>
      <span className="hp-rows">
        {keys.map(([label, sub]) => (
          <Row key={label} label={t(label)} sub={sub ? t(sub) : undefined} />
        ))}
      </span>
    </>
  );
}

/**
 * The shop command centre: today's money, the shift, hourly sales, sizes
 * on the move, near dues, incoming goods, channels, the assistant and
 * today's timeline — one dynamic summary, problems surfacing inside
 * their natural card. Sections the server withholds (null, by
 * permission) are absent and the grid reflows around them.
 */
export function HomepageView({ data, usage, showAssistant, onRetryUsage }) {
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
  const hourly = Array.isArray(today.hourly) ? today.hourly : [];
  const currentHour = hourInZone(data.as_of, timeZone);

  const openingFloat = shift
    ? addMoney((shift.sessions || []).map((session) => session.opening_float ?? "0"))
    : "0";
  const nearDues = dues
    ? addMoney([dues.supplier?.total ?? "0", dues.customer?.due_next_7_days ?? "0"])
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

  const drawers = useMemo(() => {
    const map = {};
    map.net = {
      title: t("home.command.hero.title"),
      basis: formatBusinessDate(data.as_of, lang, timeZone),
      facts: firstDay
        ? [{ label: t("home.command.hero.firstValue"), value: t("home.command.step.start") }]
        : [
            { label: t("home.command.hero.netExact"), value: money(today.net) },
            { label: t("home.command.hero.gross"), value: money(today.gross) },
            { label: t("home.command.hero.refunded"), value: money(today.refunded) },
            ...(today.exchange != null
              ? [{ label: t("home.command.hero.exchange"), value: money(today.exchange) }]
              : []),
            ...(today.expenses != null || shift?.cash_out != null
              ? [{ label: t("home.command.hero.expenses"), value: money(today.expenses ?? shift.cash_out) }]
              : []),
            { label: t("home.command.hero.orders"), value: formatCount(today.orders) },
            { label: t("home.command.hero.aov"), value: money(today.aov) },
            ...(today.previous_same_time_net != null
              ? [{ label: t("home.command.hero.previous"), value: money(today.previous_same_time_net) }]
              : []),
          ],
      links: [{ to: LINKS.sales, label: t("home.command.hero.goSales") }],
    };
    if (shift) {
      map.shift = {
        title: t("home.command.shift.title"),
        basis: t("home.command.shift.openCount"),
        facts: [
          { label: t("home.command.shift.openingFloat"), value: money(openingFloat) },
          { label: t("home.command.shift.cashIn"), value: money(shift.cash_in) },
          { label: t("home.command.shift.cashOut"), value: money(shift.cash_out) },
          ...(shift.sessions || []).flatMap((session) => [
            { label: t("home.command.shift.cashier"), value: session.cashier_name || "—" },
            { label: t("home.command.shift.register"), value: session.register_name || "—" },
            {
              label: t("home.command.shift.openedAt"),
              value: formatTime(session.opened_at, timeZone),
            },
            { label: t("home.command.shift.openingFloat"), value: money(session.opening_float) },
          ]),
        ],
        links: [{ to: LINKS.shifts, label: t("home.command.shift.go") }],
      };
    }
    map.chart = {
      title: t("home.command.chart.title"),
      basis: t("home.command.chart.basis", { time: formatTime(data.as_of, timeZone) }),
      facts: hourly.length
        ? [...hourly]
            .sort((a, b) => num(a.hour) - num(b.hour))
            .map((row) => ({
              label: hourLabel(row.hour, lang),
              value: `${money(row.net)} • ${formatCount(row.orders)}`,
            }))
        : [{ label: t("home.command.chart.title"), value: t("home.command.chart.empty") }],
      links: [{ to: LINKS.reports, label: t("home.command.chart.goReports") }],
    };
    if (sizes) {
      map.sizes = {
        title: t("home.command.sizes.title"),
        basis: t("home.command.sizes.basisCounts", { out: formatCount(sizes.out), low: formatCount(sizes.low) }),
        facts: (sizes.rows || []).length
          ? sizes.rows.map((row) => ({
              label: [row.product_name, row.size, row.color].filter(Boolean).join(" • "),
              value: `${t("home.command.sizes.onHand", { n: formatCount(row.on_hand) })} • ${t("home.command.sizes.sold7", { n: formatCount(row.sold_7d) })} • ${money(row.revenue_7d)}`,
            }))
          : [{ label: t("home.command.sizes.title"), value: t("home.command.sizes.empty") }],
        links: [{ to: LINKS.inventory, label: t("home.command.sizes.go") }],
      };
    }
    if (dues) {
      const facts = [];
      if (dues.supplier) {
        facts.push(
          { label: t("home.command.dues.supplierTotal"), value: money(dues.supplier.total) },
          { label: t("home.command.dues.supplierOverdue"), value: money(dues.supplier.overdue) },
          ...(dues.supplier.documents || []).map((doc) => ({
            label: [doc.supplier_name, doc.number].filter(Boolean).join(" • "),
            value: doc.due_date
              ? `${money(doc.balance)} • ${t("home.command.dues.due", { date: formatDay(doc.due_date, lang, timeZone) })}`
              : money(doc.balance),
          })),
        );
      }
      if (dues.customer) {
        facts.push(
          { label: t("home.command.dues.customerOwed"), value: money(dues.customer.total_owed) },
          { label: t("home.command.dues.customerOverdue"), value: money(dues.customer.overdue_amount) },
          { label: t("home.command.dues.customerNext7"), value: money(dues.customer.due_next_7_days) },
          ...(dues.customer.items || []).map((item) => ({
            label: item.customer_name || "",
            value: `${money(item.remaining)} • ${t("home.command.dues.due", { date: formatDay(item.due_date, lang, timeZone) })}`,
          })),
        );
      }
      map.dues = {
        title: t("home.command.dues.title"),
        basis: t("home.command.dues.basis"),
        facts: facts.length ? facts : [{ label: t("home.command.dues.title"), value: t("home.command.dues.empty") }],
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
        facts: (incoming.orders || []).length
          ? incoming.orders.flatMap((order) => [
              {
                label: [order.supplier_name, order.number].filter(Boolean).join(" • "),
                value: `${order.expected_at ? `${t("home.command.incoming.expected", { date: formatDay(order.expected_at, lang, timeZone) })} • ` : ""}${t("home.command.incoming.received", { received: formatCount(order.received_pieces), pieces: formatCount(order.pieces) })}`,
              },
              { label: t("home.command.incoming.orderTotal"), value: money(order.total) },
              ...(order.status ? [{ label: t("home.command.incoming.status"), value: String(order.status) }] : []),
            ])
          : [{ label: t("home.command.incoming.title"), value: t("home.command.incoming.empty") }],
        links: [{ to: LINKS.purchases, label: t("home.command.incoming.go") }],
      };
    }
    map.channels = {
      title: t("home.command.channels.title"),
      basis: t("home.command.channels.basis"),
      facts: channels.length
        ? channels.map((row) => ({
            label: channelLabel(row.channel),
            value: `${formatCount(row.orders)} • ${money(row.net)}`,
          }))
        : [{ label: t("home.command.channels.title"), value: t("home.command.channels.empty") }],
      links: [{ to: LINKS.sales, label: t("home.command.channels.go") }],
    };
    if (showAssistant) {
      map.assistant = {
        title: t("home.command.assistant.title"),
        basis: usage?.days ? t("home.command.assistant.basis", { days: formatCount(usage.days) }) : undefined,
        facts: usage?.totals
          ? [
              { label: t("home.command.assistant.cost"), value: exactMoney(usage.totals.cost, lang, "USD") },
              { label: t("home.command.assistant.tokensIn"), value: formatCount(usage.totals.tokens_in) },
              { label: t("home.command.assistant.tokensOut"), value: formatCount(usage.totals.tokens_out) },
            ]
          : [{ label: t("home.command.assistant.title"), value: usage?.error ? t("home.command.assistant.error") : t("home.command.assistant.loading") }],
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
      facts: timeline.length
        ? timeline.map((event) => ({
            label: `${formatTime(event.at, timeZone)} • ${kindLabel(event)}${event.label ? ` • ${event.label}` : ""}`,
            value: event.amount != null ? money(event.amount) : "—",
          }))
        : [{ label: t("home.command.timeline.title"), value: t("home.command.timeline.empty") }],
      links: [{ to: LINKS.activityLog, label: t("home.command.timeline.go") }],
    };
    return map;
    // channelLabel/kindLabel close over t; t identity tracks language.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, dues, firstDay, hourly, incoming, lang, money, onRetryUsage, openingFloat, shift, showAssistant, sizes, t, timeZone, timeline, today, usage, channels]);

  const open = (key) => () => setDrawerKey(key);
  const duesAbbrev = abbrev(nearDues);
  const shiftAbbrev = abbrev(shift?.cash_in ?? "0");
  const totalChannelOrders = channels.reduce((sum, row) => sum + num(row.orders), 0);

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
          <Link to={LINKS.purchases} className="hp-btn hp-btn-secondary">
            <Truck aria-hidden="true" />
            {t("home.command.registerSupply")}
          </Link>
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

      <section className={`hp-grid hp-row-hero ${shift ? "" : "is-single"}`}>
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
                  orders: formatCount(today.orders),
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
                  <span>{t("home.command.hero.exchange")}</span>
                  <b className="num">
                    {today.exchange != null
                      ? `${num(today.exchange) < 0 ? "−" : "+"}${abbrevNumber(Math.abs(num(today.exchange)), lang)}`
                      : "—"}
                  </b>
                </span>
                <span>
                  <span>{t("home.command.hero.expenses")}</span>
                  <b className="num">
                    {today.expenses != null || shift?.cash_out != null
                      ? `−${abbrevNumber(today.expenses ?? shift.cash_out, lang)}`
                      : "—"}
                  </b>
                </span>
              </span>
            </>
          )}
        </Card>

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
            ) : (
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
                        float: money(openingFloat),
                      })
                    : t("home.command.shift.basisCount", {
                        n: formatCount(shift.open_count),
                        float: money(openingFloat),
                      })}
                </span>
                <span className="hp-rows">
                  <Row
                    label={t("home.command.shift.openingFloat")}
                    value={`${abbrev(openingFloat).value}\u00A0${abbrev(openingFloat).unit}`}
                  />
                  <Row
                    label={t("home.command.shift.cashOut")}
                    value={`−${abbrev(shift.cash_out).value}\u00A0${abbrev(shift.cash_out).unit}`}
                  />
                </span>
              </>
            )}
          </Card>
        ) : null}
      </section>

      <Card
        icon={BarChart3}
        className="hp-chart-card"
        title={t("home.command.chart.title")}
        detail={t("home.command.details")}
        onOpen={open("chart")}
      >
        <>
            <HourlyChart
              hourly={hourly.length && !firstDay ? hourly : Array.from({ length: 24 }, (_, hour) => ({ hour, net: "0", gross: "0", refunded: "0", orders: 0 }))}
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
            ) : (
              <>
                <span className="hp-basis">{t("home.command.sizes.basis")}</span>
                {(sizes.rows || []).length ? (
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
                          sub={`${t("home.command.sizes.sold7", { n: formatCount(row.sold_7d) })}${num(row.incoming) > 0 ? ` • ${t("home.command.sizes.incoming", { n: formatCount(row.incoming) })}` : ""}`}
                          value={num(row.on_hand) === 0 ? "0" : t("home.command.sizes.onHand", { n: formatCount(row.on_hand) })}
                        />
                      );
                    })}
                  </span>
                ) : (
                  emptySteps(t, "home.command.sizes.empty", [["home.command.sizes.emptyCheck", "home.command.sizes.emptyCheckSub"], ["home.command.sizes.emptyReorder", "home.command.sizes.emptyReorderSub"], ["home.command.first.registerSupply", "home.command.first.registerSupplySub"]])
                )}
              </>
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
                  {num(dues.customer?.due_next_7_days) > 0 ? (
                    <Row
                      label={t("home.command.dues.customerWeek")}
                      value={`${abbrev(dues.customer.due_next_7_days).value}\u00A0${abbrev(dues.customer.due_next_7_days).unit}`}
                    />
                  ) : null}
                  {(dues.supplier?.documents || []).slice(1, 2).map((doc) => (
                    <Row
                      key={doc.id}
                      badge={num(doc.days_overdue) > 0 ? t("home.command.dues.overdueDays", { n: formatCount(doc.days_overdue) }) : undefined}
                      badgeTone="bad"
                      label={doc.supplier_name}
                      sub={doc.due_date ? t("home.command.dues.due", { date: formatDay(doc.due_date, lang, timeZone) }) : doc.number}
                      value={`${abbrev(doc.balance).value}\u00A0${abbrev(doc.balance).unit}`}
                    />
                  ))}
                  {!(dues.supplier?.documents || [])[1]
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
                  {!(dues.supplier?.documents || []).length && !(dues.customer?.items || []).length ? (
                    emptySteps(t, "home.command.dues.empty", [["home.command.dues.emptySupplier", "home.command.dues.emptySupplierSub"], ["home.command.dues.emptyCustomer", "home.command.dues.emptyCustomerSub"]])
                  ) : null}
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
            problem={!firstDay && delayedOrders.length > 0}
            onOpen={open("incoming")}
          >
            {firstDay ? (
              firstSteps(t, [
                ["home.command.first.registerSupply", "home.command.first.registerSupplySub"],
                ["home.command.first.addSupplier", "home.command.first.addSupplierSub"],
                ["home.command.first.connectChannel", null],
              ])
            ) : (
              <>
                <span className="hp-basis">{t("home.command.incoming.basis")}</span>
                {(incoming.orders || []).length ? (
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
                ) : (
                  emptySteps(t, "home.command.incoming.empty", [["home.command.incoming.emptyRegister", "home.command.incoming.emptyRegisterSub"], ["home.command.incoming.emptyReceive", "home.command.incoming.emptyReceiveSub"], ["home.command.first.addSupplier", "home.command.first.addSupplierSub"]])
                )}
              </>
            )}
          </Card>
        ) : null}
      </section>

      <section className="hp-grid hp-row-3">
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
          ) : (
            emptySteps(t, "home.command.channels.empty", [["home.command.channels.emptyCashier", "home.command.channels.emptyCashierSub"], ["home.command.channels.emptyOnline", "home.command.channels.emptyOnlineSub"]])
          )}
        </Card>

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
                    value={formatCount(num(usage.totals.tokens_in) + num(usage.totals.tokens_out))}
                  />
                  <Row
                    label={t("home.command.assistant.tokensIn")}
                    value={formatCount(usage.totals.tokens_in)}
                  />
                </span>
              </>
            ) : (
emptySteps(t, usage?.error ? "home.command.assistant.error" : "home.command.assistant.loading", [["home.command.assistant.emptyCost", "home.command.assistant.emptyCostSub"], ["home.command.assistant.emptyReview", "home.command.assistant.emptyReviewSub"]])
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
            emptySteps(t, "home.command.timeline.empty", [["home.command.timeline.emptySale", "home.command.timeline.emptySaleSub"], ["home.command.timeline.emptyStock", "home.command.timeline.emptyStockSub"], ["home.command.first.openShift", "home.command.first.openShiftSub"]])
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
    />
  );
}
