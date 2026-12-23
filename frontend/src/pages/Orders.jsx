import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Banknote, RefreshCw, Truck, X } from "lucide-react";
import {
  Card,
  DsButton,
  DsField,
  DsInput,
  DsSelect,
  FilterBar,
  IconButton,
  Notice,
  PageHeader,
  PageState,
  SearchInput,
  StatusBadge,
  Tabs,
} from "@/components/ds";
import "@/components/ds/ds.css";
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
  historyNoteLabel,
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

/** ds StatusBadge tones: icon + text, never colour alone. */
function statusTone(status) {
  if (status === "pending" || status === "processing") return "warning";
  if (status === "shipped" || status === "confirmed") return "info";
  if (status === "delivered" || status === "completed") return "success";
  if (status === "cancelled" || status === "returned" || status === "refunded") {
    return "danger";
  }
  return "neutral";
}

// Links that act as buttons wear the ds button contract (the products
// reference pattern); real buttons are DsButton/IconButton. The one
// remaining raw <button> is the queue row itself, which is a list
// selection, not a button-shaped action.
const LINK_PRIMARY =
  "ds-btn ds-btn--primary focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]";
const MUTED = "text-[var(--ds-ink-muted)]";
const SECTION_TITLE = "text-[15px] font-semibold text-[var(--ds-ink)]";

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
  const [detailReloadTick, setDetailReloadTick] = useState(0);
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
  }, [selectedId, knownNonApparel, loadDetail, isAr, detailReloadTick]);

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
      <div data-density="ledger" className="flex w-full flex-col gap-4 text-[var(--ds-ink)]">
        <PageHeader
          title={isAr ? "الطلبات" : "Orders"}
          description={
            isAr
              ? "صفحة متابعة الطلبات وتجهيزها وشحنها متاحة حاليًا لتطبيق الملابس. مبيعات متجرك ما تزال في سجل مبيعات الكاشير."
              : "The order follow-up, preparation and shipping page is currently available for the apparel app. Your shop's sales remain in the cashier sales log."
          }
        />
        <Card>
          <Link to="/cashier/sales" className={LINK_PRIMARY}>
            {isAr ? "فتح سجل المبيعات" : "Open the sales log"}
          </Link>
        </Card>
      </div>
    );
  }

  const tabLabel = isAr ? tab.labelAr : tab.labelEn;
  const refreshing = loading && (orders?.length || 0) > 0;

  return (
    <div data-density="ledger" className="flex w-full flex-col gap-4 text-[var(--ds-ink)]">
      {/* The title follows the tab: "needs action" is one view of this
          page, not the page itself — on «الكل» it used to claim the
          counter sales listed below needed work. */}
      <PageHeader
        title={`${isAr ? "الطلبات" : "Orders"} — ${tabLabel}`}
        description={
          tab.id === "all"
            ? isAr
              ? "كل طلبات الملابس، الأحدث أولًا، بما فيها بيعات الكاشير والطلبات الملغاة والمرتجعة. بيعات الكاشير للاطلاع هنا؛ إدارتها من سجل مبيعات الكاشير."
              : "Every apparel order, newest first, including cashier sales and cancelled or returned orders. Cashier sales are read-only here; manage them in the cashier sales log."
            : isAr
              ? "طابور عمل طلبات الملابس من التأكيد والتجهيز إلى الشحنة اليدوية وتحصيل الدفع عند الاستلام وتسويته. الأقدم أولًا، وكل إجراء يُسجَّل على الخادم قبل أن يظهر هنا."
              : "The apparel order work queue, from confirmation and preparation to manual shipment and COD collection and settlement. Oldest first; every action is recorded on the server before it shows here."
        }
        actions={
          <>
            <div className="rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-4 py-3">
              <div className={`text-[12px] font-medium ${MUTED}`}>
                {isAr ? "المعروض في هذا التبويب" : "Shown in this tab"}
              </div>
              <div className="mt-0.5 text-[22px] font-semibold tabular-nums">
                {orders === null ? "—" : visibleOrders.length}
                {nextCursor ? "+" : ""}
              </div>
            </div>
            <div className="rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface)] px-4 py-3">
              <div className={`flex items-center gap-1.5 text-[12px] font-medium ${MUTED}`}>
                <Banknote className="h-3.5 w-3.5" aria-hidden="true" />
                {isAr ? "نقد محصّل بانتظار التسوية" : "Collected cash awaiting settlement"}
              </div>
              <div className="mt-0.5 text-[22px] font-semibold tabular-nums">
                {formatCurrency(Number(centsMoney(codAwaitingCents)))}
              </div>
            </div>
          </>
        }
      />

      <Card style={{ padding: "var(--ds-space-3) var(--ds-space-4)" }}>
        <FilterBar
          ariaLabel={isAr ? "تبويبات الطلبات والبحث" : "Order tabs and search"}
          actions={
            <>
              <SearchInput
                label={isAr ? "البحث برقم الطلب" : "Search by order number"}
                clearLabel={isAr ? "مسح البحث" : "Clear search"}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onClear={() => setQuery("")}
                placeholder={isAr ? "ابحث برقم الطلب…" : "Search by order number…"}
                className="w-[min(18rem,70vw)]"
              />
              <IconButton
                label={isAr ? "تحديث القائمة" : "Refresh the list"}
                variant="secondary"
                onClick={() => setReloadTick((tick) => tick + 1)}
              >
                <RefreshCw size={16} aria-hidden="true" className={loading ? "animate-spin" : undefined} />
              </IconButton>
            </>
          }
        >
          <Tabs
            ariaLabel={isAr ? "تبويبات الطلبات" : "Order tabs"}
            value={tabId}
            onChange={(id) => updateParams({ tab: id === "action" ? null : id })}
            items={ORDER_TABS.map((entry) => ({
              value: entry.id,
              label: isAr ? entry.labelAr : entry.labelEn,
              // Only the open tab has an honest count; the others would
              // need their own queries, and a guessed count is a lie.
              count: entry.id === tabId && orders !== null ? visibleOrders.length : undefined,
            }))}
          />
        </FilterBar>
        {tab.codOnly && (
          <p className={`mt-3 text-[12px] leading-5 ${MUTED}`}>
            {isAr
              ? "يظهر هنا كل طلب مشحون أو مسلّم ما يزال له مبلغ للتحصيل من العميل، أو نقد محصّل لم يُسوَّ إلى المتجر بعد."
              : "Every shipped or delivered order that still has an amount to collect from the customer, or collected cash not yet settled to the shop."}
          </p>
        )}
      </Card>

      {/* Partial state: rows stay, the failure/refresh is said out loud
          instead of blanking a queue staff are working from. */}
      {listError && visibleOrders.length > 0 && (
        <Notice
          tone="danger"
          action={{
            label: isAr ? "إعادة المحاولة" : "Retry",
            onClick: () => setReloadTick((tick) => tick + 1),
          }}
        >
          {listError}
        </Notice>
      )}
      {refreshing && !listError && (
        <p role="status" className={`text-[12px] ${MUTED}`}>
          {isAr ? "يتم تحديث القائمة…" : "Refreshing the list…"}
        </p>
      )}

      <div className="grid w-full items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(380px,460px)]">
        {/* Queue: cashier-ledger table density on ds tokens. The whole
            row selects for the mouse; the order-number button is the
            keyboard/screen-reader path to the same action. */}
        <section
          className="ds-card min-w-0 overflow-hidden"
          style={{ padding: 0 }}
          aria-label={isAr ? "قائمة الطلبات" : "Orders list"}
          aria-busy={loading || undefined}
        >
          {orders === null || (loading && orders.length === 0) ? (
            <PageState kind="loading" title={isAr ? "جارٍ تحميل الطلبات" : "Loading orders"} />
          ) : listError && visibleOrders.length === 0 ? (
            <PageState
              kind="error"
              title={isAr ? "تعذر تحميل قائمة الطلبات" : "Could not load the orders list"}
              body={listError}
              action={{
                label: isAr ? "إعادة المحاولة" : "Retry",
                onClick: () => setReloadTick((tick) => tick + 1),
              }}
            />
          ) : visibleOrders.length === 0 ? (
            debouncedQuery ? (
              <PageState
                kind="empty-filtered"
                title={isAr ? "لا طلب بهذا الرقم في هذا التبويب" : "No order with that number in this tab"}
                body={
                  isAr
                    ? "جرّب رقمًا آخر، أو امسح البحث لرؤية كل طلبات هذا التبويب."
                    : "Try another number, or clear the search to see every order in this tab."
                }
                action={{ label: isAr ? "مسح البحث" : "Clear search", onClick: () => setQuery("") }}
              />
            ) : (
              <PageState
                kind="empty-first"
                title={
                  tab.id === "all"
                    ? isAr
                      ? "لا طلبات هنا بعد"
                      : "No orders here yet"
                    : tab.id === "action"
                      ? isAr
                        ? "لا طلبات تحتاج إجراء هنا"
                        : "Nothing needs action here"
                      : isAr
                        ? `لا طلبات في «${tabLabel}»`
                        : `No orders in "${tabLabel}"`
                }
                body={
                  tab.id === "all"
                    ? isAr
                      ? "عندما يصل أول طلب سيظهر هنا، الأحدث أولًا."
                      : "When the first order arrives it will appear here, newest first."
                    : isAr
                      ? "عندما يصل طلب جديد أو يتقدم طلب إلى هذه المرحلة سيظهر هنا، الأقدم أولًا."
                      : "When a new order arrives or an order reaches this stage it will appear here, oldest first."
                }
              />
            )
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="ds-table" aria-label={isAr ? "قائمة الطلبات" : "Orders list"}>
                  <thead>
                    <tr>
                      <th scope="col">{isAr ? "الطلب" : "Order"}</th>
                      <th scope="col">{isAr ? "الحالة" : "Status"}</th>
                      <th scope="col" className="ds-num">{isAr ? "الإجمالي" : "Total"}</th>
                      <th scope="col">{isAr ? "الإجراء التالي" : "Next action"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleOrders.map((order) => {
                      const action = nextAction(order);
                      const selected = order.id === selectedId;
                      return (
                        <tr
                          key={order.id}
                          onClick={() => selectOrder(order.id)}
                          className={cn("cursor-pointer", selected && "bg-[var(--ds-selected)]")}
                        >
                          <td>
                            <button
                              type="button"
                              onClick={(event) => {
                                event.stopPropagation();
                                selectOrder(order.id);
                              }}
                              aria-current={selected ? "true" : undefined}
                              data-testid={`order-row-${order.number}`}
                              className="block min-h-[44px] py-1 text-start focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]"
                            >
                              <span className="block text-[14px] font-semibold tabular-nums" dir="ltr">
                                {order.number}
                              </span>
                              <span className={`block text-[12px] ${MUTED}`}>
                                {formatListTime(order.created_at, lang)}
                              </span>
                            </button>
                          </td>
                          <td>
                            <span className="flex flex-wrap items-center gap-1.5 py-1">
                              <StatusBadge tone={statusTone(order.status)}>
                                {label(STATUS_LABELS[order.status], isAr)}
                              </StatusBadge>
                              {isCounterSale(order) && (
                                <StatusBadge tone="neutral">{label(CHANNEL_LABELS.pos, isAr)}</StatusBadge>
                              )}
                              {moneyCents(order.cod_awaiting_settlement) > 0 && (
                                <StatusBadge tone="warning">
                                  {isAr ? "بانتظار تسوية" : "Awaiting settlement"}{" "}
                                  <span className="tabular-nums">
                                    {formatCurrency(Number(order.cod_awaiting_settlement), false, order.currency)}
                                  </span>
                                </StatusBadge>
                              )}
                            </span>
                          </td>
                          <td className="ds-num">
                            <span className="block py-1">
                              <span className="block text-[14px] font-bold tabular-nums">
                                {formatCurrency(Number(order.grand_total), false, order.currency)}
                              </span>
                              <span className={`block text-[12px] tabular-nums ${MUTED}`}>
                                {moneyCents(order.remaining) > 0
                                  ? `${isAr ? "المتبقي" : "Remaining"} ${formatCurrency(Number(order.remaining), false, order.currency)}`
                                  : isAr
                                    ? "مدفوع بالكامل"
                                    : "Paid in full"}
                              </span>
                            </span>
                          </td>
                          <td>
                            <span className="inline-flex items-center gap-1.5 py-1 text-[13px] font-semibold text-[var(--ds-action-soft-ink)]">
                              {action === "ship" && <Truck className="h-4 w-4" aria-hidden="true" />}
                              {(action === "collect_cod" || action === "settle_cod") && (
                                <Banknote className="h-4 w-4" aria-hidden="true" />
                              )}
                              {label(ACTION_LABELS[action], isAr)}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {/* Cursor pagination, said honestly: the API gives no total
                  or page count, so this is a range + load-more footer,
                  never invented page numbers. */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--ds-line)] px-4 py-3">
                <span className={`text-[12px] tabular-nums ${MUTED}`} role="status">
                  {isAr
                    ? `المعروض ${visibleOrders.length}${nextCursor ? "، وهناك المزيد" : ""}`
                    : `Showing ${visibleOrders.length}${nextCursor ? ", more available" : ""}`}
                </span>
                {nextCursor && (
                  <DsButton variant="secondary" onClick={loadMore} loading={loadingMore}>
                    {isAr ? "تحميل المزيد" : "Load more"}
                  </DsButton>
                )}
              </div>
            </>
          )}
        </section>

        {/* Detail + actions */}
        <section
          ref={detailRef}
          className="ds-card min-w-0 scroll-mt-4 xl:sticky xl:top-4"
          style={{ padding: 0 }}
          aria-label={isAr ? "تفاصيل الطلب" : "Order details"}
          aria-busy={detailLoading || undefined}
        >
          {!selectedId ? (
            <PageState
              kind="empty-first"
              title={isAr ? "اختر طلبًا من القائمة" : "Choose an order from the list"}
              body={
                isAr
                  ? "ستظهر هنا بنود الطلب وسجل الدفع والشحنات، مع الإجراء التالي المطلوب فقط."
                  : "Its items, payment ledger and shipments will appear here, with only the next action it needs."
              }
            />
          ) : detailLoading && !detail ? (
            <PageState kind="loading" title={isAr ? "جارٍ تحميل تفاصيل الطلب" : "Loading order details"} />
          ) : detailError ? (
            <PageState
              kind="error"
              title={isAr ? "تعذر تحميل تفاصيل الطلب" : "Could not load the order details"}
              body={detailError}
              action={{
                label: isAr ? "إعادة المحاولة" : "Retry",
                onClick: () => setDetailReloadTick((tick) => tick + 1),
              }}
              secondaryAction={{
                label: isAr ? "إغلاق التفاصيل" : "Close details",
                onClick: () => updateParams({ order: null }),
              }}
            />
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

  const formPanel =
    "space-y-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface-subtle)] p-4";

  return (
    <div className="p-4 sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-[20px] font-semibold tabular-nums" dir="ltr">
            {order.number}
          </h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <StatusBadge tone={statusTone(order.status)}>{label(STATUS_LABELS[order.status], isAr)}</StatusBadge>
            <span className="text-[13px] font-bold tabular-nums">{money(order.grand_total)}</span>
            <span className="text-[12px] text-[var(--ds-ink-muted)] tabular-nums">
              {/* net_collected is the settled side, authorized COD
                  included — calling it "received" would claim courier
                  cash already sits in the shop. */}
              {isAr ? "المسجل على الطلب" : "Recorded on order"} {money(order.net_collected)}
              {collectableCents > 0 &&
                ` · ${isAr ? "المتبقي للتحصيل" : "Still to collect"} ${money(centsMoney(collectableCents))}`}
            </span>
          </div>
        </div>
        <IconButton
          label={isAr ? "إغلاق التفاصيل" : "Close details"}
          variant="secondary"
          onClick={onClose}
        >
          <X size={16} aria-hidden="true" />
        </IconButton>
      </div>

      {notice && (
        <div className="mt-4">
          <Notice tone="success">{notice}</Notice>
        </div>
      )}
      {(actionError || formError) && (
        <div className="mt-4">
          <Notice tone="danger">{actionError || formError}</Notice>
        </div>
      )}
      {!canWrite && !isCounterSale(order) && (
        <div className="mt-4">
          <Notice tone="info">
            {isAr
              ? "حسابك يستطيع قراءة الطلبات دون تنفيذ إجراءات عليها. اطلب صلاحية كتابة الطلبات من مالك المتجر."
              : "Your account can read orders but not act on them. Ask the shop owner for the orders write permission."}
          </Notice>
        </div>
      )}

      {/* Items */}
      <h3 className={`mt-6 ${SECTION_TITLE}`}>{isAr ? "بنود الطلب" : "Items"}</h3>
      <ul className="mt-2 divide-y divide-[var(--ds-line)] rounded-[var(--ds-radius-md)] border border-[var(--ds-line)]">
        {(order.items || []).map((item) => (
          <li key={item.id} className="flex items-center justify-between gap-3 px-4 py-2 text-[13px]">
            <span className="min-w-0">
              <span className="block truncate font-medium"><bdi>{item.title}</bdi></span>
              <span className="block text-[12px] text-[var(--ds-ink-muted)] tabular-nums" dir="ltr">
                {item.sku || "—"} × {item.quantity}
              </span>
            </span>
            <span className="shrink-0 font-semibold tabular-nums">{money(item.total)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[13px] leading-6 text-[var(--ds-ink-muted)]">
        <span className="font-semibold text-[var(--ds-ink)]">{isAr ? "عنوان الشحن: " : "Shipping address: "}</span>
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
            <span className="font-semibold text-[var(--ds-ink)]">{isAr ? "طريقة الشحن: " : "Method: "}</span>
            {order.shipping_method}
          </>
        )}
      </p>

      {/* A counter sale opened from search or the "all" tab: it is done,
          and its money lives in the cashier. Offering prepare/ship/COD
          actions here is how it polluted the queue in the first place. */}
      {isCounterSale(order) && (
        <div className="mt-6 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface-subtle)] p-4">
          <p className="text-[13px] leading-6 text-[var(--ds-ink-muted)]">
            {isAr
              ? "هذه بيعة كاشير اكتملت عند الكاونتر وسُلّمت بضاعتها للعميل، فلا تحتاج تجهيزًا ولا شحنًا ولا تحصيلًا من هنا. إدارتها وإرجاعها من سجل مبيعات الكاشير."
              : "This is a cashier sale completed at the counter and handed to the customer, so it needs no preparation, shipping or collection here. Manage or return it from the cashier sales log."}
          </p>
          <Link
            to="/cashier/sales"
            className={`${LINK_PRIMARY} mt-3`}
          >
            {isAr ? "فتح سجل المبيعات" : "Open the sales log"}
          </Link>
        </div>
      )}

      {/* Lifecycle actions */}
      {canWrite && !isCounterSale(order) && (
        <div className="mt-6 space-y-4">
          {order.status === "pending" && (
            <DsButton
              disabled={Boolean(busy)}
              loading={busy === "status-confirmed"}
              onClick={() => changeStatus("confirmed", "تم تأكيد الطلب.", "Order confirmed.")}
            >
              {isAr ? "تأكيد الطلب" : "Confirm order"}
            </DsButton>
          )}
          {order.status === "confirmed" && (
            <DsButton
              disabled={Boolean(busy)}
              loading={busy === "status-processing"}
              onClick={() => changeStatus("processing", "بدأ تجهيز الطلب.", "Preparation started.")}
            >
              {isAr ? "بدء التجهيز" : "Start preparing"}
            </DsButton>
          )}
          {order.status === "delivered" && awaitingPayments.length === 0 && collectableCents === 0 && (
            <DsButton
              disabled={Boolean(busy)}
              loading={busy === "status-completed"}
              onClick={() => changeStatus("completed", "اكتمل الطلب.", "Order completed.")}
            >
              {isAr ? "إتمام الطلب" : "Complete order"}
            </DsButton>
          )}
          {(order.status === "pending" || order.status === "confirmed") &&
            (confirmingCancel ? (
              <div className="flex flex-wrap items-center gap-2 rounded-[var(--ds-radius-md)] border border-[var(--ds-danger)] bg-[var(--ds-danger-soft)] p-3">
                <span className="text-[13px] font-medium">
                  {isAr
                    ? "إلغاء الطلب يحرر المخزون المحجوز له. هل أنت متأكد؟"
                    : "Cancelling releases the stock reserved for this order. Are you sure?"}
                </span>
                <DsButton
                  variant="danger"
                  disabled={Boolean(busy)}
                  loading={busy === "cancel"}
                  onClick={() =>
                    act(
                      "cancel",
                      () => api(`/orders/${order.id}/cancel`, { method: "POST" }),
                      "تم إلغاء الطلب وتحرير المخزون المحجوز.",
                      "Order cancelled and reserved stock released.",
                    )
                  }
                >
                  {isAr ? "نعم، إلغاء الطلب" : "Yes, cancel it"}
                </DsButton>
                <DsButton variant="secondary" onClick={() => setConfirmingCancel(false)}>
                  {isAr ? "تراجع" : "Keep order"}
                </DsButton>
              </div>
            ) : (
              <DsButton variant="secondary" onClick={() => setConfirmingCancel(true)}>
                {isAr ? "إلغاء الطلب" : "Cancel order"}
              </DsButton>
            ))}

          {/* Manual shipment */}
          {order.status === "processing" && (
            <form
              className={formPanel}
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
              <h3 className={`flex items-center gap-2 ${SECTION_TITLE}`}>
                <Truck className="h-4 w-4 text-[var(--ds-action-soft-ink)]" aria-hidden="true" />
                {isAr ? "تسجيل شحنة يدوية" : "Record a manual shipment"}
              </h3>
              <p className="text-[13px] leading-6 text-[var(--ds-ink-muted)]">
                {isAr
                  ? "سلّم الطرد لشركة الشحن أو المندوب الذي تتعامل معه، ثم سجّل بياناته هنا. لا توجد شركة شحن خارجية مرتبطة تلقائيًا."
                  : "Hand the parcel to the courier you work with, then record its details here. No external carrier is connected automatically."}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <DsField label={isAr ? "شركة الشحن أو المندوب" : "Carrier or courier"} htmlFor="order-ship-carrier">
                  <DsInput id="order-ship-carrier" value={carrier} onChange={(e) => setCarrier(e.target.value)} maxLength={63} placeholder={isAr ? "مثال: مندوب المتجر" : "e.g. Shop courier"} />
                </DsField>
                <DsField label={isAr ? "رقم التتبع أو البوليصة" : "Tracking / waybill number"} htmlFor="order-ship-tracking">
                  <DsInput id="order-ship-tracking" value={tracking} onChange={(e) => setTracking(e.target.value)} maxLength={127} dir="ltr" className="text-start tabular-nums" />
                </DsField>
              </div>
              <DsField label={isAr ? "ملاحظة (اختيارية)" : "Note (optional)"} htmlFor="order-ship-note">
                <DsInput id="order-ship-note" value={shipNote} onChange={(e) => setShipNote(e.target.value)} maxLength={512} />
              </DsField>
              <DsButton type="submit" disabled={Boolean(busy)} loading={busy === "shipment"}>
                {isAr ? "تسجيل الشحنة" : "Record shipment"}
              </DsButton>
            </form>
          )}

          {/* Shipment progression */}
          {order.status === "shipped" && latestShipment && nextShipment && (
            <div className="rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] bg-[var(--ds-surface-subtle)] p-4">
              <h3 className={`flex items-center gap-2 ${SECTION_TITLE}`}>
                <Truck className="h-4 w-4 text-[var(--ds-action-soft-ink)]" aria-hidden="true" />
                {isAr ? "حالة الشحنة" : "Shipment status"}
              </h3>
              <p className="mt-1.5 text-[13px] text-[var(--ds-ink-muted)]">
                {label(SHIPMENT_STATUS_LABELS[latestShipment.status], isAr)}
                {latestShipment.carrier && ` · ${latestShipment.carrier}`}
                {latestShipment.tracking_number && (
                  <>
                    {" · "}
                    <span dir="ltr" className="tabular-nums">{latestShipment.tracking_number}</span>
                  </>
                )}
              </p>
              <DsButton
                className="mt-3"
                disabled={Boolean(busy)}
                loading={busy === "shipment-status"}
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
              >
                {nextShipment === "picked_up" &&
                  (isAr ? "تأكيد استلام شركة الشحن للطرد" : "Confirm courier pickup")}
                {nextShipment === "in_transit" &&
                  (isAr ? "تعليم الشحنة في الطريق" : "Mark in transit")}
                {nextShipment === "delivered" &&
                  (isAr ? "تأكيد التسليم إلى العميل" : "Confirm delivery to customer")}
              </DsButton>
            </div>
          )}

          {/* COD collection */}
          {["shipped", "delivered", "completed"].includes(order.status) && collectableCents > 0 && (
            <form
              className="space-y-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-warning)] bg-[var(--ds-warning-soft)] p-4"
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
              <h3 className={`flex items-center gap-2 ${SECTION_TITLE}`}>
                <Banknote className="h-4 w-4 text-[var(--ds-warning)]" aria-hidden="true" />
                {isAr ? "تحصيل الدفع عند الاستلام" : "Collect cash on delivery"}
              </h3>
              <p className="text-[13px] leading-6 text-[var(--ds-ink-muted)]">
                {isAr
                  ? `سجّل النقد الذي حصّله المندوب من العميل فعلًا، بحد أقصى المتبقي ${money(centsMoney(collectableCents))}. لن يُحتسب مستلمًا في المتجر حتى تسجّل تسويته.`
                  : `Record the cash the courier actually collected from the customer, up to the remaining ${money(centsMoney(collectableCents))}. It does not count as received by the shop until you settle it.`}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <DsField label={isAr ? "المبلغ المحصّل" : "Collected amount"} htmlFor="order-cod-amount">
                  <DsInput id="order-cod-amount" value={codAmount} onChange={(e) => setCodAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start tabular-nums" />
                </DsField>
                <DsField label={isAr ? "المندوب أو رقم البوليصة" : "Courier or waybill"} htmlFor="order-cod-ref">
                  <DsInput id="order-cod-ref" value={codRef} onChange={(e) => setCodRef(e.target.value)} maxLength={255} />
                </DsField>
              </div>
              <DsButton type="submit" disabled={Boolean(busy)} loading={busy === "cod-collection"}>
                {isAr ? "تسجيل التحصيل" : "Record collection"}
              </DsButton>
            </form>
          )}

          {/* COD settlement, one form per courier-held row */}
          {awaitingPayments.map((payment) => (
            <form
              key={payment.id}
              className="space-y-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-action)] bg-[var(--ds-action-soft)] p-4"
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
              <h3 className={`flex items-center gap-2 ${SECTION_TITLE}`}>
                <Banknote className="h-4 w-4 text-[var(--ds-action-soft-ink)]" aria-hidden="true" />
                {isAr ? "تسوية نقد محصّل" : "Settle collected cash"}
              </h3>
              <p className="text-[13px] leading-6 text-[var(--ds-ink-muted)]">
                {isAr
                  ? `المندوب يحتفظ بمبلغ ${money(payment.amount)}${payment.provider_ref ? ` (${payment.provider_ref})` : ""}. سجّل ما سلّمه إلى المتجر فعلًا؛ التسليم الجزئي يبقي الباقي بانتظار التسوية.`
                  : `The courier holds ${money(payment.amount)}${payment.provider_ref ? ` (${payment.provider_ref})` : ""}. Record what was actually handed to the shop; a partial handover leaves the rest awaiting settlement.`}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <DsField
                  label={isAr ? "المبلغ المسلّم إلى المتجر" : "Amount handed to the shop"}
                  htmlFor={`order-settle-amount-${payment.id}`}
                >
                  <DsInput
                    id={`order-settle-amount-${payment.id}`}
                    value={settleAmounts[payment.id] ?? payment.amount}
                    onChange={(e) =>
                      setSettleAmounts((previous) => ({ ...previous, [payment.id]: e.target.value }))
                    }
                    inputMode="decimal"
                    dir="ltr"
                    className="text-start tabular-nums"
                  />
                </DsField>
                <DsField label={isAr ? "مرجع التسليم (اختياري)" : "Settlement reference (optional)"} htmlFor={`order-settle-ref-${payment.id}`}>
                  <DsInput id={`order-settle-ref-${payment.id}`} value={settleRef} onChange={(e) => setSettleRef(e.target.value)} maxLength={255} />
                </DsField>
              </div>
              <DsButton type="submit" disabled={Boolean(busy)} loading={busy === `cod-settle-${payment.id}`}>
                {isAr ? "تسجيل التسوية" : "Record settlement"}
              </DsButton>
            </form>
          ))}

          {/* Manual payment already received (prepaid orders) */}
          {!["cancelled", "returned", "refunded"].includes(order.status) && collectableCents > 0 && (
            <form
              className={formPanel}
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
              <h3 className={SECTION_TITLE}>
                {isAr ? "تسجيل دفع مستلم فعليًا" : "Record a payment already received"}
              </h3>
              <p className="text-[13px] leading-6 text-[var(--ds-ink-muted)]">
                {isAr
                  ? "للدفع الذي وصل إلى المتجر فعلًا (نقدًا أو تحويلًا أو غيره)، بحد أقصى المتبقي. نقد المندوب يُسجَّل من تحصيل الدفع عند الاستلام أعلاه، لا من هنا."
                  : "For money that actually reached the shop (cash, transfer, etc.), up to the remaining balance. Courier cash belongs in the COD collection above, not here."}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <DsField label={isAr ? "طريقة الدفع" : "Payment method"} htmlFor="order-pay-method">
                  <DsSelect id="order-pay-method" value={payMethod} onChange={(e) => setPayMethod(e.target.value)}>
                    {["cash", "card", "wallet", "bank_transfer", "manual"].map((method) => (
                      <option key={method} value={method}>
                        {label(PAYMENT_METHOD_LABELS[method], isAr)}
                      </option>
                    ))}
                  </DsSelect>
                </DsField>
                <DsField label={isAr ? "المبلغ" : "Amount"} htmlFor="order-pay-amount">
                  <DsInput id="order-pay-amount" value={payAmount} onChange={(e) => setPayAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start tabular-nums" />
                </DsField>
              </div>
              <DsButton type="submit" variant="secondary" disabled={Boolean(busy)} loading={busy === "manual-payment"}>
                {isAr ? "تسجيل الدفع" : "Record payment"}
              </DsButton>
            </form>
          )}
        </div>
      )}

      {/* Payment ledger */}
      <h3 className={`mt-6 ${SECTION_TITLE}`}>
        {isAr ? "سجل الدفع والتحصيل" : "Payment and collection ledger"}
      </h3>
      {payments.length === 0 ? (
        <p className="mt-2 text-[13px] text-[var(--ds-ink-muted)]">
          {isAr ? "لا دفعات مسجلة على هذا الطلب بعد." : "No payments recorded on this order yet."}
        </p>
      ) : (
        <ul className="mt-2 divide-y divide-[var(--ds-line)] rounded-[var(--ds-radius-md)] border border-[var(--ds-line)]">
          {payments.map((payment) => (
            <li key={payment.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-[13px]">
              <span className="font-semibold tabular-nums">{money(payment.amount)}</span>
              <span>{label(PAYMENT_METHOD_LABELS[payment.method], isAr)}</span>
              <StatusBadge tone={payment.status === "captured" ? "success" : payment.status === "authorized" ? "warning" : "neutral"}>
                {label(PAYMENT_STATUS_LABELS[payment.status], isAr)}
              </StatusBadge>
              {payment.provider_ref && (
                <span className="text-[12px] text-[var(--ds-ink-muted)]"><bdi>{payment.provider_ref}</bdi></span>
              )}
              <span className="ms-auto text-[12px] text-[var(--ds-ink-muted)]">
                {formatListTime(payment.paid_at || payment.created_at, lang)}
              </span>
            </li>
          ))}
        </ul>
      )}

      {/* Shipments + history */}
      {shipments.length > 0 && (
        <>
          <h3 className={`mt-6 ${SECTION_TITLE}`}>{isAr ? "الشحنات" : "Shipments"}</h3>
          <ul className="mt-2 divide-y divide-[var(--ds-line)] rounded-[var(--ds-radius-md)] border border-[var(--ds-line)]">
            {shipments.map((shipment) => (
              <li key={shipment.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 text-[13px]">
                <Truck className="h-4 w-4 text-[var(--ds-ink-muted)]" aria-hidden="true" />
                <span className="font-medium"><bdi>{shipment.carrier || (isAr ? "شحنة يدوية" : "Manual shipment")}</bdi></span>
                {shipment.tracking_number && (
                  <span dir="ltr" className="tabular-nums text-[var(--ds-ink-muted)]">{shipment.tracking_number}</span>
                )}
                <StatusBadge tone={shipment.status === "delivered" ? "success" : "info"}>
                  {label(SHIPMENT_STATUS_LABELS[shipment.status], isAr)}
                </StatusBadge>
                <span className="ms-auto text-[12px] text-[var(--ds-ink-muted)]">
                  {formatListTime(shipment.delivered_at || shipment.shipped_at, lang)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}

      {history.length > 0 && (
        <>
          <h3 className={`mt-6 ${SECTION_TITLE}`}>{isAr ? "سجل حالة الطلب" : "Status history"}</h3>
          <ol className="mt-2 space-y-1.5">
            {history.map((entry) => (
              <li key={entry.id} className="flex flex-wrap items-center gap-x-2 text-[13px] text-[var(--ds-ink-muted)]">
                <span className="font-medium text-[var(--ds-ink)]">
                  {label(STATUS_LABELS[entry.to_status], isAr)}
                </span>
                <span>{formatListTime(entry.created_at, lang)}</span>
                {entry.note && <span>· <bdi>{historyNoteLabel(entry.note, isAr)}</bdi></span>}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}
