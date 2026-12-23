import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Banknote,
  CheckCircle2,
  ClipboardList,
  Loader2,
  PackageCheck,
  RefreshCw,
  Search,
  Truck,
  X,
} from "lucide-react";
import { Badge, Skeleton } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { formatCurrency } from "@/lib/dashboardData";
import { formatListTime } from "@/lib/dates";
import { useI18n } from "@/lib/i18n";
import {
  ACTION_LABELS,
  CHANNEL_LABELS,
  NEXT_SHIPMENT_STATUS,
  ORDER_TABS,
  PAYMENT_METHOD_LABELS,
  PAYMENT_STATUS_LABELS,
  SHIPMENT_STATUS_LABELS,
  STATUS_LABELS,
  cappedAmount,
  centsMoney,
  isCounterSale,
  mayWriteOrders,
  moneyCents,
  needsCodAction,
  nextAction,
} from "@/lib/ordersAction";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { cn } from "@/lib/utils";

/**
 * «الطلبات — يحتاج إجراء»: the apparel order work queue.
 *
 * One independent page for the orders the cashier's sales log does not
 * work: confirm, prepare, record a manual shipment, follow delivery,
 * and record manual COD collection/settlement. Every fact and every
 * mutation is the orders API's (status machine, atomic reservation,
 * capped manual payments, manual shipments, COD ledger) — this page
 * invents no state of its own, and a mutation is only reported done
 * after the server answers and the row is re-read.
 *
 * Apparel only in this rollout: the sidebar entry exists for apparel
 * shops, and a known non-apparel workspace gets an honest notice here
 * instead of a queue its vertical does not use. An unknown vertical is
 * not denial — the server's workspace gate decides.
 */

const PAGE_LIMIT = 50;

function label(pair, isAr) {
  return pair ? (isAr ? pair[0] : pair[1]) : "—";
}

function statusTone(status) {
  if (status === "pending" || status === "processing") return "warning";
  if (status === "shipped" || status === "confirmed") return "primary";
  if (status === "delivered" || status === "completed") return "success";
  if (status === "cancelled" || status === "returned" || status === "refunded") {
    return "destructive";
  }
  return "muted";
}

export default function Orders() {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { activeApp } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const tabId = ORDER_TABS.some((tab) => tab.id === searchParams.get("tab"))
    ? searchParams.get("tab")
    : "action";
  const tab = ORDER_TABS.find((entry) => entry.id === tabId);
  const selectedId = searchParams.get("order");

  const [query, setQuery] = useState(searchParams.get("q") || "");
  const [debouncedQuery, setDebouncedQuery] = useState(query.trim());
  const [orders, setOrders] = useState(null);
  const [nextCursor, setNextCursor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [listError, setListError] = useState(null);
  const [reloadTick, setReloadTick] = useState(0);

  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [access, setAccess] = useState(null);
  const detailRef = useRef(null);

  const canWrite = mayWriteOrders(access);
  const knownNonApparel =
    activeApp?.vertical && activeApp.vertical !== "apparel";

  useEffect(() => {
    let live = true;
    loadSettingsAccess()
      .then((answer) => live && setAccess(answer))
      .catch(() => live && setAccess({ unknown: true }));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedQuery(query.trim()), 300);
    return () => window.clearTimeout(id);
  }, [query]);

  const listPath = useCallback(
    (cursor) => {
      const params = new URLSearchParams({
        status: tab.statuses.join(","),
        sort: tab.id === "all" ? "newest" : "oldest",
        limit: String(PAGE_LIMIT),
      });
      // Work tabs leave counter sales out server-side; "all" keeps them.
      if (tab.excludeChannels?.length) {
        params.set("exclude_channel", tab.excludeChannels.join(","));
      }
      if (debouncedQuery) params.set("number", debouncedQuery);
      if (cursor) params.set("cursor", cursor);
      return `/orders?${params.toString()}`;
    },
    [tab, debouncedQuery],
  );

  useEffect(() => {
    if (knownNonApparel) return undefined;
    let live = true;
    setLoading(true);
    setListError(null);
    api(listPath(null))
      .then((response) => {
        if (!live) return;
        setOrders(response?.items || []);
        setNextCursor(response?.next_cursor || null);
      })
      .catch((error) => {
        if (!live) return;
        setOrders([]);
        setListError(
          error?.message ||
            (isAr ? "تعذر تحميل قائمة الطلبات." : "Could not load the orders list."),
        );
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [knownNonApparel, listPath, reloadTick, isAr]);

  const loadDetail = useCallback(
    async (orderId) => {
      const [order, payments, shipments, history] = await Promise.all([
        api(`/orders/${orderId}`),
        api(`/orders/${orderId}/payments`),
        api(`/orders/${orderId}/shipments`),
        api(`/orders/${orderId}/status-history`),
      ]);
      return { order, payments: payments || [], shipments: shipments || [], history: history || [] };
    },
    [],
  );

  useEffect(() => {
    if (!selectedId || knownNonApparel) {
      setDetail(null);
      return undefined;
    }
    let live = true;
    setDetailLoading(true);
    setDetailError(null);
    loadDetail(selectedId)
      .then((answer) => live && setDetail(answer))
      .catch((error) => {
        if (!live) return;
        setDetail(null);
        setDetailError(
          error?.message ||
            (isAr ? "تعذر تحميل تفاصيل الطلب." : "Could not load the order details."),
        );
      })
      .finally(() => live && setDetailLoading(false));
    return () => {
      live = false;
    };
  }, [selectedId, knownNonApparel, loadDetail, isAr]);

  const visibleOrders = useMemo(() => {
    const rows = orders || [];
    if (tab.codOnly) return rows.filter(needsCodAction);
    // A completed, fully settled order is in the fetched statuses only
    // because its unsettled siblings are; it needs no action itself.
    if (tab.actionOnly) return rows.filter((order) => nextAction(order) !== "none");
    return rows;
  }, [orders, tab]);

  const codAwaitingCents = useMemo(
    () =>
      (orders || []).reduce(
        (sum, order) => sum + moneyCents(order.cod_awaiting_settlement),
        0,
      ),
    [orders],
  );

  function updateParams(patch) {
    const next = new URLSearchParams(searchParams);
    Object.entries(patch).forEach(([key, value]) => {
      if (value) next.set(key, value);
      else next.delete(key);
    });
    setSearchParams(next, { replace: true });
  }

  function selectOrder(orderId) {
    setActionError(null);
    setNotice(null);
    updateParams({ order: orderId });
    window.setTimeout(
      () => detailRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }),
      50,
    );
  }

  async function loadMore() {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    try {
      const response = await api(listPath(nextCursor));
      setOrders((previous) => [...(previous || []), ...(response?.items || [])]);
      setNextCursor(response?.next_cursor || null);
    } catch (error) {
      setListError(
        error?.message ||
          (isAr ? "تعذر تحميل المزيد من الطلبات." : "Could not load more orders."),
      );
    } finally {
      setLoadingMore(false);
    }
  }

  /** Run one server mutation, then re-read list + detail from the server. */
  async function act(key, run, successAr, successEn) {
    if (busy) return;
    setBusy(key);
    setActionError(null);
    setNotice(null);
    try {
      await run();
      if (selectedId) setDetail(await loadDetail(selectedId));
      setReloadTick((tick) => tick + 1);
      setNotice(isAr ? successAr : successEn);
    } catch (error) {
      setActionError(
        error?.message ||
          (isAr ? "تعذر تنفيذ الإجراء. لم يتغير شيء." : "The action failed. Nothing changed."),
      );
      // A conflict usually means someone else moved the order first:
      // re-read so the buttons describe the order as it now is.
      if (selectedId) {
        try {
          setDetail(await loadDetail(selectedId));
        } catch {
          /* the original error already says what happened */
        }
      }
    } finally {
      setBusy(null);
    }
  }

  if (knownNonApparel) {
    return (
      <div className="flex w-full flex-col gap-4 animate-fade-in">
        <div className="w-full rounded-3xl border border-border bg-card p-6 shadow-card">
          <h1 className="font-display text-[24px] font-semibold">
            {isAr ? "الطلبات" : "Orders"}
          </h1>
          <p className="mt-2 max-w-2xl text-[14px] leading-7 text-muted-foreground">
            {isAr
              ? "صفحة متابعة الطلبات وتجهيزها وشحنها متاحة حاليًا لتطبيق الملابس. مبيعات متجرك ما تزال في سجل مبيعات الكاشير."
              : "The order follow-up, preparation and shipping page is currently available for the apparel app. Your shop's sales remain in the cashier sales log."}
          </p>
          <Link
            to="/cashier/sales"
            className="mt-4 inline-flex h-10 items-center rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90"
          >
            {isAr ? "فتح سجل المبيعات" : "Open the sales log"}
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="flex w-full flex-col gap-4 animate-fade-in">
      {/* Full-width page banner: what this page is, and the two numbers
          that decide the day — orders waiting, COD cash with couriers. */}
      <header className="w-full overflow-hidden rounded-3xl border border-border bg-gradient-to-l from-primary/15 via-card to-card p-5 shadow-card sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="flex items-center gap-3 font-display text-[26px] font-semibold tracking-tight">
              <ClipboardList className="h-7 w-7 shrink-0 text-primary" aria-hidden="true" />
              {isAr ? "الطلبات — يحتاج إجراء" : "Orders — needs action"}
            </h1>
            <p className="mt-1.5 max-w-2xl text-[13.5px] leading-6 text-muted-foreground">
              {isAr
                ? "طابور عمل طلبات الملابس من التأكيد والتجهيز إلى الشحنة اليدوية وتحصيل الدفع عند الاستلام وتسويته. الأقدم أولًا، وكل إجراء يُسجَّل على الخادم قبل أن يظهر هنا."
                : "The apparel order work queue, from confirmation and preparation to manual shipment and COD collection and settlement. Oldest first; every action is recorded on the server before it shows here."}
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap gap-3">
            <div className="rounded-2xl border border-border bg-card px-4 py-3">
              <div className="text-[11.5px] font-medium text-muted-foreground">
                {isAr ? "المعروض في هذا التبويب" : "Shown in this tab"}
              </div>
              <div className="mt-0.5 font-display text-[22px] font-semibold tabular-nums">
                {orders === null ? "—" : visibleOrders.length}
                {nextCursor ? "+" : ""}
              </div>
            </div>
            <div className="rounded-2xl border border-border bg-card px-4 py-3">
              <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-muted-foreground">
                <Banknote className="h-3.5 w-3.5" aria-hidden="true" />
                {isAr ? "نقد محصّل بانتظار التسوية" : "Collected cash awaiting settlement"}
              </div>
              <div className="mt-0.5 font-display text-[22px] font-semibold tabular-nums">
                {formatCurrency(Number(centsMoney(codAwaitingCents)))}
              </div>
            </div>
          </div>
        </div>
      </header>

      {/* Tabs + search */}
      <div className="rounded-2xl border border-border bg-card p-4 shadow-card">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap gap-2" role="tablist" aria-label={isAr ? "تبويبات الطلبات" : "Order tabs"}>
            {ORDER_TABS.map((entry) => (
              <button
                key={entry.id}
                type="button"
                role="tab"
                aria-selected={entry.id === tabId}
                data-testid={`orders-tab-${entry.id}`}
                onClick={() => updateParams({ tab: entry.id === "action" ? null : entry.id })}
                className={cn(
                  "min-h-10 rounded-xl px-3.5 text-[13px] font-medium transition-colors",
                  entry.id === tabId
                    ? "bg-primary font-semibold text-primary-foreground"
                    : "border border-border bg-surface text-muted-foreground hover:text-foreground",
                )}
              >
                {isAr ? entry.labelAr : entry.labelEn}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-2">
            <div className="relative min-w-0 flex-1 lg:w-72 lg:flex-none">
              <Search className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                aria-label={isAr ? "البحث برقم الطلب" : "Search by order number"}
                placeholder={isAr ? "ابحث برقم الطلب…" : "Search by order number…"}
                className="h-10 w-full rounded-xl border border-border bg-surface ps-9 pe-9 text-[13px] placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label={isAr ? "مسح البحث" : "Clear search"}
                  className="absolute end-1.5 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-black/5"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={() => setReloadTick((tick) => tick + 1)}
              aria-label={isAr ? "تحديث القائمة" : "Refresh the list"}
              className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-border bg-surface text-muted-foreground hover:text-foreground"
            >
              <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
            </button>
          </div>
        </div>
        {tab.codOnly && (
          <p className="mt-3 text-[12px] leading-5 text-muted-foreground">
            {isAr
              ? "يظهر هنا كل طلب مشحون أو مسلّم ما يزال له مبلغ للتحصيل من العميل، أو نقد محصّل لم يُسوَّ إلى المتجر بعد."
              : "Every shipped or delivered order that still has an amount to collect from the customer, or collected cash not yet settled to the shop."}
          </p>
        )}
      </div>

      {listError && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
          <span>{listError}</span>
          <button type="button" onClick={() => setReloadTick((tick) => tick + 1)} className="shrink-0 font-semibold underline">
            {isAr ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      )}

      <div className="grid w-full items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(380px,460px)]">
        {/* Queue */}
        <section className="min-w-0 rounded-2xl border border-border bg-card shadow-card" aria-label={isAr ? "قائمة الطلبات" : "Orders list"}>
          {orders === null || (loading && orders.length === 0) ? (
            <div className="space-y-3 p-4" aria-busy="true">
              {[0, 1, 2, 3].map((row) => (
                <Skeleton key={row} className="h-[76px] w-full" />
              ))}
            </div>
          ) : visibleOrders.length === 0 ? (
            <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
              <PackageCheck className="h-10 w-10 text-success" aria-hidden="true" />
              <p className="font-display text-[16px] font-semibold">
                {debouncedQuery
                  ? isAr
                    ? "لا طلب بهذا الرقم في هذا التبويب"
                    : "No order with that number in this tab"
                  : isAr
                    ? "لا طلبات تحتاج إجراء هنا"
                    : "Nothing needs action here"}
              </p>
              <p className="max-w-md text-[13px] leading-6 text-muted-foreground">
                {isAr
                  ? "عندما يصل طلب جديد أو يتقدم طلب إلى هذه المرحلة سيظهر هنا، الأقدم أولًا."
                  : "When a new order arrives or an order reaches this stage it will appear here, oldest first."}
              </p>
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {visibleOrders.map((order) => {
                const action = nextAction(order);
                const selected = order.id === selectedId;
                return (
                  <li key={order.id}>
                    <button
                      type="button"
                      onClick={() => selectOrder(order.id)}
                      aria-current={selected ? "true" : undefined}
                      data-testid={`order-row-${order.number}`}
                      className={cn(
                        "flex w-full flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3.5 text-start transition-colors hover:bg-surface/70",
                        selected && "bg-primary/5",
                      )}
                    >
                      <span className="min-w-[120px]">
                        <span className="block font-display text-[15px] font-semibold tabular-nums" dir="ltr">
                          {order.number}
                        </span>
                        <span className="block text-[12px] text-muted-foreground">
                          {formatListTime(order.created_at, lang)}
                        </span>
                      </span>
                      <Badge tone={statusTone(order.status)}>
                        {label(STATUS_LABELS[order.status], isAr)}
                      </Badge>
                      {isCounterSale(order) && (
                        <Badge tone="muted">{label(CHANNEL_LABELS.pos, isAr)}</Badge>
                      )}
                      <span className="min-w-[110px]">
                        <span className="block text-[14px] font-bold tabular-nums">
                          {formatCurrency(Number(order.grand_total), false, order.currency)}
                        </span>
                        <span className="block text-[12px] text-muted-foreground tabular-nums">
                          {moneyCents(order.remaining) > 0
                            ? `${isAr ? "المتبقي" : "Remaining"} ${formatCurrency(Number(order.remaining), false, order.currency)}`
                            : isAr
                              ? "مدفوع بالكامل"
                              : "Paid in full"}
                        </span>
                      </span>
                      {moneyCents(order.cod_awaiting_settlement) > 0 && (
                        <Badge tone="warning">
                          {isAr ? "بانتظار تسوية" : "Awaiting settlement"}{" "}
                          {formatCurrency(Number(order.cod_awaiting_settlement), false, order.currency)}
                        </Badge>
                      )}
                      <span className="ms-auto inline-flex items-center gap-1.5 text-[12.5px] font-semibold text-primary">
                        {action === "ship" && <Truck className="h-4 w-4" aria-hidden="true" />}
                        {(action === "collect_cod" || action === "settle_cod") && (
                          <Banknote className="h-4 w-4" aria-hidden="true" />
                        )}
                        {label(ACTION_LABELS[action], isAr)}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {nextCursor && (
            <div className="border-t border-border p-4">
              <button
                type="button"
                onClick={loadMore}
                disabled={loadingMore}
                className="inline-flex h-10 items-center gap-2 rounded-xl border border-border bg-surface px-4 text-[13px] font-semibold disabled:opacity-60"
              >
                {loadingMore && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {isAr ? "تحميل المزيد" : "Load more"}
              </button>
            </div>
          )}
        </section>

        {/* Detail + actions */}
        <section
          ref={detailRef}
          className="min-w-0 scroll-mt-4 rounded-2xl border border-border bg-card shadow-card xl:sticky xl:top-4"
          aria-label={isAr ? "تفاصيل الطلب" : "Order details"}
        >
          {!selectedId ? (
            <div className="px-6 py-14 text-center">
              <ClipboardList className="mx-auto h-10 w-10 text-muted-foreground" aria-hidden="true" />
              <p className="mt-3 font-display text-[16px] font-semibold">
                {isAr ? "اختر طلبًا من القائمة" : "Choose an order from the list"}
              </p>
              <p className="mx-auto mt-1 max-w-sm text-[13px] leading-6 text-muted-foreground">
                {isAr
                  ? "ستظهر هنا بنود الطلب وسجل الدفع والشحنات، مع الإجراء التالي المطلوب فقط."
                  : "Its items, payment ledger and shipments will appear here, with only the next action it needs."}
              </p>
            </div>
          ) : detailLoading && !detail ? (
            <div className="space-y-3 p-5" aria-busy="true">
              <Skeleton className="h-8 w-40" />
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-24 w-full" />
            </div>
          ) : detailError ? (
            <div role="alert" className="m-5 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
              {detailError}
            </div>
          ) : detail ? (
            <OrderDetail
              detail={detail}
              isAr={isAr}
              lang={lang}
              canWrite={canWrite}
              busy={busy}
              actionError={actionError}
              notice={notice}
              act={act}
              onClose={() => updateParams({ order: null })}
            />
          ) : null}
        </section>
      </div>
    </div>
  );
}

function OrderDetail({ detail, isAr, lang, canWrite, busy, actionError, notice, act, onClose }) {
  const { order, payments, shipments, history } = detail;
  const remainingCents = moneyCents(
    centsMoney(moneyCents(order.grand_total) - moneyCents(order.net_collected)),
  );
  const collectableCents = Math.max(remainingCents, 0);
  const awaitingPayments = payments.filter(
    (payment) => payment.method === "cod" && payment.status === "authorized",
  );
  const latestShipment = shipments[shipments.length - 1] || null;
  const nextShipment = latestShipment ? NEXT_SHIPMENT_STATUS[latestShipment.status] : null;

  const [carrier, setCarrier] = useState("");
  const [tracking, setTracking] = useState("");
  const [shipNote, setShipNote] = useState("");
  const [codAmount, setCodAmount] = useState("");
  const [codRef, setCodRef] = useState("");
  const [settleAmounts, setSettleAmounts] = useState({});
  const [settleRef, setSettleRef] = useState("");
  const [payMethod, setPayMethod] = useState("cash");
  const [payAmount, setPayAmount] = useState("");
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [formError, setFormError] = useState(null);

  useEffect(() => {
    setCodAmount(collectableCents > 0 ? centsMoney(collectableCents) : "");
    setPayAmount(collectableCents > 0 ? centsMoney(collectableCents) : "");
    setSettleAmounts(
      Object.fromEntries(awaitingPayments.map((payment) => [payment.id, payment.amount])),
    );
    setConfirmingCancel(false);
    setFormError(null);
    // Reset the forms whenever the server's picture of the order changes.
  }, [order.id, order.version, order.status, payments.length]);

  const money = (value) => formatCurrency(Number(value), false, order.currency);
  const amountError = isAr
    ? "أدخل مبلغًا صحيحًا أكبر من صفر ولا يتجاوز الحد المسموح لهذا الطلب."
    : "Enter a valid amount above zero and no more than this order allows.";

  function changeStatus(status, successAr, successEn) {
    return act(
      `status-${status}`,
      () =>
        api(`/orders/${order.id}/status`, {
          method: "POST",
          body: { status },
          headers: { "If-Match": `"${order.version}"` },
        }),
      successAr,
      successEn,
    );
  }

  const inputClass =
    "h-10 w-full rounded-xl border border-border bg-surface px-3 text-[13px] placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60";
  const primaryBtn =
    "inline-flex min-h-10 items-center justify-center gap-2 rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-60";
  const ghostBtn =
    "inline-flex min-h-10 items-center justify-center gap-2 rounded-xl border border-border bg-surface px-4 text-[13px] font-semibold disabled:opacity-60";

  return (
    <div className="p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-display text-[20px] font-semibold tabular-nums" dir="ltr">
            {order.number}
          </h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <Badge tone={statusTone(order.status)}>{label(STATUS_LABELS[order.status], isAr)}</Badge>
            <span className="text-[13px] font-bold tabular-nums">{money(order.grand_total)}</span>
            <span className="text-[12px] text-muted-foreground tabular-nums">
              {/* net_collected is the settled side, authorized COD
                  included — calling it "received" would claim courier
                  cash already sits in the shop. */}
              {isAr ? "المسجل على الطلب" : "Recorded on order"} {money(order.net_collected)}
              {collectableCents > 0 &&
                ` · ${isAr ? "المتبقي للتحصيل" : "Still to collect"} ${money(centsMoney(collectableCents))}`}
            </span>
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={isAr ? "إغلاق التفاصيل" : "Close details"}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-border text-muted-foreground hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {notice && (
        <p role="status" className="mt-4 flex items-center gap-2 rounded-xl border border-success/30 bg-success/10 px-4 py-3 text-[13px] font-medium text-success">
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          {notice}
        </p>
      )}
      {(actionError || formError) && (
        <p role="alert" className="mt-4 rounded-xl border border-destructive/30 bg-destructive/10 px-4 py-3 text-[13px] text-destructive">
          {actionError || formError}
        </p>
      )}
      {!canWrite && !isCounterSale(order) && (
        <p className="mt-4 rounded-xl border border-border bg-surface px-4 py-3 text-[13px] text-muted-foreground">
          {isAr
            ? "حسابك يستطيع قراءة الطلبات دون تنفيذ إجراءات عليها. اطلب صلاحية كتابة الطلبات من مالك المتجر."
            : "Your account can read orders but not act on them. Ask the shop owner for the orders write permission."}
        </p>
      )}

      {/* Items */}
      <h3 className="mt-6 font-display text-[15px] font-semibold">{isAr ? "بنود الطلب" : "Items"}</h3>
      <ul className="mt-2 divide-y divide-border rounded-xl border border-border">
        {(order.items || []).map((item) => (
          <li key={item.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-[13px]">
            <span className="min-w-0">
              <span className="block truncate font-medium">{item.title}</span>
              <span className="block text-[12px] text-muted-foreground tabular-nums" dir="ltr">
                {item.sku || "—"} × {item.quantity}
              </span>
            </span>
            <span className="shrink-0 font-semibold tabular-nums">{money(item.total)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[12.5px] leading-6 text-muted-foreground">
        <span className="font-semibold text-foreground">{isAr ? "عنوان الشحن: " : "Shipping address: "}</span>
        {order.shipping_address
          ? Object.values(order.shipping_address)
              .filter((value) => typeof value === "string" || typeof value === "number")
              .join("، ")
          : isAr
            ? "لا يظهر هنا — إما غير مسجل، أو محجوب عن حسابك دون صلاحية قراءة البيانات الشخصية."
            : "Not shown — either not recorded, or withheld from your account without the personal-data read permission."}
        {order.shipping_method && (
          <>
            {" · "}
            <span className="font-semibold text-foreground">{isAr ? "طريقة الشحن: " : "Method: "}</span>
            {order.shipping_method}
          </>
        )}
      </p>

      {/* A counter sale opened from search or the "all" tab: it is done,
          and its money lives in the cashier. Offering prepare/ship/COD
          actions here is how it polluted the queue in the first place. */}
      {isCounterSale(order) && (
        <div className="mt-6 rounded-2xl border border-border bg-surface/50 p-4">
          <p className="text-[13px] leading-6 text-muted-foreground">
            {isAr
              ? "هذه بيعة كاشير اكتملت عند الكاونتر وسُلّمت بضاعتها للعميل، فلا تحتاج تجهيزًا ولا شحنًا ولا تحصيلًا من هنا. إدارتها وإرجاعها من سجل مبيعات الكاشير."
              : "This is a cashier sale completed at the counter and handed to the customer, so it needs no preparation, shipping or collection here. Manage or return it from the cashier sales log."}
          </p>
          <Link
            to="/cashier/sales"
            className="mt-3 inline-flex h-10 items-center rounded-xl bg-primary px-4 text-[13px] font-semibold text-primary-foreground hover:opacity-90"
          >
            {isAr ? "فتح سجل المبيعات" : "Open the sales log"}
          </Link>
        </div>
      )}

      {/* Lifecycle actions */}
      {canWrite && !isCounterSale(order) && (
        <div className="mt-6 space-y-4">
          {order.status === "pending" && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => changeStatus("confirmed", "تم تأكيد الطلب.", "Order confirmed.")}
              className={primaryBtn}
            >
              {busy === "status-confirmed" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              {isAr ? "تأكيد الطلب" : "Confirm order"}
            </button>
          )}
          {order.status === "confirmed" && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => changeStatus("processing", "بدأ تجهيز الطلب.", "Preparation started.")}
              className={primaryBtn}
            >
              {busy === "status-processing" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              {isAr ? "بدء التجهيز" : "Start preparing"}
            </button>
          )}
          {order.status === "delivered" && awaitingPayments.length === 0 && collectableCents === 0 && (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() => changeStatus("completed", "اكتمل الطلب.", "Order completed.")}
              className={primaryBtn}
            >
              {busy === "status-completed" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
              {isAr ? "إتمام الطلب" : "Complete order"}
            </button>
          )}
          {(order.status === "pending" || order.status === "confirmed") &&
            (confirmingCancel ? (
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-destructive/30 bg-destructive/5 p-3">
                <span className="text-[13px] font-medium">
                  {isAr
                    ? "إلغاء الطلب يحرر المخزون المحجوز له. هل أنت متأكد؟"
                    : "Cancelling releases the stock reserved for this order. Are you sure?"}
                </span>
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={() =>
                    act(
                      "cancel",
                      () => api(`/orders/${order.id}/cancel`, { method: "POST" }),
                      "تم إلغاء الطلب وتحرير المخزون المحجوز.",
                      "Order cancelled and reserved stock released.",
                    )
                  }
                  className="inline-flex min-h-9 items-center rounded-lg bg-destructive px-3.5 text-[13px] font-semibold text-destructive-foreground disabled:opacity-60"
                >
                  {isAr ? "نعم، إلغاء الطلب" : "Yes, cancel it"}
                </button>
                <button type="button" onClick={() => setConfirmingCancel(false)} className={ghostBtn}>
                  {isAr ? "تراجع" : "Keep order"}
                </button>
              </div>
            ) : (
              <button type="button" onClick={() => setConfirmingCancel(true)} className={ghostBtn}>
                {isAr ? "إلغاء الطلب" : "Cancel order"}
              </button>
            ))}

          {/* Manual shipment */}
          {order.status === "processing" && (
            <form
              className="space-y-3 rounded-2xl border border-border bg-surface/50 p-4"
              onSubmit={(event) => {
                event.preventDefault();
                act(
                  "shipment",
                  () =>
                    api(`/orders/${order.id}/shipments`, {
                      method: "POST",
                      body: {
                        carrier: carrier.trim() || null,
                        tracking_number: tracking.trim() || null,
                        note: shipNote.trim() || null,
                      },
                    }),
                  "تم تسجيل الشحنة اليدوية وانتقل الطلب إلى تم الشحن.",
                  "Manual shipment recorded; the order is now shipped.",
                );
              }}
            >
              <h3 className="flex items-center gap-2 font-display text-[15px] font-semibold">
                <Truck className="h-4 w-4 text-primary" aria-hidden="true" />
                {isAr ? "تسجيل شحنة يدوية" : "Record a manual shipment"}
              </h3>
              <p className="text-[12.5px] leading-6 text-muted-foreground">
                {isAr
                  ? "سلّم الطرد لشركة الشحن أو المندوب الذي تتعامل معه، ثم سجّل بياناته هنا. لا توجد شركة شحن خارجية مرتبطة تلقائيًا."
                  : "Hand the parcel to the courier you work with, then record its details here. No external carrier is connected automatically."}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "شركة الشحن أو المندوب" : "Carrier or courier"}
                  <input value={carrier} onChange={(e) => setCarrier(e.target.value)} maxLength={63} className={cn(inputClass, "mt-1.5")} placeholder={isAr ? "مثال: مندوب المتجر" : "e.g. Shop courier"} />
                </label>
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "رقم التتبع أو البوليصة" : "Tracking / waybill number"}
                  <input value={tracking} onChange={(e) => setTracking(e.target.value)} maxLength={127} dir="ltr" className={cn(inputClass, "mt-1.5 text-start")} />
                </label>
              </div>
              <label className="block text-[12.5px] font-medium">
                {isAr ? "ملاحظة (اختيارية)" : "Note (optional)"}
                <input value={shipNote} onChange={(e) => setShipNote(e.target.value)} maxLength={512} className={cn(inputClass, "mt-1.5")} />
              </label>
              <button type="submit" disabled={Boolean(busy)} className={primaryBtn}>
                {busy === "shipment" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {isAr ? "تسجيل الشحنة" : "Record shipment"}
              </button>
            </form>
          )}

          {/* Shipment progression */}
          {order.status === "shipped" && latestShipment && nextShipment && (
            <div className="rounded-2xl border border-border bg-surface/50 p-4">
              <h3 className="flex items-center gap-2 font-display text-[15px] font-semibold">
                <Truck className="h-4 w-4 text-primary" aria-hidden="true" />
                {isAr ? "حالة الشحنة" : "Shipment status"}
              </h3>
              <p className="mt-1.5 text-[13px] text-muted-foreground">
                {label(SHIPMENT_STATUS_LABELS[latestShipment.status], isAr)}
                {latestShipment.carrier && ` · ${latestShipment.carrier}`}
                {latestShipment.tracking_number && (
                  <>
                    {" · "}
                    <span dir="ltr" className="tabular-nums">{latestShipment.tracking_number}</span>
                  </>
                )}
              </p>
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() =>
                  act(
                    "shipment-status",
                    () =>
                      api(`/shipments/${latestShipment.id}/status`, {
                        method: "POST",
                        body: { status: nextShipment },
                      }),
                    nextShipment === "delivered"
                      ? "تم تأكيد تسليم الطلب إلى العميل."
                      : "تم تحديث حالة الشحنة.",
                    nextShipment === "delivered"
                      ? "Delivery to the customer confirmed."
                      : "Shipment status updated.",
                  )
                }
                className={cn(primaryBtn, "mt-3")}
              >
                {busy === "shipment-status" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {nextShipment === "picked_up" &&
                  (isAr ? "تأكيد استلام شركة الشحن للطرد" : "Confirm courier pickup")}
                {nextShipment === "in_transit" &&
                  (isAr ? "تعليم الشحنة في الطريق" : "Mark in transit")}
                {nextShipment === "delivered" &&
                  (isAr ? "تأكيد التسليم إلى العميل" : "Confirm delivery to customer")}
              </button>
            </div>
          )}

          {/* COD collection */}
          {["shipped", "delivered", "completed"].includes(order.status) && collectableCents > 0 && (
            <form
              className="space-y-3 rounded-2xl border border-warning/40 bg-warning/5 p-4"
              onSubmit={(event) => {
                event.preventDefault();
                const amount = cappedAmount(codAmount, collectableCents);
                if (!amount) {
                  setFormError(amountError);
                  return;
                }
                setFormError(null);
                act(
                  "cod-collection",
                  () =>
                    api(`/orders/${order.id}/cod/collection`, {
                      method: "POST",
                      body: {
                        amount,
                        provider_ref: codRef.trim() || null,
                        currency: order.currency,
                      },
                    }),
                  "تم تسجيل تحصيل النقد من العميل. ما يزال بانتظار التسوية إلى المتجر.",
                  "Cash collection from the customer recorded. It still awaits settlement to the shop.",
                );
              }}
            >
              <h3 className="flex items-center gap-2 font-display text-[15px] font-semibold">
                <Banknote className="h-4 w-4 text-warning" aria-hidden="true" />
                {isAr ? "تحصيل الدفع عند الاستلام" : "Collect cash on delivery"}
              </h3>
              <p className="text-[12.5px] leading-6 text-muted-foreground">
                {isAr
                  ? `سجّل النقد الذي حصّله المندوب من العميل فعلًا، بحد أقصى المتبقي ${money(centsMoney(collectableCents))}. لن يُحتسب مستلمًا في المتجر حتى تسجّل تسويته.`
                  : `Record the cash the courier actually collected from the customer, up to the remaining ${money(centsMoney(collectableCents))}. It does not count as received by the shop until you settle it.`}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "المبلغ المحصّل" : "Collected amount"}
                  <input value={codAmount} onChange={(e) => setCodAmount(e.target.value)} inputMode="decimal" dir="ltr" className={cn(inputClass, "mt-1.5 text-start tabular-nums")} />
                </label>
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "المندوب أو رقم البوليصة" : "Courier or waybill"}
                  <input value={codRef} onChange={(e) => setCodRef(e.target.value)} maxLength={255} className={cn(inputClass, "mt-1.5")} />
                </label>
              </div>
              <button type="submit" disabled={Boolean(busy)} className={primaryBtn}>
                {busy === "cod-collection" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {isAr ? "تسجيل التحصيل" : "Record collection"}
              </button>
            </form>
          )}

          {/* COD settlement, one form per courier-held row */}
          {awaitingPayments.map((payment) => (
            <form
              key={payment.id}
              className="space-y-3 rounded-2xl border border-primary/30 bg-primary/5 p-4"
              onSubmit={(event) => {
                event.preventDefault();
                const amount = cappedAmount(
                  settleAmounts[payment.id] ?? payment.amount,
                  moneyCents(payment.amount),
                );
                if (!amount) {
                  setFormError(amountError);
                  return;
                }
                setFormError(null);
                act(
                  `cod-settle-${payment.id}`,
                  () =>
                    api(`/orders/${order.id}/cod/settlement`, {
                      method: "POST",
                      body: {
                        payment_id: payment.id,
                        amount,
                        provider_ref: settleRef.trim() || null,
                      },
                    }),
                  "تمت تسوية النقد إلى المتجر.",
                  "Cash settled into the shop.",
                );
              }}
            >
              <h3 className="flex items-center gap-2 font-display text-[15px] font-semibold">
                <Banknote className="h-4 w-4 text-primary" aria-hidden="true" />
                {isAr ? "تسوية نقد محصّل" : "Settle collected cash"}
              </h3>
              <p className="text-[12.5px] leading-6 text-muted-foreground">
                {isAr
                  ? `المندوب يحتفظ بمبلغ ${money(payment.amount)}${payment.provider_ref ? ` (${payment.provider_ref})` : ""}. سجّل ما سلّمه إلى المتجر فعلًا؛ التسليم الجزئي يبقي الباقي بانتظار التسوية.`
                  : `The courier holds ${money(payment.amount)}${payment.provider_ref ? ` (${payment.provider_ref})` : ""}. Record what was actually handed to the shop; a partial handover leaves the rest awaiting settlement.`}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "المبلغ المسلّم إلى المتجر" : "Amount handed to the shop"}
                  <input
                    value={settleAmounts[payment.id] ?? payment.amount}
                    onChange={(e) =>
                      setSettleAmounts((previous) => ({ ...previous, [payment.id]: e.target.value }))
                    }
                    inputMode="decimal"
                    dir="ltr"
                    className={cn(inputClass, "mt-1.5 text-start tabular-nums")}
                  />
                </label>
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "مرجع التسليم (اختياري)" : "Settlement reference (optional)"}
                  <input value={settleRef} onChange={(e) => setSettleRef(e.target.value)} maxLength={255} className={cn(inputClass, "mt-1.5")} />
                </label>
              </div>
              <button type="submit" disabled={Boolean(busy)} className={primaryBtn}>
                {busy === `cod-settle-${payment.id}` && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {isAr ? "تسجيل التسوية" : "Record settlement"}
              </button>
            </form>
          ))}

          {/* Manual payment already received (prepaid orders) */}
          {!["cancelled", "returned", "refunded"].includes(order.status) && collectableCents > 0 && (
            <form
              className="space-y-3 rounded-2xl border border-border bg-surface/50 p-4"
              onSubmit={(event) => {
                event.preventDefault();
                const amount = cappedAmount(payAmount, collectableCents);
                if (!amount) {
                  setFormError(amountError);
                  return;
                }
                setFormError(null);
                act(
                  "manual-payment",
                  () =>
                    api(`/orders/${order.id}/payments`, {
                      method: "POST",
                      body: { method: payMethod, amount, currency: order.currency },
                    }),
                  "تم تسجيل الدفع المستلم.",
                  "Received payment recorded.",
                );
              }}
            >
              <h3 className="font-display text-[15px] font-semibold">
                {isAr ? "تسجيل دفع مستلم فعليًا" : "Record a payment already received"}
              </h3>
              <p className="text-[12.5px] leading-6 text-muted-foreground">
                {isAr
                  ? "للدفع الذي وصل إلى المتجر فعلًا (نقدًا أو تحويلًا أو غيره)، بحد أقصى المتبقي. نقد المندوب يُسجَّل من تحصيل الدفع عند الاستلام أعلاه، لا من هنا."
                  : "For money that actually reached the shop (cash, transfer, etc.), up to the remaining balance. Courier cash belongs in the COD collection above, not here."}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "طريقة الدفع" : "Payment method"}
                  <select value={payMethod} onChange={(e) => setPayMethod(e.target.value)} className={cn(inputClass, "mt-1.5")}>
                    {["cash", "card", "wallet", "bank_transfer", "manual"].map((method) => (
                      <option key={method} value={method}>
                        {label(PAYMENT_METHOD_LABELS[method], isAr)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-[12.5px] font-medium">
                  {isAr ? "المبلغ" : "Amount"}
                  <input value={payAmount} onChange={(e) => setPayAmount(e.target.value)} inputMode="decimal" dir="ltr" className={cn(inputClass, "mt-1.5 text-start tabular-nums")} />
                </label>
              </div>
              <button type="submit" disabled={Boolean(busy)} className={ghostBtn}>
                {busy === "manual-payment" && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
                {isAr ? "تسجيل الدفع" : "Record payment"}
              </button>
            </form>
          )}
        </div>
      )}

      {/* Payment ledger */}
      <h3 className="mt-6 font-display text-[15px] font-semibold">
        {isAr ? "سجل الدفع والتحصيل" : "Payment and collection ledger"}
      </h3>
      {payments.length === 0 ? (
        <p className="mt-2 text-[13px] text-muted-foreground">
          {isAr ? "لا دفعات مسجلة على هذا الطلب بعد." : "No payments recorded on this order yet."}
        </p>
      ) : (
        <ul className="mt-2 divide-y divide-border rounded-xl border border-border">
          {payments.map((payment) => (
            <li key={payment.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3.5 py-2.5 text-[13px]">
              <span className="font-semibold tabular-nums">{money(payment.amount)}</span>
              <span>{label(PAYMENT_METHOD_LABELS[payment.method], isAr)}</span>
              <Badge tone={payment.status === "captured" ? "success" : payment.status === "authorized" ? "warning" : "muted"}>
                {label(PAYMENT_STATUS_LABELS[payment.status], isAr)}
              </Badge>
              {payment.provider_ref && (
                <span className="text-[12px] text-muted-foreground">{payment.provider_ref}</span>
              )}
              <span className="ms-auto text-[12px] text-muted-foreground">
                {formatListTime(payment.paid_at || payment.created_at, lang)}
              </span>
            </li>
          ))}
        </ul>
      )}

      {/* Shipments + history */}
      {shipments.length > 0 && (
        <>
          <h3 className="mt-6 font-display text-[15px] font-semibold">{isAr ? "الشحنات" : "Shipments"}</h3>
          <ul className="mt-2 divide-y divide-border rounded-xl border border-border">
            {shipments.map((shipment) => (
              <li key={shipment.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3.5 py-2.5 text-[13px]">
                <Truck className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                <span className="font-medium">{shipment.carrier || (isAr ? "شحنة يدوية" : "Manual shipment")}</span>
                {shipment.tracking_number && (
                  <span dir="ltr" className="tabular-nums text-muted-foreground">{shipment.tracking_number}</span>
                )}
                <Badge tone={shipment.status === "delivered" ? "success" : "primary"}>
                  {label(SHIPMENT_STATUS_LABELS[shipment.status], isAr)}
                </Badge>
                <span className="ms-auto text-[12px] text-muted-foreground">
                  {formatListTime(shipment.delivered_at || shipment.shipped_at, lang)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}

      {history.length > 0 && (
        <>
          <h3 className="mt-6 font-display text-[15px] font-semibold">{isAr ? "سجل حالة الطلب" : "Status history"}</h3>
          <ol className="mt-2 space-y-1.5">
            {history.map((entry) => (
              <li key={entry.id} className="flex flex-wrap items-center gap-x-2 text-[12.5px] text-muted-foreground">
                <span className="font-medium text-foreground">
                  {label(STATUS_LABELS[entry.to_status], isAr)}
                </span>
                <span>{formatListTime(entry.created_at, lang)}</span>
                {entry.note && <span>· {entry.note}</span>}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}
