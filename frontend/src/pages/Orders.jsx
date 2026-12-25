import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowLeft,
  ArrowRight,
  Banknote,
  Check,
  Copy,
  Download,
  Loader2,
  MessageCircle,
  Plus,
  Printer,
  Search,
  Truck,
  X,
} from "lucide-react";
import { Skeleton } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import { subscribeRealtime } from "@/lib/realtimeHub";
import { createIntentKeys } from "@/lib/intentKeys";
import { useAuth } from "@/lib/AuthContext";
import { formatCurrency } from "@/lib/dashboardData";
import { useI18n } from "@/lib/i18n";
import {
  ACTION_LABELS,
  CHANNEL_LABELS,
  FAILURE_REASON_LABELS,
  ORDER_STAGES,
  PAYMENT_METHOD_LABELS,
  PAYMENT_STATUS_LABELS,
  SHIPMENT_ACTIONS,
  SHIPMENT_STATUS_LABELS,
  STATUS_LABELS,
  addressFields,
  ageInfo,
  canEditShipping,
  canPartialReturn,
  canReturnOrder,
  confirmBlockers,
  cappedAmount,
  centsMoney,
  codStages,
  describeError,
  formatOrderDate,
  formatOrderTime,
  isCounterSale,
  isPickup,
  isRefundablePayment,
  itemsSummaryText,
  localizeHistoryNote,
  mayHandleOrderMoney,
  mayReadPii,
  mayWriteOrders,
  messagePreview,
  moneyCents,
  nextAction,
  parseItemVariant,
  placeLabel,
  returnableQuantity,
  queueCsv,
  refundableCents,
  resolveStage,
  shipBlockers,
  stageForOrder,
} from "@/lib/ordersAction";
import { whatsappHref } from "@/lib/phoneLinks";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { cn } from "@/lib/utils";

/**
 * «الطلبات»: the apparel order workflow, page-within-page.
 *
 * Screen one is the queue: one connected stage rail (confirm -> pick ->
 * ready to leave -> out of shop COD -> problems, plus all) with server
 * counts, and two-line order rows. Clicking an order opens its full
 * detail page inside this page (?order=) with a back button to the
 * stage — no drawer, no side pane, no KPI cards, no table template.
 *
 * Every fact and mutation is the orders API's: the server filters and
 * counts stages (GET /orders?stage=…, GET /orders/stages), so an empty
 * stage is honestly empty and the COD total is the shop's, not the
 * loaded page's. A mutation is only reported done after the server
 * answers and the order is re-read. Nothing here messages the customer
 * automatically: the message dialog is a preview to copy or to send
 * from the conversation by hand.
 *
 * Apparel only in this rollout: a known non-apparel workspace gets an
 * honest notice instead of a queue its vertical does not use. An
 * unknown vertical is not denial — the server's workspace gate decides.
 */

const PAGE_LIMIT = 50;

// Queue-head hints exactly as the approved model.
const STAGE_HINTS = {
  confirm: ["اتصل أو ابعت واتساب", "Call or send WhatsApp"],
  pick: ["اجمع القطع من الرف", "Pick the pieces from the shelf"],
  ship: ["استلام من الفرع أو مندوب", "Branch pickup or courier"],
  cod: ["اتحصّل ولسه ما اتورّدش", "Collected, not yet settled"],
  problem: ["رفض، عنوان، RTO", "Refusal, address, RTO"],
  all: ["كل الطلبات، الأحدث أولًا", "Every order, newest first"],
};

function label(pair, isAr, raw) {
  if (pair) return isAr ? pair[0] : pair[1];
  return raw || "—";
}

/** Error state is {headline, detail}: localized headline first, the
 * server's own (English) words secondary — never English alone. */
function ErrorText({ error }) {
  if (!error) return null;
  if (typeof error === "string") return <span>{error}</span>;
  return (
    <span>
      <span className="block">{error.headline}</span>
      {error.detail && (
        <span className="block text-[12px] leading-[18px] opacity-80" dir="ltr">
          {error.detail}
        </span>
      )}
    </span>
  );
}

const focusRing =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";
const btnPrimary = cn(
  "inline-flex h-9 items-center justify-center gap-2 rounded-[8px] bg-primary px-4 text-[14px] font-semibold leading-[22px] text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50",
  focusRing,
);
const btnAccent = cn(
  "inline-flex h-9 items-center justify-center gap-2 rounded-[8px] bg-primary px-4 text-[14px] font-semibold leading-[22px] text-primary-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50",
  focusRing,
);
const btnGhost = cn(
  "inline-flex h-9 items-center justify-center gap-2 rounded-[8px] border border-input bg-card px-4 text-[14px] font-semibold leading-[22px] text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50",
  focusRing,
);
const btnDanger = cn(
  "inline-flex h-9 items-center justify-center gap-2 rounded-[8px] bg-destructive px-4 text-[14px] font-semibold leading-[22px] text-destructive-foreground transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50",
  focusRing,
);
const inputClass = cn(
  "h-9 w-full rounded-[8px] border border-input bg-card px-3 text-[14px] leading-[22px] text-foreground placeholder:text-muted-foreground disabled:opacity-60",
  focusRing,
);
const fieldLabel = "block text-[12px] font-semibold leading-[18px] text-muted-foreground";
const sectionTitle = "text-[16px] font-semibold leading-6 text-foreground";
const secondary = "text-[12px] leading-[18px] text-muted-foreground";

const BADGE_TONES = {
  neutral: "bg-muted text-muted-foreground",
  accent: "bg-accent-soft text-primary",
  warning: "bg-warning-soft text-warning",
  success: "bg-success-soft text-success",
  danger: "bg-destructive/10 text-destructive",
};

function Badge({ tone = "neutral", children }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center whitespace-nowrap rounded-full px-2 text-[12px] font-semibold leading-5",
        BADGE_TONES[tone] || BADGE_TONES.neutral,
      )}
    >
      {children}
    </span>
  );
}

function statusTone(status) {
  if (status === "pending" || status === "processing") return "warning";
  if (status === "shipped" || status === "confirmed") return "accent";
  if (status === "delivered" || status === "completed") return "success";
  if (status === "cancelled" || status === "returned" || status === "refunded") return "danger";
  return "neutral";
}

/** The one badge a queue row earns, as in the approved model: how the
 * order leaves / where its cash is — never its status, which the stage
 * rail already says. Fully-paid delivery orders earn no badge. */
function rowBadge(order, isAr, stageId) {
  if (isCounterSale(order)) return { tone: "neutral", text: label(CHANNEL_LABELS.pos, isAr) };
  if (moneyCents(order.refund_due) > 0) {
    return { tone: "danger", text: isAr ? "استرداد مستحق" : "Refund due" };
  }
  if (stageId === "problem" || ["returned", "refunded", "cancelled"].includes(order.status)) {
    return { tone: "danger", text: isAr ? "مشكلة" : "Problem" };
  }
  if (moneyCents(order.cod_awaiting_settlement) > 0) {
    return { tone: "warning", text: isAr ? "COD لم يُورَّد" : "COD not settled" };
  }
  if (isPickup(order)) return { tone: "accent", text: isAr ? "استلام فرع" : "Branch pickup" };
  if (moneyCents(order.remaining) > 0) return { tone: "neutral", text: "COD" };
  return null;
}

export default function Orders() {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { activeApp } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const stageId = resolveStage(searchParams);
  const stage = ORDER_STAGES.find((entry) => entry.id === stageId);
  const selectedId = searchParams.get("order");
  // No fulfilment/sort controls (approved model: search only). The
  // queue order is the workflow's: oldest waiting first, "all" newest.
  const sort = stageId === "all" ? "newest" : "oldest";

  const [query, setQuery] = useState(searchParams.get("q") || "");
  const [debouncedQuery, setDebouncedQuery] = useState(query.trim());
  const [orders, setOrders] = useState(null);
  const [nextCursor, setNextCursor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [listError, setListError] = useState(null);
  const [stages, setStages] = useState(null);
  const [stagesError, setStagesError] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [reloadTick, setReloadTick] = useState(0);
  const [printKind, setPrintKind] = useState(null);

  const [detail, setDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(null);
  const [detailTick, setDetailTick] = useState(0);
  const [busy, setBusy] = useState(null);
  const busyRef = useRef(false);
  const [actionError, setActionError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [access, setAccess] = useState(null);
  const listTokenRef = useRef(0);
  const queueDirtyRef = useRef(false);
  const selectedIdRef = useRef(null);
  selectedIdRef.current = selectedId;
  // Which queue (stage+search) the loaded rows belong
  // to. Rows from a previous key never paint, print or export under a
  // new heading while the new queue loads.
  const [rowsKey, setRowsKey] = useState(null);
  const lastWrittenQueryRef = useRef(null);

  const canWrite = mayWriteOrders(access);
  const canMoney = mayHandleOrderMoney(access);
  const canPii = mayReadPii(access);
  // Fail closed: until the permission read answers, no action buttons.
  const accessKnown = Boolean(access) && !access.unknown;
  const knownNonApparel = activeApp?.vertical && activeApp.vertical !== "apparel";

  useEffect(() => {
    let live = true;
    loadSettingsAccess()
      .then((answer) => live && setAccess(answer))
      .catch(() => live && setAccess({ unknown: true }));
    return () => {
      live = false;
    };
  }, []);

  // Search lives in the URL, debounced, so a queue can be shared and
  // the back button returns to the same search.
  useEffect(() => {
    const id = window.setTimeout(() => {
      const value = query.trim();
      setDebouncedQuery(value);
      lastWrittenQueryRef.current = value;
      setSearchParams(
        (previous) => {
          if ((previous.get("q") || "") === value) return previous;
          const next = new URLSearchParams(previous);
          if (value) next.set("q", value);
          else next.delete("q");
          return next;
        },
        { replace: true },
      );
    }, 300);
    return () => window.clearTimeout(id);
  }, [query, setSearchParams]);

  // Back/forward (or a shared link) changes ?q= outside the input:
  // sync the input to it, without the debounce loop overwriting what
  // staff are typing — our own writes are recognised and ignored.
  const urlQuery = searchParams.get("q") || "";
  useEffect(() => {
    if (urlQuery === lastWrittenQueryRef.current) return;
    setQuery((current) => (current.trim() === urlQuery ? current : urlQuery));
  }, [urlQuery]);

  const queueKey = [stageId, debouncedQuery].join("|");
  const visibleOrders = rowsKey === queueKey ? orders : null;

  const listPath = useCallback(
    (cursor) => {
      const params = new URLSearchParams({
        stage: stageId,
        sort,
        limit: String(PAGE_LIMIT),
      });
      if (debouncedQuery) params.set("q", debouncedQuery);
      if (cursor) params.set("cursor", cursor);
      return `/orders?${params.toString()}`;
    },
    [stageId, sort, debouncedQuery],
  );

  const loadStages = useCallback(() => {
    return api("/orders/stages")
      .then((answer) => {
        setStages(answer || null);
        setStagesError(false);
        setLastUpdated(new Date());
      })
      .catch(() => setStagesError(true));
  }, []);

  useEffect(() => {
    if (knownNonApparel) return undefined;
    let live = true;
    listTokenRef.current += 1;
    setLoading(true);
    api(listPath(null))
      .then((response) => {
        if (!live) return;
        setOrders(response?.items || []);
        setRowsKey(queueKey);
        setNextCursor(response?.next_cursor || null);
        setListError(null);
        setLastUpdated(new Date());
      })
      .catch((error) => {
        if (!live) return;
        // Keep the rows already on screen: a failed refresh must not
        // blank a queue staff are working from.
        setListError(
          describeError(
            error,
            isAr,
            "تعذر تحميل قائمة الطلبات.",
            "Could not load the orders list.",
          ),
        );
      })
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [knownNonApparel, listPath, queueKey, reloadTick, isAr]);

  useEffect(() => {
    if (knownNonApparel) return undefined;
    loadStages();
    // A new order should not wait for a manual refresh to exist: the
    // realtime frame refreshes counts+queue at a floored rate, and the
    // 60s poll is only the fallback for a dropped stream — never while
    // the tab is hidden (perf majors 2026-12-25).
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") loadStages();
    }, 60000);
    const unsubscribe = subscribeRealtime(
      ["order.events"],
      () => {
        if (document.visibilityState !== "visible") return;
        loadStages();
        if (!selectedIdRef.current) setReloadTick((tick) => tick + 1);
        else queueDirtyRef.current = true;
      },
      { minIntervalMs: 3000 },
    );
    return () => {
      window.clearInterval(id);
      unsubscribe();
    };
  }, [knownNonApparel, loadStages, reloadTick]);

  const loadDetail = useCallback(async (orderId) => {
    // One combined read (order+payments+shipments+history): the four
    // parallel calls each re-authed and re-read the order, and every
    // action paid them again (perf majors 2026-12-25).
    const answer = await api(`/orders/${orderId}/detail`);
    return {
      order: answer.order,
      payments: answer.payments || [],
      shipments: answer.shipments || [],
      history: answer.history || [],
      sectionErrors: { payments: false, shipments: false, history: false },
    };
  }, []);

  useEffect(() => {
    if (!selectedId || knownNonApparel) {
      setDetail(null);
      setDetailError(null);
      return undefined;
    }
    let live = true;
    setDetailLoading(true);
    loadDetail(selectedId)
      .then((answer) => {
        if (!live) return;
        setDetail(answer);
        setDetailError(null);
      })
      .catch((error) => {
        if (!live) return;
        setDetailError(
          describeError(
            error,
            isAr,
            "تعذر تحميل تفاصيل الطلب.",
            "Could not load the order details.",
          ),
        );
      })
      .finally(() => live && setDetailLoading(false));
    return () => {
      live = false;
    };
  }, [selectedId, knownNonApparel, loadDetail, detailTick, isAr]);

  // GET /orders/stages: {stages: {confirm, pick, ship, cod, problem,
  // all}, cod_awaiting_settlement, cod_awaiting_settlement_by_currency}.
  const counts = stages?.stages || {};
  const workCount = ["confirm", "pick", "ship", "cod", "problem"].reduce(
    (sum, id) => sum + (Number(counts[id]) || 0),
    0,
  );
  const selectedRow = useMemo(
    () => (orders || []).find((row) => row.id === selectedId) || null,
    [orders, selectedId],
  );

  function updateParams(patch, { replace = true } = {}) {
    const next = new URLSearchParams(searchParams);
    Object.entries(patch).forEach(([key, value]) => {
      if (value) next.set(key, value);
      else next.delete(key);
    });
    next.delete("tab");
    setSearchParams(next, { replace });
  }

  const openOrder = useCallback((orderId) => {
    setActionError(null);
    setNotice(null);
    setSearchParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        next.set("order", orderId);
        next.delete("tab");
        return next;
      },
      { replace: false },
    );
    window.scrollTo({ top: 0 });
  }, [setSearchParams]);

  function closeOrder() {
    setActionError(null);
    setNotice(null);
    if (queueDirtyRef.current) {
      queueDirtyRef.current = false;
      setReloadTick((tick) => tick + 1);
    }
    updateParams({ order: null }, { replace: false });
  }

  async function loadMore() {
    if (!nextCursor || loadingMore || rowsKey !== queueKey) return;
    const token = listTokenRef.current;
    setLoadingMore(true);
    try {
      const response = await api(listPath(nextCursor));
      // The stage/search changed while this page was in flight: its
      // rows belong to a queue that is no longer on screen.
      if (token !== listTokenRef.current) return;
      setOrders((previous) => [...(previous || []), ...(response?.items || [])]);
      setNextCursor(response?.next_cursor || null);
      setListError(null);
    } catch (error) {
      setListError(
        describeError(
          error,
          isAr,
          "تعذر تحميل المزيد من الطلبات.",
          "Could not load more orders.",
        ),
      );
    } finally {
      setLoadingMore(false);
    }
  }

  /**
   * Run one server mutation, then re-read detail, queue and counts.
   * The mutation and the re-read are judged separately: a mutation the
   * server accepted is a success even when the re-read then fails —
   * staff are told to reload, never that nothing changed.
   */
  async function act(key, run, successAr, successEn) {
    // Synchronous ref guard: two submits in one tick both see busy=null
    // in state, so state alone let a double submit post money twice.
    if (busyRef.current) return false;
    // Never act on a detail that belongs to another order.
    if (selectedId && detail && detail.order?.id !== selectedId) return false;
    busyRef.current = true;
    setBusy(key);
    setActionError(null);
    setNotice(null);
    try {
      await run();
    } catch (error) {
      setActionError(
        describeError(
          error,
          isAr,
          "تعذر تنفيذ الإجراء. لم يتغير شيء.",
          "The action failed. Nothing changed.",
        ),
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
      busyRef.current = false;
      setBusy(null);
      return false;
    }
    // The queue is not on screen behind the detail: reloading list +
    // stages now (2 requests) only to throw them away on the next
    // action was waste. Mark dirty; closeOrder refreshes once.
    if (selectedId) queueDirtyRef.current = true;
    else setReloadTick((tick) => tick + 1);
    try {
      if (selectedId) setDetail(await loadDetail(selectedId));
      setNotice(isAr ? successAr : successEn);
    } catch {
      setNotice(
        isAr
          ? `${successAr} بس تعذر تحديث الشاشة — حدّث الصفحة عشان تشوف أحدث حالة.`
          : `${successEn} But the screen could not refresh — reload to see the latest state.`,
      );
    } finally {
      busyRef.current = false;
      setBusy(null);
    }
    return true;
  }

  function exportCsv() {
    const rows = visibleOrders || [];
    if (!rows.length) return;
    const blob = new Blob([`﻿${queueCsv(rows, isAr)}`], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `orders-${stageId}-loaded-${rows.length}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  function printSection(kind) {
    setPrintKind(kind);
    window.setTimeout(() => window.print(), 50);
  }

  // After printing, forget the section: a later Ctrl+P must not
  // resurrect a stale queue/label the page no longer shows.
  useEffect(() => {
    const clear = () => setPrintKind(null);
    window.addEventListener("afterprint", clear);
    return () => window.removeEventListener("afterprint", clear);
  }, []);

  // White page surface, full-bleed over the shell's grey canvas and
  // padding; the inner column re-adds the voice-circle gutter.
  const pageShell =
    "relative flex min-h-0 flex-1 flex-col bg-white text-foreground print:m-0";
  const pageInner = "flex min-h-0 w-full flex-1 flex-col print:p-0";

  if (knownNonApparel) {
    return (
      <div dir={isAr ? "rtl" : "ltr"} className={pageShell}>
        <div className={pageInner}>
          <h1 className="text-[20px] font-bold leading-[28px]">{isAr ? "الطلبات" : "Orders"}</h1>
          <p className="mt-2 max-w-2xl text-[14px] leading-[22px] text-muted-foreground">
            {isAr
              ? "صفحة متابعة الطلبات وتجهيزها وشحنها متاحة حاليًا لتطبيق الملابس. مبيعات متجرك ما تزال في سجل مبيعات الكاشير."
              : "The order follow-up, preparation and shipping page is currently available for the apparel app. Your shop's sales remain in the cashier sales log."}
          </p>
          <Link to="/cashier/sales" className={cn(btnPrimary, "mt-4")}>
            {isAr ? "فتح سجل المبيعات" : "Open the sales log"}
          </Link>
        </div>
      </div>
    );
  }

  // A detail whose order id is not the selected one is stale (the URL
  // moved first): treat it as still loading — never paint or act on it.
  const detailMatches = Boolean(detail?.order) && detail.order.id === selectedId;
  const detailOrder = detailMatches
    ? { ...selectedRow, ...detail.order, customer_name: detail.order.customer_name ?? selectedRow?.customer_name, customer_phone: detail.order.customer_phone ?? selectedRow?.customer_phone, conversation_id: detail.order.conversation_id ?? selectedRow?.conversation_id, customer_id: detail.order.customer_id ?? selectedRow?.customer_id }
    : null;

  // The shell keeps the document dir=ltr (sidebar fixed left); this
  // page's content is Arabic RTL, first elements from the right, so
  // the page root carries the direction (same as Notifications).
  return (
    <div dir={isAr ? "rtl" : "ltr"} className={pageShell}>
      <div
        data-testid={selectedId ? "orders-detail-scroll" : undefined}
        className={cn(
          pageInner,
          "print:hidden",
          // The queue is a no-scroll command page (its list scrolls
          // internally), but the detail is a long page inside the
          // viewport-height, overflow-hidden shell: without its own
          // scroll region everything below the fold was clipped
          // with no way to reach it (HAMED live, 2026-12-25).
          selectedId && "scrollbar-thin overflow-y-auto pb-8",
        )}
      >
        {selectedId ? (
          <OrderDetailPage
            key={selectedId}
            orderId={selectedId}
            stageLabel={(() => {
              const backStage =
                (stageId === "all" || (!searchParams.has("stage") && !searchParams.has("tab"))) &&
                detailOrder
                  ? ORDER_STAGES.find((entry) => entry.id === stageForOrder(detailOrder))
                  : stage;
              return isAr ? backStage.labelAr : backStage.labelEn;
            })()}
            detail={detailMatches ? { ...detail, order: detailOrder } : null}
            loading={detailLoading || Boolean(detail && !detailMatches && !detailError)}
            error={detailMatches || !detail ? detailError : null}
            isAr={isAr}
            canWrite={canWrite}
            canMoney={canMoney}
            canPii={canPii}
            accessKnown={accessKnown}
            busy={busy}
            actionError={actionError}
            notice={notice}
            act={act}
            onBack={closeOrder}
            onRetry={() => setDetailTick((tick) => tick + 1)}
            onPrint={printSection}
            onExportCsv={exportCsv}
            csvCount={visibleOrders?.length || 0}
          />
        ) : (
          <>
            {/* Header, exactly as the approved model: title + live
                subline, search, and the one primary action. No
                refresh/print/CSV toolbar — print and CSV live in the
                order detail (SPEC §8/§19). */}
            <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2">
              <div className="min-w-0">
                <h1 className="text-[24px] font-bold leading-8">
                  {isAr ? "الطلبات" : "Orders"}
                </h1>
                <p className={secondary} aria-live="polite">
                  {stages
                    ? isAr
                      ? `طابور شغل اليوم${lastUpdated ? ` · آخر تحديث ${formatOrderTime(lastUpdated.toISOString(), isAr)}` : ""} · التوقيت بتوقيت القاهرة`
                      : `Today's work queue${lastUpdated ? ` · updated ${formatOrderTime(lastUpdated.toISOString(), isAr)}` : ""} · Cairo time`
                    : stagesError
                      ? isAr
                        ? "تعذر تحميل عدّادات المراحل — الطابور نفسه يعمل."
                        : "Stage counts could not load — the queue itself works."
                      : isAr
                        ? "جارٍ تحميل طابور اليوم…"
                        : "Loading today's queue…"}
                </p>
              </div>
              <div className="relative ms-auto w-full min-w-[220px] sm:w-[340px]">
                <Search
                  className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden="true"
                />
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  type="search"
                  aria-label={
                    accessKnown && !canPii
                      ? isAr
                        ? "ابحث برقم الطلب أو اسم العميل"
                        : "Search by order number or customer name"
                      : isAr
                        ? "ابحث برقم الطلب أو العميل أو الموبايل"
                        : "Search by order number, customer or phone"
                  }
                  placeholder={
                    accessKnown && !canPii
                      ? isAr
                        ? "ابحث برقم الطلب أو اسم العميل"
                        : "Search by order or customer name"
                      : isAr
                        ? "ابحث برقم الطلب أو العميل أو الموبايل"
                        : "Search by order, customer or phone"
                  }
                  className={cn(inputClass, "ps-9 pe-9")}
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => setQuery("")}
                    aria-label={isAr ? "مسح البحث" : "Clear search"}
                    className={cn(
                      "absolute end-1 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-full text-muted-foreground hover:bg-muted",
                      focusRing,
                    )}
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                  </button>
                )}
              </div>
              {/* New orders are created from a conversation today
                  (no manual-create form exists yet), so the model's
                  primary action goes where creation actually lives. */}
              <Link
                to="/inbox"
                className={cn(btnPrimary, "shrink-0")}
              >
                {/* Span: a global link-colour rule overrides the
                    utility on the <a> itself in this theme. */}
                <span className="inline-flex items-center gap-1.5 text-primary-foreground">
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  {isAr ? "طلب من محادثة" : "Order from a conversation"}
                </span>
              </Link>
            </header>

            {/* One connected stage rail — the workflow, not KPI cards. */}
            <nav
              className="mt-4 flex shrink-0 overflow-x-auto rounded-[12px] border border-border bg-card"
              aria-label={isAr ? "مراحل الطلبات" : "Order stages"}
            >
              {ORDER_STAGES.map((entry, index) => {
                const active = entry.id === stageId;
                const count = counts[entry.id];
                return (
                  <button
                    key={entry.id}
                    type="button"
                    data-testid={`orders-stage-${entry.id}`}
                    aria-current={active ? "page" : undefined}
                    onClick={() =>
                      updateParams({ stage: entry.id })
                    }
                    className={cn(
                      // Segment width follows its label so every stage
                      // name stays on one line and counts align; equal
                      // segments wrapped long labels to 2-3 lines.
                      "min-w-[96px] px-3 py-3 text-start transition-colors hover:bg-muted/60",
                      {
                        confirm: "flex-[1.2]",
                        pick: "flex-[1.2]",
                        ship: "flex-[0.95]",
                        cod: "flex-[1.05]",
                        problem: "flex-[1.4]",
                        all: "flex-[0.6]",
                      }[entry.id] || "flex-1",
                      index > 0 && "border-s border-border",
                      active && "bg-accent-soft/60 shadow-[inset_0_-3px_0_hsl(var(--primary))]",
                      entry.id === "problem" && active && "bg-destructive/5 shadow-[inset_0_-3px_0_hsl(var(--destructive))]",
                      focusRing,
                    )}
                  >
                    <span className="flex items-center gap-2 text-[14px] font-semibold leading-[22px]">
                      <span
                        aria-hidden="true"
                        className={cn(
                          "h-2.5 w-2.5 shrink-0 rounded-full",
                          active
                            ? entry.id === "problem"
                              ? "bg-destructive"
                              : "bg-primary"
                            : "bg-border",
                        )}
                      />
                      <span className="min-w-0 truncate whitespace-nowrap">
                        {isAr ? entry.labelAr : entry.labelEn}
                      </span>
                    </span>
                    <span
                      className={cn(
                        // Number-first run: the shell's global
                        // unicode-bidi:plaintext would left-align it
                        // inside the RTL page; normal keeps it at the
                        // inline start under the label.
                        "mt-0.5 flex items-baseline gap-1.5 text-[24px] font-bold leading-8 tabular-nums [unicode-bidi:normal]",
                        entry.id === "problem" && Number(count) > 0 && "text-destructive",
                      )}
                    >
                      {count === undefined || count === null ? "—" : count}
                      <span className="text-[12px] font-normal leading-[18px] text-muted-foreground">
                        {isAr ? "طلب" : "orders"}
                      </span>
                    </span>
                  </button>
                );
              })}
            </nav>

            {listError && (
              <div
                role="alert"
                className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-[14px] leading-[22px] text-destructive"
              >
                <span>
                  <ErrorText error={listError} />
                  {visibleOrders?.length
                    ? isAr
                      ? " — الصفوف المعروضة هي آخر نسخة وصلت."
                      : " — the rows shown are the last version received."
                    : ""}
                </span>
                <button
                  type="button"
                  onClick={() => setReloadTick((tick) => tick + 1)}
                  className="shrink-0 font-semibold underline"
                >
                  {isAr ? "إعادة المحاولة" : "Retry"}
                </button>
              </div>
            )}

            {/* Queue. The card stretches only when rows need the
                height to scroll in; loading and empty size to their
                content instead of stretching a void to full height
                (HAMED 2026-12-25). The stage rail above is the only
                place stage names appear — no repeated title here,
                just the stage's working hint. */}
            <section
              data-testid="orders-queue"
              className={cn(
                "mt-3 flex min-h-0 flex-col rounded-[12px] border border-border bg-card transition-opacity",
                visibleOrders?.length ? "flex-1" : "shrink-0",
                loading && visibleOrders !== null && "opacity-60",
              )}
              aria-busy={loading || undefined}
              aria-label={isAr ? "طابور الطلبات" : "Orders queue"}
            >
              <div className="flex flex-wrap items-baseline gap-x-3 border-b border-border px-4 py-2.5 sm:px-6">
                <span data-testid="orders-queue-hint" className={secondary}>
                  {stage.id === "confirm" && accessKnown && !canPii
                    ? isAr
                      ? "أكّد من محادثة العميل في الرسائل — الرقم والعنوان محجوبين عن حسابك"
                      : "Confirm from the customer conversation in the inbox — phone and address are withheld from your account"
                    : STAGE_HINTS[stage.id]?.[isAr ? 0 : 1] ||
                      (isAr ? stage.hintAr : stage.hintEn)}
                </span>
                {/* The server's COD-awaiting total, displayed — it was
                    fetched with the stage counts and never shown, so
                    courier-held cash had no figure anywhere. */}
                {stages &&
                  Object.entries(stages.cod_awaiting_settlement_by_currency || {}).some(
                    ([, amount]) => moneyCents(amount) > 0,
                  ) && (
                    <span
                      data-testid="orders-cod-awaiting-total"
                      className="ms-auto text-[12px] font-semibold leading-[18px] text-warning"
                    >
                      {isAr ? "مع المناديب لسه ما اتورّدش: " : "With couriers, not yet settled: "}
                      {Object.entries(stages.cod_awaiting_settlement_by_currency || {})
                        .filter(([, amount]) => moneyCents(amount) > 0)
                        .map(([currency, amount]) =>
                          formatCurrency(Number(amount), false, currency),
                        )
                        .join(" · ")}
                    </span>
                  )}
              </div>
              {visibleOrders === null ? (
                <div className="space-y-3 overflow-hidden p-4 sm:p-6" aria-busy="true">
                  {[0, 1, 2, 3].map((row) => (
                    <Skeleton key={row} className="h-16 w-full" />
                  ))}
                </div>
              ) : visibleOrders.length === 0 ? (
                <QueueEmpty
                  isAr={isAr}
                  stage={stage}
                  query={debouncedQuery}
                  firstDay={
                    stageId === "confirm" &&
                    !debouncedQuery &&
                    stages !== null &&
                    workCount === 0 &&
                    Number(counts.all || 0) === 0
                  }
                  onClearSearch={() => setQuery("")}
                  counts={counts}
                  onSelectStage={(id) => updateParams({ stage: id })}
                />
              ) : (
                <ul className="scrollbar-thin min-h-0 flex-1 divide-y divide-border overflow-y-auto">
                  {visibleOrders.map((order) => (
                    <QueueRow
                      key={order.id}
                      order={order}
                      isAr={isAr}
                      stageId={stageId}
                      onOpen={openOrder}
                    />
                  ))}
                </ul>
              )}

              {visibleOrders !== null && visibleOrders.length > 0 && nextCursor && (
                <div className="flex flex-wrap items-center gap-3 border-t border-border px-4 py-3 sm:px-6">
                  <span className={secondary}>
                    {isAr
                      ? `معروض ${visibleOrders.length} طلب — في طلبات تانية لسه ما اتحمّلتش`
                      : `Showing ${visibleOrders.length} orders — more are not loaded yet`}
                  </span>
                  <button
                    type="button"
                    onClick={loadMore}
                    disabled={loadingMore}
                    className={cn(btnGhost, "ms-auto")}
                  >
                    {loadingMore && (
                      <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    )}
                    {isAr ? "تحميل المزيد" : "Load more"}
                  </button>
                </div>
              )}
            </section>
          </>
        )}
      </div>

      <PrintableSection
        kind={printKind}
        isAr={isAr}
        stage={stage}
        rows={visibleOrders || []}
        detail={detailMatches ? { ...detail, order: detailOrder } : null}
      />
    </div>
  );
}

function QueueEmpty({ isAr, stage, query, firstDay, onClearSearch, counts, onSelectStage }) {
  // Compact centred message only. The stage rail above is the
  // workflow; repeating it as cards (and workflow filler cards)
  // under the empty state was duplication HAMED rejected
  // 2026-12-25.
  const allCount = Number(counts?.all || 0);
  let title;
  let body;
  let action = null;
  if (query) {
    title = isAr ? "مفيش طلبات مطابقة للبحث" : "No orders match this search";
    body = isAr
      ? `لا نتيجة عن «${query}» في مرحلة ${stage.labelAr}. جرّب رقم أو اسم أو موبايل تاني، أو ابحث في «الكل».`
      : `Nothing for “${query}” in ${stage.labelEn}. Try another number, name or phone, or search in All.`;
    action = (
      <button type="button" onClick={onClearSearch} className={cn(btnGhost, "mt-4")}>
        {isAr ? "مسح البحث" : "Clear search"}
      </button>
    );
  } else if (firstDay) {
    title = isAr ? "لسه مفيش طلبات" : "No orders yet";
    body = isAr
      ? "أول طلب هيظهر هنا في مرحلة «بانتظار التأكيد» أول ما يوصل من قناة مربوطة، أو لما تسجّله من محادثة في الرسائل."
      : "Your first order will appear here under Awaiting confirmation as soon as it arrives from a connected channel, or when you create it from a conversation in the inbox.";
    action = (
      <Link to="/inbox" className={cn(btnGhost, "mt-4")}>
        {isAr ? "فتح الرسائل" : "Open the inbox"}
      </Link>
    );
  } else {
    title = isAr ? `مفيش طلبات في «${stage.labelAr}»` : `Nothing in ${stage.labelEn}`;
    body = isAr
      ? `${stage.hintAr}. لما طلب يوصل المرحلة دي هيظهر هنا، الأقدم أولًا.`
      : `${stage.hintEn}. When an order reaches this stage it will appear here, oldest first.`;
    if (allCount > 0 && stage.id !== "all") {
      action = (
        <button type="button" onClick={() => onSelectStage?.("all")} className={cn(btnGhost, "mt-4")}>
          {isAr ? `عرض كل الطلبات (${allCount})` : `View all orders (${allCount})`}
        </button>
      );
    }
  }
  return (
    <div data-testid="orders-queue-empty" className="px-4 py-6 sm:px-6">
      <div className="mx-auto max-w-md text-center">
        <p className="text-[16px] font-semibold leading-6">{title}</p>
        <p className={cn(secondary, "mx-auto mt-2")}>{body}</p>
        {action}
      </div>
    </div>
  );
}

const QueueRow = React.memo(function QueueRow({ order, isAr, stageId, onOpen }) {
  const badge = rowBadge(order, isAr, stageId);
  const age = ageInfo(order.created_at, isAr, new Date(), stageId);
  const pieces = order.pieces_count ?? order.items_count;
  const money = (value) => formatCurrency(Number(value), false, order.currency);
  const itemsText = itemsSummaryText(order.items_summary);
  // Confirmation is a contact step: the row itself carries the WhatsApp
  // action when the server sent a phone (it only does with pii:read),
  // instead of forcing staff into every detail to start the call.
  const wa = stageId === "confirm" ? whatsappHref(order.customer_phone) : null;
  return (
    <li className="flex items-stretch [content-visibility:auto] [contain-intrinsic-size:auto_76px]">
      <button
        type="button"
        onClick={() => onOpen(order.id)}
        data-testid={`order-row-${order.number}`}
        className={cn(
          "block min-w-0 flex-1 px-4 py-4 text-start transition-colors hover:bg-muted/50 sm:px-6",
          focusRing,
        )}
      >
        {/* Model row, two lines: customer + badge + amount, then
            pieces · place · age. Phone, order number, channel and
            status live in the detail, not in the queue. */}
        <span className="flex items-baseline gap-2">
          <span className="min-w-0 truncate text-[16px] font-semibold leading-6">
            <bdi>{order.customer_name || order.number}</bdi>
          </span>
          {badge && <Badge tone={badge.tone}>{badge.text}</Badge>}
          <span className="ms-auto shrink-0 text-[16px] font-bold leading-6 tabular-nums [unicode-bidi:normal]">
            <bdi>{money(order.grand_total)}</bdi>
          </span>
        </span>
        {itemsText && (
          <span
            data-testid={`order-row-items-${order.number}`}
            className="mt-0.5 block truncate text-[13px] leading-5 text-foreground/80"
            title={itemsText}
          >
            <bdi>{itemsText}</bdi>
            {Number(order.items_count) > (order.items_summary?.length || 0) && (
              <span className="text-muted-foreground">
                {" "}+{Number(order.items_count) - (order.items_summary?.length || 0)}
              </span>
            )}
          </span>
        )}
        <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] leading-[18px] text-muted-foreground">
          {pieces !== undefined && pieces !== null && (
            <span>
              {pieces} {isAr ? "قطعة" : "pieces"} ·
            </span>
          )}
          <span>{placeLabel(order, isAr)}</span>
          {age.text && (
            <span className={cn("font-semibold", age.late && "text-destructive")}>
              {age.text}
            </span>
          )}
          {isCounterSale(order) && (
            <span>· {isAr ? "لا إجراء مطلوب" : "No action needed"}</span>
          )}
          {/* The money this row still needs, in the row — a COD queue
              that hides remaining/awaiting sends staff into every
              order to learn whether it needs action. */}
          {!isCounterSale(order) && moneyCents(order.refund_due) > 0 && (
            <span className="font-semibold text-destructive">
              · {isAr ? "استرداد مستحق" : "Refund due"}{" "}
              <bdi className="tabular-nums">{money(order.refund_due)}</bdi>
            </span>
          )}
          {!isCounterSale(order) &&
            moneyCents(order.cod_awaiting_settlement) > 0 && (
              <span className="font-semibold text-warning">
                · {isAr ? "مع المندوب" : "With courier"}{" "}
                <bdi className="tabular-nums">{money(order.cod_awaiting_settlement)}</bdi>
              </span>
            )}
          {!isCounterSale(order) &&
            moneyCents(order.remaining) > 0 &&
            !["cancelled", "returned", "refunded"].includes(order.status) && (
              <span>
                · {isAr ? "متبقي" : "Remaining"}{" "}
                <bdi className="tabular-nums">{money(order.remaining)}</bdi>
              </span>
            )}
        </span>
      </button>
      {wa && (
        <a
          href={wa}
          target="_blank"
          rel="noreferrer"
          data-testid={`order-row-whatsapp-${order.number}`}
          title={isAr ? "تأكيد واتساب مع العميل" : "Confirm with the customer on WhatsApp"}
          aria-label={isAr ? `واتساب ${order.customer_name || order.number}` : `WhatsApp ${order.customer_name || order.number}`}
          className={cn(
            "grid w-12 shrink-0 place-items-center text-muted-foreground transition-colors hover:bg-primary/10 hover:text-primary",
            focusRing,
          )}
        >
          <MessageCircle className="h-5 w-5" aria-hidden="true" />
        </a>
      )}
    </li>
  );
});

/* ------------------------------------------------------------------ */
/* Order detail: a full page inside the page, never a drawer.          */
/* Mounted with key={orderId} so no form state can leak between        */
/* orders; settlement/refund state is additionally keyed per payment.  */
/* ------------------------------------------------------------------ */

function OrderDetailPage({
  orderId,
  stageLabel,
  detail,
  loading,
  error,
  isAr,
  canWrite,
  canMoney,
  canPii,
  accessKnown,
  busy,
  actionError,
  notice,
  act,
  onBack,
  onRetry,
  onPrint,
  onExportCsv,
  csvCount,
}) {
  const BackIcon = isAr ? ArrowRight : ArrowLeft;
  const backButton = (
    <button
      type="button"
      onClick={onBack}
      disabled={Boolean(busy)}
      className={cn(
        "-ms-3 inline-flex h-9 items-center gap-2 rounded-[8px] px-3 text-[14px] font-semibold leading-[22px] text-primary transition-colors hover:bg-accent-soft disabled:cursor-not-allowed disabled:opacity-50",
        focusRing,
      )}
    >
      <BackIcon className="h-4 w-4" aria-hidden="true" />
      {isAr ? `الطلبات · ${stageLabel}` : `Orders · ${stageLabel}`}
    </button>
  );

  if (!detail && loading) {
    return (
      <div aria-busy="true">
        {backButton}
        <div className="mt-4 space-y-3">
          <Skeleton className="h-8 w-56" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      </div>
    );
  }
  if (!detail) {
    return (
      <div>
        {backButton}
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-[14px] leading-[22px] text-destructive"
        >
          {error ? (
            <ErrorText error={error} />
          ) : (
            <span>{isAr ? "تعذر تحميل الطلب." : "Could not load the order."}</span>
          )}
          <button type="button" onClick={onRetry} className="shrink-0 font-semibold underline">
            {isAr ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <OrderDetailBody
      key={orderId}
      backButton={backButton}
      detail={detail}
      isAr={isAr}
      canWrite={canWrite}
      canMoney={canMoney}
      canPii={canPii}
      accessKnown={accessKnown}
      busy={busy}
      actionError={actionError}
      notice={notice}
      act={act}
      onPrint={onPrint}
      onExportCsv={onExportCsv}
      csvCount={csvCount}
      onRetry={onRetry}
    />
  );
}

function OrderDetailBody({
  backButton,
  detail,
  isAr,
  canWrite,
  canMoney,
  accessKnown,
  busy,
  actionError,
  notice,
  act,
  onPrint,
  onExportCsv,
  csvCount,
  onRetry,
}) {
  const { order, payments, shipments, history, sectionErrors } = detail;
  const counterSale = isCounterSale(order);
  const pickup = isPickup(order);
  const money = useCallback(
    (value) => formatCurrency(Number(value), false, order.currency),
    [order.currency],
  );

  const remainingCents =
    order.remaining !== undefined && order.remaining !== null
      ? moneyCents(order.remaining)
      : moneyCents(order.grand_total) - moneyCents(order.net_collected);
  const collectableCents = Math.max(remainingCents, 0);
  const overpaidCents =
    order.overpaid !== undefined && order.overpaid !== null
      ? moneyCents(order.overpaid)
      : Math.max(moneyCents(order.net_collected) - moneyCents(order.grand_total), 0);
  const awaitingPayments = payments.filter(
    (payment) => payment.method === "cod" && payment.status === "authorized",
  );
  const cod = codStages({
    remaining: centsMoney(collectableCents),
    cod_awaiting_settlement:
      order.cod_awaiting_settlement ??
      centsMoney(
        awaitingPayments.reduce((sum, payment) => sum + moneyCents(payment.amount), 0),
      ),
    cod_settled:
      order.cod_settled ??
      centsMoney(
        payments
          .filter((payment) => payment.method === "cod" && payment.status === "captured")
          .reduce((sum, payment) => sum + moneyCents(payment.amount), 0),
      ),
    cod_refunded:
      order.cod_refunded ??
      centsMoney(
        payments
          .filter((payment) => payment.method === "cod")
          .reduce((sum, payment) => sum + moneyCents(payment.refunded), 0),
      ),
  });
  // Head of the retry chain: a shipment no other shipment names as parent.
  const latestShipment =
    shipments.find(
      (shipment) =>
        !shipments.some((other) => other.parent_shipment_id === shipment.id),
    ) ||
    shipments[shipments.length - 1] ||
    null;
  const action = nextAction({
    ...order,
    remaining: centsMoney(collectableCents),
    cod_awaiting_settlement: centsMoney(cod.awaiting),
    latest_shipment_status: latestShipment?.status,
  });
  const age = ageInfo(order.created_at, isAr);

  // Form state. This component is keyed by order id, so every field
  // below starts empty/default for each order — nothing carries over.
  // Picking is saved server-side (item 17): start from the order's own
  // picked quantities, and every tick writes back before it counts.
  const [picked, setPicked] = useState(
    () =>
      new Set(
        (order.items || [])
          .filter((item) => Number(item.picked_quantity || 0) >= Number(item.quantity || 0))
          .map((item) => item.id),
      ),
  );
  const [failureReason, setFailureReason] = useState("refused");
  const [retryCarrier, setRetryCarrier] = useState("");
  const [retryTracking, setRetryTracking] = useState("");
  const [feeAmount, setFeeAmount] = useState("");
  const [feeCollected, setFeeCollected] = useState("");
  const [feeMethod, setFeeMethod] = useState("cod");
  const [feeWaive, setFeeWaive] = useState(false);
  const [feeCollectAmount, setFeeCollectAmount] = useState("");
  const [returnMode, setReturnMode] = useState("return");
  const [returnQtys, setReturnQtys] = useState({});
  const [replacementVariants, setReplacementVariants] = useState({});
  const [variantOptions, setVariantOptions] = useState({});
  const [exchangeShipping, setExchangeShipping] = useState("");
  // One Idempotency-Key per money intention: a retry after a lost reply
  // replays server-side instead of posting the money twice; editing the
  // amount/body mints a fresh key by fingerprint.
  const moneyKeysRef = useRef(null);
  if (!moneyKeysRef.current) moneyKeysRef.current = createIntentKeys("orders-money");
  const moneyPost = (slot, path, body, after) => async () => {
    const answer = await api(path, {
      method: "POST",
      body,
      headers: { "Idempotency-Key": moneyKeysRef.current.take(slot, body) },
    });
    moneyKeysRef.current.done(slot);
    after?.(answer);
    return answer;
  };
  const [carrier, setCarrier] = useState("");
  const [tracking, setTracking] = useState("");
  const [shipNote, setShipNote] = useState("");
  const [codAmount, setCodAmount] = useState("");
  const [codRef, setCodRef] = useState("");
  const [settleAmounts, setSettleAmounts] = useState({});
  const [settleRefs, setSettleRefs] = useState({});
  const [payMethod, setPayMethod] = useState("cash");
  const [payAmount, setPayAmount] = useState("");
  const [payRef, setPayRef] = useState("");
  const [refundAmounts, setRefundAmounts] = useState({});
  const [refundReasons, setRefundReasons] = useState({});
  const [openRefundId, setOpenRefundId] = useState(null);
  const [confirmingCancel, setConfirmingCancel] = useState(false);
  const [confirmingReturn, setConfirmingReturn] = useState(false);
  const [returnReason, setReturnReason] = useState("customer_return");
  const [confirmingShipmentExit, setConfirmingShipmentExit] = useState(null);
  const [editingAddress, setEditingAddress] = useState(false);
  const [addressForm, setAddressForm] = useState(null);
  const [messageOpen, setMessageOpen] = useState(false);
  const [formError, setFormError] = useState(null);
  const [confirmingPickup, setConfirmingPickup] = useState(false);
  // Manual "received" money beside a live COD door stays collapsed
  // behind an explicit separation, with an in-shop attestation.
  const [manualOpen, setManualOpen] = useState(false);
  const [inShopAttested, setInShopAttested] = useState(false);
  // After a successful money action the form's amount is cleared, not
  // refilled with the new remaining by the defaulting effect below.
  const suppressAmountDefaultRef = useRef({ cod: false, pay: false });

  // Amount defaults follow the server's picture after each re-read;
  // typed references/carrier are left alone.
  useEffect(() => {
    if (suppressAmountDefaultRef.current.cod) {
      suppressAmountDefaultRef.current.cod = false;
      setCodAmount("");
    } else {
      setCodAmount(collectableCents > 0 ? centsMoney(collectableCents) : "");
    }
    if (suppressAmountDefaultRef.current.pay) {
      suppressAmountDefaultRef.current.pay = false;
      setPayAmount("");
    } else {
      setPayAmount(collectableCents > 0 ? centsMoney(collectableCents) : "");
    }
  }, [collectableCents, order.version]);
  useEffect(() => {
    setSettleAmounts((previous) => {
      const next = { ...previous };
      awaitingPayments.forEach((payment) => {
        if (next[payment.id] === undefined) next[payment.id] = payment.amount;
      });
      return next;
    });
  }, [payments]);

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

  function scrollToForm(id) {
    const element = document.getElementById(id);
    element?.scrollIntoView({ behavior: "smooth", block: "center" });
    element?.querySelector("input, select, button")?.focus({ preventScroll: true });
  }

  const address = addressFields(order.shipping_address, isAr);
  const showCodStages = !counterSale && !pickup && (cod.collected > 0 || cod.settled > 0);
  // Picking and money are separate grants: fulfilment follows
  // orders:write, money forms follow orders:money. Both fail closed
  // while the permission read is unknown.
  const editable = canWrite && !counterSale;
  const moneyEditable = canMoney && !counterSale;
  const refundDueCents = moneyCents(order.refund_due);
  const awaitingCents = cod.awaiting;
  const receivedCents =
    order.received_in_shop !== undefined && order.received_in_shop !== null
      ? moneyCents(order.received_in_shop)
      : moneyCents(order.net_collected) - awaitingCents;
  const paidCents = moneyCents(order.net_collected);
  // Courier-cash context: parcel out, money still owed at the door.
  const codContext =
    !pickup &&
    ["shipped", "delivered", "completed"].includes(order.status) &&
    collectableCents > 0;

  return (
    <div className="w-full" data-testid="orders-detail-wide">
      {backButton}

      {/* Head: order, customer, ways to reach them. */}
      <div className="mt-2 flex flex-wrap items-start gap-3">
        <div className="min-w-0">
          <h1 className="text-[20px] font-bold leading-[28px] [unicode-bidi:normal]">
            <bdi className="tabular-nums">{order.number}</bdi>
            <span className="font-semibold text-muted-foreground">
              {" · "}
              {counterSale
                ? isAr
                  ? "بيع كاشير في المحل"
                  : "Cashier sale in shop"
                : pickup
                  ? isAr
                    ? "استلام من الفرع"
                    : "Branch pickup"
                  : isAr
                    ? "توصيل"
                    : "Delivery"}
            </span>
          </h1>
          <p className={cn(secondary, "mt-1 flex flex-wrap items-center gap-x-2")}>
            <Badge tone={statusTone(order.status)}>
              {label(STATUS_LABELS[order.status], isAr, order.status)}
            </Badge>
            {counterSale && <Badge>{label(CHANNEL_LABELS.pos, isAr)}</Badge>}
            {order.channel && !counterSale && (
              <span>{label(CHANNEL_LABELS[order.channel], isAr, order.channel)}</span>
            )}
            {order.created_at && (
              <span>
                {formatOrderDate(order.created_at, isAr)} ·{" "}
                {formatOrderTime(order.created_at, isAr)}
                {age.text && (
                  <span className={cn("font-semibold", age.late && "text-destructive")}>
                    {" "}
                    · {age.text}
                  </span>
                )}
              </span>
            )}
          </p>
        </div>
        <div className="ms-auto text-end">
          {order.customer_name ? (
            <Link
              to={order.customer_id ? `/customers?customer=${order.customer_id}` : "/customers"}
              className={cn(
                "text-[16px] font-semibold leading-6 text-primary hover:underline",
                focusRing,
              )}
            >
              <bdi>{order.customer_name}</bdi>
            </Link>
          ) : (
            <span className="text-[16px] font-semibold leading-6">
              {isAr ? "عميل بدون اسم مسجل" : "Customer with no recorded name"}
            </span>
          )}
          <p className={secondary}>
            {order.customer_phone ? (
              <bdi className="tabular-nums">{order.customer_phone}</bdi>
            ) : isAr ? (
              "الهاتف غير ظاهر — إما غير مسجل أو محجوب عن حسابك"
            ) : (
              "Phone not shown — not recorded, or withheld from your account"
            )}
          </p>
          <p className="mt-1 flex flex-wrap justify-end gap-1">
            {order.customer_id && (
              <Link
                to={`/customers?customer=${order.customer_id}`}
                className={cn(
                  "rounded-[8px] px-2 py-1 text-[12px] font-semibold leading-[18px] text-primary hover:bg-accent-soft",
                  focusRing,
                )}
              >
                {isAr ? "ملف العميل" : "Customer profile"}
              </Link>
            )}
            {order.conversation_id && (
              <Link
                to={`/inbox?conversation=${order.conversation_id}`}
                className={cn(
                  "inline-flex items-center gap-1 rounded-[8px] px-2 py-1 text-[12px] font-semibold leading-[18px] text-primary hover:bg-accent-soft",
                  focusRing,
                )}
              >
                <MessageCircle className="h-4 w-4" aria-hidden="true" />
                {isAr ? "المحادثة" : "Conversation"}
              </Link>
            )}
            {!counterSale && (
              <button
                type="button"
                onClick={() => setMessageOpen(true)}
                className={cn(
                  "rounded-[8px] px-2 py-1 text-[12px] font-semibold leading-[18px] text-primary hover:bg-accent-soft",
                  focusRing,
                )}
              >
                {isAr ? "معاينة رسالة للعميل" : "Preview customer message"}
              </button>
            )}
          </p>
        </div>
      </div>

      {!counterSale && <OrderSteps order={order} cod={cod} isAr={isAr} />}

      {notice && (
        <p
          role="status"
          className="mt-4 flex items-center gap-2 rounded-[12px] border border-success/40 bg-success-soft px-4 py-3 text-[14px] font-medium leading-[22px] text-success"
        >
          <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
          {notice}
        </p>
      )}
      {(actionError || formError) && (
        <p
          role="alert"
          className="mt-4 rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-[14px] leading-[22px] text-destructive"
        >
          {actionError ? <ErrorText error={actionError} /> : formError}
        </p>
      )}
      {!accessKnown && !counterSale && (
        <p className="mt-4 rounded-[12px] border border-border bg-muted/50 px-4 py-3 text-[14px] leading-[22px] text-muted-foreground">
          {isAr
            ? "تعذر التحقق من صلاحياتك، فالإجراءات مقفولة لحد ما تتأكد. حدّث الصفحة، ولو استمرت المشكلة كلّم مالك المتجر."
            : "Your permissions could not be verified, so actions stay locked until they are. Reload the page; if it persists, ask the shop owner."}
        </p>
      )}
      {accessKnown && !canWrite && !counterSale && (
        <p className="mt-4 rounded-[12px] border border-border bg-muted/50 px-4 py-3 text-[14px] leading-[22px] text-muted-foreground">
          {isAr
            ? "حسابك يستطيع قراءة الطلبات دون تنفيذ إجراءات عليها. اطلب صلاحية كتابة الطلبات من مالك المتجر."
            : "Your account can read orders but not act on them. Ask the shop owner for the orders write permission."}
        </p>
      )}
      {accessKnown && canWrite && !canMoney && !counterSale && (
        <p className="mt-4 rounded-[12px] border border-border bg-muted/50 px-4 py-3 text-[14px] leading-[22px] text-muted-foreground">
          {isAr
            ? "حسابك يجهّز ويشحن الطلبات، لكن تسجيل الفلوس واستردادها وإلغاء الطلبات يحتاج صلاحية فلوس الطلبات من مالك المتجر."
            : "Your account prepares and ships orders, but recording money, refunds and cancellations need the orders money permission from the shop owner."}
        </p>
      )}
      {refundDueCents > 0 && (
        <p
          role="alert"
          className="mt-4 flex flex-wrap items-center gap-3 rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-[14px] font-medium leading-[22px] text-destructive"
        >
          <span>
            {isAr
              ? `استرداد مستحق للعميل: ${money(centsMoney(refundDueCents))} — الطلب ${order.status === "cancelled" ? "ملغي" : "مرتجع"} والفلوس لسه في المحل.`
              : `Refund due to the customer: ${money(centsMoney(refundDueCents))} — the order is ${order.status} and the money is still in the shop.`}
          </span>
          {moneyEditable && (
            <button
              type="button"
              onClick={() => scrollToForm("order-payment-ledger")}
              className={cn(btnDanger, "ms-auto")}
            >
              {isAr ? "الاسترداد من سجل الدفع" : "Refund from the payment ledger"}
            </button>
          )}
        </p>
      )}

      {!counterSale &&
        ["pending", "confirmed", "processing"].includes(order.status) &&
        (order.gate_blockers || []).length > 0 && (
          <div
            role="alert"
            className="mt-4 rounded-[12px] border border-warning/50 bg-warning-soft/40 px-4 py-3 text-[14px] leading-[22px]"
          >
            <p className="font-semibold">
              {isAr
                ? order.status === "pending"
                  ? "قبل التأكيد لازم:"
                  : "قبل الشحن لازم:"
                : order.status === "pending"
                  ? "Before confirming:"
                  : "Before shipping:"}
            </p>
            <ul className="mt-1 list-inside list-disc">
              {(order.gate_blockers || []).map((code) => (
                <li key={code}>
                  {code === "address" &&
                    (isAr
                      ? pickup
                        ? "تسجيل نقطة الاستلام"
                        : "إضافة عنوان التوصيل (شارع ومدينة/محافظة)"
                      : pickup
                        ? "Record the pickup point"
                        : "Add the delivery address (street and city/governorate)")}
                  {code === "deposit" &&
                    (isAr
                      ? `تحصيل العربون: مطلوب ${money(order.deposit?.required)} وصل المحل ${money(order.deposit?.collected)} ولسه ${money(order.deposit?.shortfall)}`
                      : `Collect the deposit: ${money(order.deposit?.required)} required, ${money(order.deposit?.collected)} in shop, ${money(order.deposit?.shortfall)} still due`)}
                  {code === "picking" &&
                    (isAr
                      ? "إكمال تجهيز كل القطع من الرف"
                      : "Finish picking every piece")}
                  {code === "reservation" &&
                    (isAr
                      ? "حجز المخزون للطلب (هيتاخد عند التأكيد/الشحن لو متاح)"
                      : "Reserve the stock (taken at confirm/ship when available)")}
                </li>
              ))}
            </ul>
          </div>
        )}
      {counterSale && (
        <div className="mt-4">
          <p className="text-[14px] leading-[22px] text-muted-foreground">
            {isAr
              ? "بيعة كاشير مكتملة ومُسلّمة — إدارتها وإرجاعها من سجل المبيعات."
              : "Completed counter sale, already handed over — manage or return it from the sales log."}
          </p>
          <Link to="/cashier/sales" className={cn(btnPrimary, "mt-3")}>
            {isAr ? "فتح سجل المبيعات" : "Open the sales log"}
          </Link>
        </div>
      )}

      {/* Items, size/colour first for picking. */}
      <section className="mt-6" aria-label={isAr ? "قطع الطلب" : "Order items"}>
        <h2 className={cn(sectionTitle, "flex flex-wrap items-baseline gap-2")}>
          {isAr ? "القطع" : "Items"}
          {!counterSale &&
            ["pending", "confirmed", "processing"].includes(order.status) && (
            <span className={cn(secondary, "ms-auto font-normal")}>
              {isAr
                ? `علّم اللي اتجمع من الرف (${picked.size}/${(order.items || []).length}) — بيتحفظ وبيقفل الشحن لحد ما يكمل`
                : `Tick what you picked (${picked.size}/${(order.items || []).length}) — saved, and shipping waits for it`}
            </span>
          )}
        </h2>
        <ul className="mt-2 grid gap-x-10 xl:grid-cols-2">
          {(order.items || []).map((item) => {
            const variant = parseItemVariant(item);
            const checked = picked.has(item.id);
            return (
              <li key={item.id} className="flex items-baseline gap-3 border-b border-border py-2">
                {!counterSale && (
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={
                      !editable ||
                      Boolean(busy) ||
                      !["pending", "confirmed", "processing"].includes(order.status)
                    }
                    onChange={(event) => {
                      const nextPicked = event.target.checked;
                      setPicked((previous) => {
                        const next = new Set(previous);
                        if (nextPicked) next.add(item.id);
                        else next.delete(item.id);
                        return next;
                      });
                      act(
                        `picking-${item.id}`,
                        () =>
                          api(`/orders/${order.id}/picking`, {
                            method: "PATCH",
                            body: {
                              lines: [
                                {
                                  order_item_id: item.id,
                                  picked_quantity: nextPicked ? item.quantity : 0,
                                },
                              ],
                            },
                          }),
                        "اتحفظ تجهيز القطعة.",
                        "Picking saved.",
                      );
                    }}
                    aria-label={
                      isAr ? `اتجمع: ${variant.name}` : `Picked: ${variant.name}`
                    }
                    className="h-5 w-5 shrink-0 accent-[hsl(var(--primary))]"
                  />
                )}
                <span className="min-w-0 flex-1">
                  <span
                    className={cn(
                      "block truncate text-[14px] font-semibold leading-[22px]",
                      checked && "text-muted-foreground line-through",
                    )}
                  >
                    <bdi>{variant.name}</bdi>
                  </span>
                  <span className={cn(secondary, "block")}>
                    {variant.variant && <bdi>{variant.variant}</bdi>}
                    {variant.variant && item.sku && " · "}
                    {item.sku && <bdi className="tabular-nums">{item.sku}</bdi>}
                    {" · "}
                    {isAr ? "سعر القطعة" : "Unit"}{" "}
                    <bdi className="tabular-nums">{money(item.unit_price)}</bdi>
                    {Number(item.returned_quantity || 0) > 0 && (
                      <span className="font-semibold text-destructive">
                        {" · "}
                        {isAr
                          ? `رجع منها ${item.returned_quantity}`
                          : `${item.returned_quantity} returned`}
                      </span>
                    )}
                  </span>
                </span>
                <span className="shrink-0 text-[14px] font-semibold leading-[22px] tabular-nums [unicode-bidi:normal]">
                  <bdi>{item.quantity}×</bdi>{" "}
                  <bdi className="text-muted-foreground">{money(item.total)}</bdi>
                </span>
              </li>
            );
          })}
        </ul>
        <div className="mt-3 flex flex-wrap gap-2">
          {!counterSale && (
            <button type="button" onClick={() => onPrint("picking")} className={btnGhost}>
              <Printer className="h-4 w-4" aria-hidden="true" />
              {isAr ? "طباعة قائمة التجهيز" : "Print picking list"}
            </button>
          )}
          <button type="button" onClick={() => onPrint("invoice")} className={btnGhost}>
            <Printer className="h-4 w-4" aria-hidden="true" />
            {isAr ? "طباعة فاتورة الطلب" : "Print order invoice"}
          </button>
          {!counterSale && !pickup && (
            <button type="button" onClick={() => onPrint("label")} className={btnGhost}>
              <Printer className="h-4 w-4" aria-hidden="true" />
              {isAr ? "طباعة ملصق COD" : "Print COD label"}
            </button>
          )}
          <button
            type="button"
            onClick={onExportCsv}
            disabled={!csvCount}
            className={btnGhost}
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            {isAr
              ? `تصدير CSV المعروض (${csvCount || 0})`
              : `Export shown CSV (${csvCount || 0})`}
          </button>
        </div>
      </section>

      {/* Money, with COD in its three stages. */}
      <section className="mt-6" aria-label={isAr ? "فلوس الطلب" : "Order money"}>
        <h2 className={sectionTitle}>{isAr ? "الفلوس" : "Money"}</h2>
        {/* One equation, each figure once. Breakdown parts appear
            only when they actually change the total. */}
        <p className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[15px] leading-[24px]" data-testid="orders-money-equation">
          <span><bdi className="font-bold tabular-nums">{money(order.grand_total)}</bdi>{" "}
            <span className="text-muted-foreground">{isAr ? "إجمالي" : "total"}</span></span>
          <span aria-hidden="true" className="text-muted-foreground">=</span>
          {/* Received IN THE SHOP only: courier-held COD cash is its own
              term, never folded into "paid" while it rides with the
              courier and remaining already reads zero. */}
          <span><bdi className="font-semibold tabular-nums">{money(centsMoney(receivedCents))}</bdi>{" "}
            <span className="text-muted-foreground">{counterSale ? (payments.length === 0 ? (isAr ? "مسجل في سجل الدفع" : "recorded in payment ledger") : (isAr ? "مدفوع عند الكاشير" : "paid at till")) : refundDueCents > 0 ? (isAr ? "في المحل ومستحق ردّه" : "in shop, refund due") : awaitingCents > 0 ? (isAr ? "وصل المحل" : "received in shop") : (isAr ? "مدفوع" : "paid")}</span></span>
          {awaitingCents > 0 && (
            <>
              <span aria-hidden="true" className="text-muted-foreground">+</span>
              <span><bdi className="font-semibold tabular-nums">{money(centsMoney(awaitingCents))}</bdi>{" "}
                <span className="text-muted-foreground">{isAr ? "مع المندوب لسه ما اتورّدش" : "with courier, not yet settled"}</span></span>
            </>
          )}
          <span aria-hidden="true" className="text-muted-foreground">+</span>
          <span><bdi className={cn("tabular-nums", collectableCents > 0 ? "font-bold" : "font-semibold")}>{money(centsMoney(collectableCents))}</bdi>{" "}
            <span className="text-muted-foreground">{counterSale && payments.length === 0 ? (isAr ? "غير محصّل في سجل الدفع" : "not collected in payment ledger") : pickup && !counterSale ? (isAr ? "عند الاستلام" : "at pickup") : (isAr ? "متبقي" : "remaining")}</span></span>
          {moneyCents(order.discount_total ?? order.discount) !== 0 && (
            <span className="text-muted-foreground">· {isAr ? "بعد خصم" : "after discount"} <bdi className="tabular-nums">{money(order.discount_total ?? order.discount)}</bdi></span>
          )}
          {!counterSale && moneyCents(order.shipping_total ?? order.shipping) !== 0 && (
            <span className="text-muted-foreground">· {isAr ? "منه شحن" : "incl. shipping"} <bdi className="tabular-nums">{money(order.shipping_total ?? order.shipping)}</bdi></span>
          )}
          {moneyCents(order.tax_total ?? order.tax) !== 0 && (
            <span className="text-muted-foreground">· {isAr ? "منه ضريبة" : "incl. tax"} <bdi className="tabular-nums">{money(order.tax_total ?? order.tax)}</bdi></span>
          )}
          {overpaidCents > 0 && (
            <span className="font-semibold">· {isAr ? "فائض للعميل" : "overpaid"} <bdi className="tabular-nums">{money(centsMoney(overpaidCents))}</bdi></span>
          )}
          {moneyCents(order.refunded_total) > 0 && (
            <span className="text-muted-foreground">· {isAr ? "استُرد" : "refunded"} <bdi className="tabular-nums">{money(order.refunded_total)}</bdi></span>
          )}
        </p>
        {!counterSale && order.deposit && moneyCents(order.deposit.required) > 0 && (
          <p className="mt-2 text-[14px] leading-[22px]">
            <span className="font-semibold">{isAr ? "العربون: " : "Deposit: "}</span>
            {isAr
              ? `مطلوب ${money(order.deposit.required)} · وصل المحل ${money(order.deposit.collected)}`
              : `${money(order.deposit.required)} required · ${money(order.deposit.collected)} in shop`}
            {moneyCents(order.deposit.shortfall) > 0 ? (
              <span className="font-semibold text-destructive">
                {isAr
                  ? ` · لسه ${money(order.deposit.shortfall)} قبل التأكيد/الشحن`
                  : ` · ${money(order.deposit.shortfall)} still due before confirm/ship`}
              </span>
            ) : (
              <span className="font-semibold text-success">
                {isAr ? " · مكتمل" : " · satisfied"}
              </span>
            )}
          </p>
        )}
        {counterSale && payments.length === 0 && (
          <p className="mt-2 text-[14px] leading-[22px] text-muted-foreground">
            {isAr
              ? "لا دفعات مسجلة على البيعة دي — اتسجلت بدون تحصيل في سجل الدفع (كاشير بدون تحصيل، أو على حساب العميل). راجع تحصيلها من سجل مبيعات الكاشير، مش من هنا."
              : "No payments recorded on this sale — it was recorded without collection in the payment ledger (record-only till, or on the customer account). Check its collection in the cashier sales log, not here."}
          </p>
        )}
        {showCodStages && (
          <div
            className="mt-3 grid grid-cols-3 gap-2"
            aria-label={isAr ? "مراحل COD" : "COD stages"}
          >
            {[
              [isAr ? "1 · مطلوب عند الباب" : "1 · Due at door", cod.due, cod.due > 0],
              [isAr ? "2 · اتحصّل من العميل" : "2 · Collected", cod.collected, cod.collected > 0],
              [isAr ? "3 · اتورّد للمحل" : "3 · Settled to shop", cod.settled, cod.settled > 0],
            ].map(([text, cents, done]) => (
              <div
                key={text}
                className={cn(
                  "rounded-[8px] border px-3 py-2",
                  done ? "border-primary/50 bg-accent-soft/60" : "border-border",
                )}
              >
                <span className={cn(secondary, done && "font-semibold text-primary")}>
                  {text}
                </span>
                <span className="block text-[14px] font-bold leading-[22px] tabular-nums [unicode-bidi:normal]">
                  <bdi>{cents > 0 ? money(centsMoney(cents)) : "—"}</bdi>
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Where it goes: labelled address, or the pickup point. A
          counter sale went nowhere — no address section at all. */}
      {!counterSale && (
      <section className="mt-6" aria-label={isAr ? "الاستلام أو العنوان" : "Pickup or address"}>
        <h2 className={cn(sectionTitle, "flex flex-wrap items-baseline gap-2")}>
          {pickup
            ? isAr
              ? "الاستلام من الفرع"
              : "Branch pickup"
            : isAr
              ? "عنوان التوصيل"
              : "Delivery address"}
          {editable && canEditShipping(order, latestShipment) && !order.shipping_address_redacted && !editingAddress && (
            <button
              type="button"
              onClick={() => {
                setAddressForm({
                  address: order.shipping_address?.address || order.shipping_address?.address_line || "",
                  city: order.shipping_address?.city || "",
                  governorate: order.shipping_address?.governorate || "",
                  landmark: order.shipping_address?.landmark || "",
                  shipping_method: order.shipping_method || "",
                });
                setEditingAddress(true);
              }}
              className={cn(
                "ms-auto rounded-[8px] px-2 py-1 text-[12px] font-semibold leading-[18px] text-primary hover:bg-accent-soft",
                focusRing,
              )}
            >
              {address.length
                ? isAr
                  ? "تصحيح العنوان"
                  : "Correct address"
                : isAr
                  ? "إضافة العنوان"
                  : "Add address"}
            </button>
          )}
        </h2>
        {pickup ? (
          <div className="mt-2">
            <MoneyRow
              label={isAr ? "نقطة الاستلام" : "Pickup point"}
              value={order.pickup_point_name || (isAr ? "الفرع" : "The branch")}
              text
            />
            {order.pickup_point_address && (
              <MoneyRow
                label={isAr ? "عنوان الفرع" : "Branch address"}
                value={order.pickup_point_address}
                text
              />
            )}
          </div>
        ) : order.shipping_address_redacted ? (
          <div className="mt-2 text-[14px] leading-[22px] text-muted-foreground">
            <p>
              {isAr
                ? "العنوان التفصيلي والهاتف محجوبين عن حسابك دون صلاحية قراءة البيانات الشخصية، فلا يظهروا هنا ولا يمكن تصحيح العنوان من هذا الحساب."
                : "The detailed address and phone are hidden from your account without the personal-data read permission, and the address cannot be corrected from this account."}
            </p>
            {(order.shipping_city || order.shipping_governorate) && (
              <p className="mt-1 font-semibold text-foreground">
                {isAr ? "التوصيل إلى: " : "Delivering to: "}
                <bdi>
                  {[order.shipping_city, order.shipping_governorate]
                    .filter(Boolean)
                    .join(" · ")}
                </bdi>
              </p>
            )}
            <p className="mt-1">
              {order.conversation_id
                ? isAr
                  ? "كلّم العميل من محادثته في الرسائل لتأكيد المقاس واللون والعنوان — مش محتاج الرقم."
                  : "Talk to the customer in their inbox conversation to confirm size, colour and address — you do not need the number."
                : isAr
                  ? "مفيش محادثة مربوطة بالطلب ده؛ اطلب من مالك المتجر أو المدير تأكيد العنوان مع العميل."
                  : "No conversation is linked to this order; ask the shop owner or manager to confirm the address with the customer."}
            </p>
            {order.conversation_id && (
              <Link
                to={`/inbox?conversation=${order.conversation_id}`}
                className={cn(btnGhost, "mt-2")}
              >
                <MessageCircle className="h-4 w-4" aria-hidden="true" />
                {isAr ? "فتح محادثة العميل" : "Open customer conversation"}
              </Link>
            )}
          </div>
        ) : address.length ? (
          <dl className="mt-2 grid gap-x-10 sm:grid-cols-2 xl:grid-cols-3">
            {address.map((row) => (
              <div key={row.key} className="flex items-baseline gap-3 py-2.5">
                <dt className="w-28 shrink-0 text-[12px] font-semibold leading-[18px] text-muted-foreground">
                  {row.label}
                </dt>
                <dd className="min-w-0 text-[14px] leading-[22px]">
                  <bdi>{row.value}</bdi>
                </dd>
              </div>
            ))}
            {order.shipping_method && (
              <div className="flex items-baseline gap-3 py-2.5">
                <dt className="w-28 shrink-0 text-[12px] font-semibold leading-[18px] text-muted-foreground">
                  {isAr ? "طريقة الشحن" : "Shipping method"}
                </dt>
                <dd className="text-[14px] leading-[22px]">
                  <bdi>{order.shipping_method}</bdi>
                </dd>
              </div>
            )}
          </dl>
        ) : (
          <p className="mt-2 text-[14px] leading-[22px] text-muted-foreground">
            {isAr
              ? "لا يوجد عنوان مسجل لهذا الطلب بعد. أضفه من زر «إضافة العنوان» قبل الشحن."
              : "No address is recorded for this order yet. Add it with the Add address button before shipping."}
          </p>
        )}

        {editable && !order.shipping_address_redacted && editingAddress && addressForm && (
          <form
            className="mt-3 space-y-3 rounded-[12px] border border-border p-4"
            onSubmit={(event) => {
              event.preventDefault();
              const nextAddress = {
                ...(order.shipping_address || {}),
                address: addressForm.address.trim(),
                ...(addressForm.city.trim() ? { city: addressForm.city.trim() } : {}),
                ...(addressForm.governorate.trim()
                  ? { governorate: addressForm.governorate.trim() }
                  : {}),
                ...(addressForm.landmark.trim()
                  ? { landmark: addressForm.landmark.trim() }
                  : {}),
              };
              act(
                "shipping-address",
                () =>
                  api(`/orders/${order.id}/shipping`, {
                    method: "PATCH",
                    body: {
                      shipping_address: nextAddress,
                      shipping_method: addressForm.shipping_method.trim() || null,
                    },
                    headers: { "If-Match": `"${order.version}"` },
                  }),
                "تم تصحيح عنوان الشحن وتسجيله.",
                "Shipping address corrected and recorded.",
              ).then((ok) => ok && setEditingAddress(false));
            }}
          >
            <h3 className="text-[14px] font-semibold leading-[22px]">
              {isAr ? "تصحيح العنوان قبل الشحن" : "Correct the address before shipping"}
            </h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className={fieldLabel}>
                {isAr ? "العنوان" : "Address"}
                <input
                  value={addressForm.address}
                  onChange={(e) => setAddressForm({ ...addressForm, address: e.target.value })}
                  required
                  className={cn(inputClass, "mt-1")}
                />
              </label>
              <label className={fieldLabel}>
                {isAr ? "المدينة" : "City"}
                <input
                  value={addressForm.city}
                  onChange={(e) => setAddressForm({ ...addressForm, city: e.target.value })}
                  className={cn(inputClass, "mt-1")}
                />
              </label>
              <label className={fieldLabel}>
                {isAr ? "المحافظة" : "Governorate"}
                <input
                  value={addressForm.governorate}
                  onChange={(e) =>
                    setAddressForm({ ...addressForm, governorate: e.target.value })
                  }
                  className={cn(inputClass, "mt-1")}
                />
              </label>
              <label className={fieldLabel}>
                {isAr ? "علامة مميزة" : "Landmark"}
                <input
                  value={addressForm.landmark}
                  onChange={(e) => setAddressForm({ ...addressForm, landmark: e.target.value })}
                  className={cn(inputClass, "mt-1")}
                />
              </label>
              <label className={fieldLabel}>
                {isAr ? "طريقة الشحن" : "Shipping method"}
                <input
                  value={addressForm.shipping_method}
                  onChange={(e) =>
                    setAddressForm({ ...addressForm, shipping_method: e.target.value })
                  }
                  maxLength={31}
                  className={cn(inputClass, "mt-1")}
                />
              </label>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="submit" disabled={Boolean(busy)} className={btnAccent}>
                {busy === "shipping-address" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "حفظ العنوان" : "Save address"}
              </button>
              <button type="button" onClick={() => setEditingAddress(false)} className={btnGhost}>
                {isAr ? "إلغاء التعديل" : "Discard"}
              </button>
            </div>
          </form>
        )}
      </section>
      )}

      {/* Work forms. The sticky footer carries the one next action;
          these are where its details are entered. */}
      {(editable || moneyEditable) && (
        <div className="mt-6 space-y-4">
          {editable && order.status === "processing" && !pickup && (
            <form
              id="order-shipment-form"
              className="space-y-3 rounded-[12px] border border-border p-4"
              onSubmit={(event) => {
                event.preventDefault();
                act(
                  "shipment",
                  () =>
                    api(`/orders/${order.id}/shipments`, {
                      method: "POST",
                      body: {
                        carrier: carrier.trim(),
                        tracking_number: tracking.trim(),
                        note: shipNote.trim() || null,
                      },
                    }),
                  "تم تسجيل الشحنة اليدوية وانتقل الطلب إلى تم الشحن.",
                  "Manual shipment recorded; the order is now shipped.",
                );
              }}
            >
              <h3 className={cn(sectionTitle, "flex items-center gap-2")}>
                <Truck className="h-4 w-4 text-primary" aria-hidden="true" />
                {isAr ? "تسجيل شحنة يدوية" : "Record a manual shipment"}
              </h3>
              <p className={secondary}>
                {isAr
                  ? "سلّم الطرد لشركة الشحن أو المندوب الذي تتعامل معه، ثم سجّل البوليصة هنا — الشركة ورقم التتبع إلزاميان، والشحن مقفول لحد ما العنوان والعربون والتجهيز يكملوا. لا توجد شركة شحن خارجية مرتبطة تلقائيًا."
                  : "Hand the parcel to the courier you work with, then record the waybill here — carrier and tracking are required, and shipping stays locked until address, deposit and picking are complete. No external carrier is connected automatically."}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className={fieldLabel}>
                  {isAr ? "شركة الشحن أو المندوب" : "Carrier or courier"}
                  <input
                    value={carrier}
                    onChange={(e) => setCarrier(e.target.value)}
                    required
                    maxLength={63}
                    className={cn(inputClass, "mt-1")}
                    placeholder={isAr ? "مثال: مندوب المتجر" : "e.g. Shop courier"}
                  />
                </label>
                <label className={fieldLabel}>
                  {isAr ? "رقم التتبع أو البوليصة" : "Tracking / waybill number"}
                  <input
                    value={tracking}
                    onChange={(e) => setTracking(e.target.value)}
                    required
                    maxLength={127}
                    dir="ltr"
                    className={cn(inputClass, "mt-1 text-start tabular-nums")}
                  />
                </label>
              </div>
              <label className={fieldLabel}>
                {isAr ? "ملاحظة (اختيارية)" : "Note (optional)"}
                <input
                  value={shipNote}
                  onChange={(e) => setShipNote(e.target.value)}
                  maxLength={512}
                  className={cn(inputClass, "mt-1")}
                />
              </label>
              <button
                type="submit"
                disabled={
                  Boolean(busy) ||
                  !carrier.trim() ||
                  !tracking.trim() ||
                  shipBlockers(order).filter((code) => code !== "reservation").length > 0
                }
                className={btnAccent}
              >
                {busy === "shipment" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "تسجيل الشحنة" : "Record shipment"}
              </button>
              {shipBlockers(order).filter((code) => code !== "reservation").length > 0 && (
                <p className={secondary}>
                  {isAr
                    ? "الشحن مقفول: كمّل العنوان/العربون/التجهيز من التنبيه فوق الأول."
                    : "Shipping is locked: complete address/deposit/picking above first."}
                </p>
              )}
            </form>
          )}

          {editable && order.status === "processing" && pickup && (
            <div className="rounded-[12px] border border-border p-4">
              <h3 className={sectionTitle}>
                {isAr ? "الطلب جاهز للاستلام من الفرع" : "Ready for branch pickup"}
              </h3>
              <p className={cn(secondary, "mt-1")}>
                {isAr
                  ? `لما العميل يوصل ويستلم القطع${collectableCents > 0 ? ` ويدفع ${money(centsMoney(collectableCents))}` : ""}، سلّمه الطلب من زر الخطوة الجاية تحت. مفيش شحنة لطلب استلام.`
                  : `When the customer arrives and takes the pieces${collectableCents > 0 ? ` and pays ${money(centsMoney(collectableCents))}` : ""}, hand the order over from the next-step button below. Pickup orders have no shipment.`}
              </p>
            </div>
          )}

          {editable && order.status === "shipped" && latestShipment && (
            <div className="rounded-[12px] border border-border p-4">
              <h3 className={cn(sectionTitle, "flex items-center gap-2")}>
                <Truck className="h-4 w-4 text-primary" aria-hidden="true" />
                {isAr ? "حالة الشحنة" : "Shipment status"}
              </h3>
              <p className={cn(secondary, "mt-1")}>
                {label(SHIPMENT_STATUS_LABELS[latestShipment.status], isAr, latestShipment.status)}
                {latestShipment.carrier && ` · ${latestShipment.carrier}`}
                {latestShipment.tracking_number && (
                  <>
                    {" · "}
                    <bdi className="tabular-nums">{latestShipment.tracking_number}</bdi>
                  </>
                )}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {(SHIPMENT_ACTIONS[latestShipment.status] || [])
                  .filter(
                    (next) =>
                      moneyEditable || !["failed", "returned"].includes(next),
                  )
                  .map((next) =>
                  next === "failed" || next === "returned" ? (
                    confirmingShipmentExit === next ? (
                      <span
                        key={next}
                        className="flex flex-wrap items-center gap-2 rounded-[8px] border border-destructive/40 bg-destructive/5 p-2"
                      >
                        <span className="text-[12px] font-medium leading-[18px]">
                          {isAr
                            ? "ده بيفتح مسار المشكلة بس — الطلب ما بيقفلش. بعدها تختار إعادة المحاولة بعنوان مصحح أو عودة الطرد للمحل برسوم رفض."
                            : "This only opens the problem path — the order does not close. Next you choose retry with a corrected address, or return-to-shop with a refusal fee."}
                        </span>
                        <label className={fieldLabel}>
                          {isAr ? "سبب التعذر" : "Failure reason"}
                          <select
                            value={failureReason}
                            onChange={(e) => setFailureReason(e.target.value)}
                            className={cn(inputClass, "mt-1 h-8 w-auto")}
                          >
                            {Object.entries(FAILURE_REASON_LABELS).map(([code, pair]) => (
                              <option key={code} value={code}>
                                {label(pair, isAr)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <button
                          type="button"
                          disabled={Boolean(busy)}
                          onClick={() =>
                            act(
                              `shipment-${next}`,
                              () =>
                                api(`/shipments/${latestShipment.id}/status`, {
                                  method: "POST",
                                  body: { status: next, failure_reason: failureReason },
                                }),
                              "اتسجلت مشكلة الشحنة — اختار إعادة المحاولة أو العودة للمحل.",
                              "Shipment problem recorded — choose retry or return-to-shop.",
                            ).then((ok) => ok && setConfirmingShipmentExit(null))
                          }
                          className={btnDanger}
                        >
                          {next === "failed"
                            ? isAr
                              ? "نعم، تعذر التسليم"
                              : "Yes, delivery failed"
                            : isAr
                              ? "نعم، عاد الطرد"
                              : "Yes, parcel returned"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmingShipmentExit(null)}
                          className={btnGhost}
                        >
                          {isAr ? "تراجع" : "Keep"}
                        </button>
                      </span>
                    ) : (
                      <button
                        key={next}
                        type="button"
                        disabled={Boolean(busy)}
                        onClick={() => setConfirmingShipmentExit(next)}
                        className={btnGhost}
                      >
                        {next === "failed"
                          ? isAr
                            ? "تعذر التسليم"
                            : "Delivery failed"
                          : isAr
                            ? "عاد الطرد إلى المتجر"
                            : "Parcel returned to shop"}
                      </button>
                    )
                  ) : (
                    <button
                      key={next}
                      type="button"
                      disabled={Boolean(busy)}
                      onClick={() =>
                        act(
                          `shipment-${next}`,
                          () =>
                            api(`/shipments/${latestShipment.id}/status`, {
                              method: "POST",
                              body: { status: next },
                            }),
                          next === "delivered"
                            ? "تم تأكيد تسليم الطلب إلى العميل."
                            : "تم تحديث حالة الشحنة.",
                          next === "delivered"
                            ? "Delivery to the customer confirmed."
                            : "Shipment status updated.",
                        )
                      }
                      className={btnAccent}
                    >
                      {busy === `shipment-${next}` && (
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                      )}
                      {next === "picked_up" &&
                        (isAr ? "تأكيد استلام شركة الشحن للطرد" : "Confirm courier pickup")}
                      {next === "in_transit" &&
                        (isAr ? "تعليم الشحنة في الطريق" : "Mark in transit")}
                      {next === "delivered" &&
                        (isAr ? "تأكيد التسليم إلى العميل" : "Confirm delivery to customer")}
                    </button>
                  ),
                )}
              </div>
            </div>
          )}


          {/* Failed parcel: retry with corrected address, or return to
              shop with a refusal fee (item 15). */}
          {(editable || moneyEditable) &&
            order.status === "shipped" &&
            latestShipment &&
            ["failed", "returned"].includes(latestShipment.status) && (
              <div
                id="order-shipment-problem"
                className="space-y-4 rounded-[12px] border border-destructive/40 bg-destructive/5 p-4"
              >
                <div>
                  <h3 className={sectionTitle}>
                    {isAr ? "مشكلة في التسليم" : "Delivery problem"}
                  </h3>
                  <p className={cn(secondary, "mt-1")}>
                    {label(
                      FAILURE_REASON_LABELS[latestShipment.failure_reason],
                      isAr,
                      latestShipment.failure_reason,
                    )}
                    {latestShipment.tracking_number && (
                      <>
                        {" · "}
                        <bdi className="tabular-nums">{latestShipment.tracking_number}</bdi>
                      </>
                    )}
                    {isAr
                      ? " — الطلب لسه مفتوح. صحّح العنوان من قسم العنوان فوق لو غلط، وبعدين أعد المحاولة ببوليصة جديدة، أو رجّع الطرد للمحل."
                      : " — the order is still open. Correct the address above if it is wrong, then retry with a new waybill, or return the parcel to the shop."}
                  </p>
                </div>
                {editable && (
                  <form
                    className="space-y-3"
                    onSubmit={(event) => {
                      event.preventDefault();
                      act(
                        "shipment-retry",
                        () =>
                          api(
                            `/orders/${order.id}/shipments/${latestShipment.id}/retry`,
                            {
                              method: "POST",
                              body: {
                                carrier: retryCarrier.trim(),
                                tracking_number: retryTracking.trim(),
                              },
                            },
                          ),
                        "اتسجلت إعادة المحاولة ببوليصة جديدة.",
                        "Retry recorded with a new waybill.",
                      );
                    }}
                  >
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className={fieldLabel}>
                        {isAr ? "شركة الشحن أو المندوب" : "Carrier or courier"}
                        <input
                          value={retryCarrier}
                          onChange={(e) => setRetryCarrier(e.target.value)}
                          required
                          maxLength={63}
                          className={cn(inputClass, "mt-1")}
                        />
                      </label>
                      <label className={fieldLabel}>
                        {isAr ? "رقم بوليصة جديدة" : "New waybill number"}
                        <input
                          value={retryTracking}
                          onChange={(e) => setRetryTracking(e.target.value)}
                          required
                          maxLength={127}
                          dir="ltr"
                          className={cn(inputClass, "mt-1 text-start tabular-nums")}
                        />
                      </label>
                    </div>
                    <button
                      type="submit"
                      disabled={Boolean(busy) || !retryCarrier.trim() || !retryTracking.trim()}
                      className={btnAccent}
                    >
                      {busy === "shipment-retry" && (
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                      )}
                      {isAr ? "إعادة محاولة التسليم" : "Retry delivery"}
                    </button>
                  </form>
                )}
                {moneyEditable && (
                  <form
                    className="space-y-3 border-t border-destructive/20 pt-3"
                    onSubmit={(event) => {
                      event.preventDefault();
                      act(
                        "return-to-shop",
                        () =>
                          api(
                            `/orders/${order.id}/shipments/${latestShipment.id}/return-to-shop`,
                            {
                              method: "POST",
                              body: {
                                refusal_fee_amount: feeAmount.trim() || null,
                                fee_collected_amount: feeCollected.trim() || null,
                                fee_method: feeMethod,
                                fee_received_in_shop: feeMethod === "cash",
                                waive_fee: feeWaive,
                              },
                            },
                          ),
                        "رجع الطرد للمحل واتقفل الطلب مرتجع.",
                        "Parcel returned to shop; order closed as returned.",
                      );
                    }}
                  >
                    <p className={secondary}>
                      {isAr
                        ? "عودة للمحل بترجع البضاعة للمخزون وبتقفل الطلب. رسوم الرفض (مصاريف الشحن) منفصلة عن فلوس البضاعة: اللي اتحصّل منها مع المندوب بيتسجل COD وبيتورّد، واللي لسه ما اتحصّلش بيبقى مستحق على العميل."
                        : "Return-to-shop restocks and closes the order. The refusal fee is separate from goods money: what the courier collected rides COD settlement, what is uncollected stays due from the customer."}
                    </p>
                    <div className="grid gap-3 sm:grid-cols-3">
                      <label className={fieldLabel}>
                        {isAr ? "رسوم الرفض" : "Refusal fee"}
                        <input
                          value={feeAmount}
                          onChange={(e) => setFeeAmount(e.target.value)}
                          inputMode="decimal"
                          dir="ltr"
                          placeholder="0.00"
                          className={cn(inputClass, "mt-1 text-start tabular-nums")}
                        />
                      </label>
                      <label className={fieldLabel}>
                        {isAr ? "اتحصّل منها" : "Collected of it"}
                        <input
                          value={feeCollected}
                          onChange={(e) => setFeeCollected(e.target.value)}
                          inputMode="decimal"
                          dir="ltr"
                          placeholder="0.00"
                          className={cn(inputClass, "mt-1 text-start tabular-nums")}
                        />
                      </label>
                      <label className={fieldLabel}>
                        {isAr ? "طريقة تحصيل الرسوم" : "Fee collected via"}
                        <select
                          value={feeMethod}
                          onChange={(e) => setFeeMethod(e.target.value)}
                          className={cn(inputClass, "mt-1")}
                        >
                          <option value="cod">
                            {isAr ? "مع المندوب (COD)" : "With courier (COD)"}
                          </option>
                          <option value="cash">
                            {isAr ? "وصلت المحل نقدًا" : "Cash in shop"}
                          </option>
                        </select>
                      </label>
                    </div>
                    <label className="flex items-center gap-2 text-[14px] leading-[22px]">
                      <input
                        type="checkbox"
                        checked={feeWaive}
                        onChange={(e) => setFeeWaive(e.target.checked)}
                        className="h-4 w-4 accent-[hsl(var(--primary))]"
                      />
                      {isAr ? "إعفاء العميل من رسوم الرفض" : "Waive the refusal fee"}
                    </label>
                    <button type="submit" disabled={Boolean(busy)} className={btnDanger}>
                      {busy === "return-to-shop" && (
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                      )}
                      {isAr ? "عودة الطرد للمحل وإقفال الطلب" : "Return to shop and close"}
                    </button>
                  </form>
                )}
              </div>
            )}

          {/* Refusal fee still due: collect or waive (item 15). */}
          {moneyEditable && order.refusal_fee && moneyCents(order.refusal_fee.due) > 0 && (
            <form
              className="space-y-3 rounded-[12px] border border-warning/50 bg-warning-soft/40 p-4"
              onSubmit={(event) => {
                event.preventDefault();
                const amount = cappedAmount(
                  feeCollectAmount,
                  moneyCents(order.refusal_fee.due),
                );
                if (!amount) {
                  setFormError(amountError);
                  return;
                }
                setFormError(null);
                act(
                  "refusal-fee-collect",
                  moneyPost(
                    `${order.id}:refusal-fee-collect`,
                    `/orders/${order.id}/refusal-fee/collect`,
                    { amount, method: "cash", received_in_shop: true },
                  ),
                  "اتسجل تحصيل رسوم الرفض.",
                  "Refusal fee collection recorded.",
                );
              }}
            >
              <h3 className={sectionTitle}>
                {isAr ? "رسوم رفض مستحقة" : "Refusal fee due"}
              </h3>
              <p className={secondary}>
                {isAr
                  ? `رسوم الرفض ${money(order.refusal_fee.amount)} · اتحصّل ${money(order.refusal_fee.collected)} · لسه ${money(order.refusal_fee.due)} على العميل.`
                  : `Fee ${money(order.refusal_fee.amount)} · collected ${money(order.refusal_fee.collected)} · ${money(order.refusal_fee.due)} still due from the customer.`}
              </p>
              <div className="flex flex-wrap items-end gap-2">
                <label className={fieldLabel}>
                  {isAr ? "المبلغ المحصّل في المحل" : "Collected in shop"}
                  <input
                    value={feeCollectAmount}
                    onChange={(e) => setFeeCollectAmount(e.target.value)}
                    inputMode="decimal"
                    dir="ltr"
                    className={cn(inputClass, "mt-1 w-40 text-start tabular-nums")}
                  />
                </label>
                <button type="submit" disabled={Boolean(busy)} className={btnAccent}>
                  {isAr ? "تسجيل التحصيل" : "Record collection"}
                </button>
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={() =>
                    act(
                      "refusal-fee-waive",
                      moneyPost(
                        `${order.id}:refusal-fee-waive`,
                        `/orders/${order.id}/refusal-fee/waive`,
                        {},
                      ),
                      "تم إعفاء العميل من رسوم الرفض.",
                      "Refusal fee waived.",
                    )
                  }
                  className={btnGhost}
                >
                  {isAr ? "إعفاء من الرسوم" : "Waive fee"}
                </button>
              </div>
            </form>
          )}

          {moneyEditable &&
            !pickup &&
            ["shipped", "delivered", "completed"].includes(order.status) &&
            !["failed", "returned"].includes(latestShipment?.status) &&
            collectableCents > 0 && (
              <form
                id="order-cod-collection-form"
                className="space-y-3 rounded-[12px] border border-warning/50 bg-warning-soft/40 p-4"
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
                    moneyPost(
                      `${order.id}:cod-collection`,
                      `/orders/${order.id}/cod/collection`,
                      {
                        amount,
                        provider_ref: codRef.trim() || null,
                        currency: order.currency,
                      },
                      () => {
                        suppressAmountDefaultRef.current.cod = true;
                        setCodAmount("");
                        setCodRef("");
                      },
                    ),
                    "تم تسجيل تحصيل النقد من العميل. ما يزال بانتظار التسوية إلى المتجر.",
                    "Cash collection from the customer recorded. It still awaits settlement to the shop.",
                  );
                }}
              >
                <h3 className={cn(sectionTitle, "flex items-center gap-2")}>
                  <Banknote className="h-4 w-4 text-warning" aria-hidden="true" />
                  {isAr ? "تحصيل الدفع عند الاستلام" : "Collect cash on delivery"}
                </h3>
                <p className={secondary}>
                  {isAr
                    ? `سجّل النقد الذي حصّله المندوب من العميل فعلًا، بحد أقصى المتبقي ${money(centsMoney(collectableCents))}. لن يُحتسب مستلمًا في المتجر حتى تسجّل تسويته.`
                    : `Record the cash the courier actually collected from the customer, up to the remaining ${money(centsMoney(collectableCents))}. It does not count as received by the shop until you settle it.`}
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className={fieldLabel}>
                    {isAr ? "المبلغ المحصّل" : "Collected amount"}
                    <input
                      value={codAmount}
                      onChange={(e) => setCodAmount(e.target.value)}
                      inputMode="decimal"
                      dir="ltr"
                      className={cn(inputClass, "mt-1 text-start tabular-nums")}
                    />
                  </label>
                  <label className={fieldLabel}>
                    {isAr ? "المندوب أو رقم البوليصة" : "Courier or waybill"}
                    <input
                      value={codRef}
                      onChange={(e) => setCodRef(e.target.value)}
                      maxLength={255}
                      className={cn(inputClass, "mt-1")}
                    />
                  </label>
                </div>
                <button type="submit" disabled={Boolean(busy)} className={btnAccent}>
                  {busy === "cod-collection" && (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  )}
                  {isAr ? "تسجيل التحصيل" : "Record collection"}
                </button>
              </form>
            )}

          {moneyEditable && awaitingPayments.map((payment) => (
            <form
              key={payment.id}
              id={`order-cod-settle-${payment.id}`}
              className="space-y-3 rounded-[12px] border border-primary/40 bg-accent-soft/40 p-4"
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
                  moneyPost(
                    `${order.id}:cod-settlement:${payment.id}`,
                    `/orders/${order.id}/cod/settlement`,
                    {
                      payment_id: payment.id,
                      amount,
                      provider_ref: (settleRefs[payment.id] || "").trim() || null,
                    },
                    () => {
                      setSettleAmounts((previous) => ({ ...previous, [payment.id]: "" }));
                      setSettleRefs((previous) => ({ ...previous, [payment.id]: "" }));
                    },
                  ),
                  "تمت تسوية النقد إلى المتجر.",
                  "Cash settled into the shop.",
                );
              }}
            >
              <h3 className={cn(sectionTitle, "flex items-center gap-2")}>
                <Banknote className="h-4 w-4 text-primary" aria-hidden="true" />
                {isAr ? "تسوية نقد محصّل" : "Settle collected cash"}
              </h3>
              <p className={secondary}>
                {isAr
                  ? `المندوب يحتفظ بمبلغ ${money(payment.amount)}${payment.provider_ref ? ` (${payment.provider_ref})` : ""}. سجّل ما سلّمه إلى المتجر فعلًا؛ التسليم الجزئي يبقي الباقي بانتظار التسوية.`
                  : `The courier holds ${money(payment.amount)}${payment.provider_ref ? ` (${payment.provider_ref})` : ""}. Record what was actually handed to the shop; a partial handover leaves the rest awaiting settlement.`}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className={fieldLabel}>
                  {isAr ? "المبلغ المسلّم إلى المتجر" : "Amount handed to the shop"}
                  <input
                    value={settleAmounts[payment.id] ?? payment.amount}
                    onChange={(e) =>
                      setSettleAmounts((previous) => ({
                        ...previous,
                        [payment.id]: e.target.value,
                      }))
                    }
                    inputMode="decimal"
                    dir="ltr"
                    className={cn(inputClass, "mt-1 text-start tabular-nums")}
                  />
                </label>
                <label className={fieldLabel}>
                  {isAr ? "مرجع التسليم (اختياري)" : "Settlement reference (optional)"}
                  <input
                    value={settleRefs[payment.id] || ""}
                    onChange={(e) =>
                      setSettleRefs((previous) => ({
                        ...previous,
                        [payment.id]: e.target.value,
                      }))
                    }
                    maxLength={255}
                    className={cn(inputClass, "mt-1")}
                  />
                </label>
              </div>
              <button type="submit" disabled={Boolean(busy)} className={btnAccent}>
                {busy === `cod-settle-${payment.id}` && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "تسجيل التسوية" : "Record settlement"}
              </button>
            </form>
          ))}

          {/* Manual "received" money is SEPARATED from the COD door:
              while the parcel is out, it stays collapsed behind an
              explicit in-shop statement, so courier cash cannot be
              typed in here and skip settlement. */}
          {moneyEditable && codContext && !manualOpen && (
            <div className="rounded-[12px] border border-border p-4">
              <p className={secondary}>
                {isAr
                  ? "نقد المندوب يُسجَّل من تحصيل الدفع عند الاستلام أعلاه وبعدين تسويته، مش من هنا."
                  : "Courier cash is recorded through COD collection above, then settlement — not here."}
              </p>
              <button
                type="button"
                onClick={() => setManualOpen(true)}
                className={cn(btnGhost, "mt-2")}
              >
                {isAr
                  ? "فلوس وصلت المحل فعلًا (مش مع المندوب)"
                  : "Money that actually reached the shop (not with the courier)"}
              </button>
            </div>
          )}
          {moneyEditable &&
            !["cancelled", "returned", "refunded"].includes(order.status) &&
            collectableCents > 0 &&
            (!codContext || manualOpen) && (
              <form
                id="order-manual-payment-form"
                className="space-y-3 rounded-[12px] border border-border p-4"
                onSubmit={(event) => {
                  event.preventDefault();
                  const amount = cappedAmount(payAmount, collectableCents);
                  if (!amount) {
                    setFormError(amountError);
                    return;
                  }
                  if (
                    codContext &&
                    ["cash", "manual"].includes(payMethod) &&
                    !inShopAttested
                  ) {
                    setFormError(
                      isAr
                        ? "أكّد إن الفلوس وصلت المحل فعلًا ومش مع المندوب، أو سجّلها من تحصيل الدفع عند الاستلام."
                        : "Confirm the cash actually reached the shop and is not with the courier, or record it through COD collection.",
                    );
                    return;
                  }
                  setFormError(null);
                  act(
                    "manual-payment",
                    moneyPost(
                      `${order.id}:manual-payment`,
                      `/orders/${order.id}/payments`,
                      {
                        method: payMethod,
                        amount,
                        currency: order.currency,
                        provider_ref: payRef.trim() || null,
                        received_in_shop: inShopAttested,
                      },
                      () => {
                        suppressAmountDefaultRef.current.pay = true;
                        setPayAmount("");
                        setPayRef("");
                      },
                    ),
                    "تم تسجيل الدفع المستلم.",
                    "Received payment recorded.",
                  );
                }}
              >
                <h3 className={sectionTitle}>
                  {isAr ? "تسجيل دفع مستلم فعليًا" : "Record a payment already received"}
                </h3>
                <p className={secondary}>
                  {isAr
                    ? "للدفع الذي وصل إلى المتجر فعلًا (نقدًا أو تحويلًا أو غيره)، بحد أقصى المتبقي. نقد المندوب يُسجَّل من تحصيل الدفع عند الاستلام أعلاه، لا من هنا."
                    : "For money that actually reached the shop (cash, transfer, etc.), up to the remaining balance. Courier cash belongs in the COD collection above, not here."}
                </p>
                <div className="grid gap-3 sm:grid-cols-3">
                  <label className={fieldLabel}>
                    {isAr ? "طريقة الدفع" : "Payment method"}
                    <select
                      value={payMethod}
                      onChange={(e) => setPayMethod(e.target.value)}
                      className={cn(inputClass, "mt-1")}
                    >
                      {["cash", "card", "wallet", "bank_transfer", "manual"].map((method) => (
                        <option key={method} value={method}>
                          {label(PAYMENT_METHOD_LABELS[method], isAr)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className={fieldLabel}>
                    {isAr ? "المبلغ" : "Amount"}
                    <input
                      value={payAmount}
                      onChange={(e) => setPayAmount(e.target.value)}
                      inputMode="decimal"
                      dir="ltr"
                      className={cn(inputClass, "mt-1 text-start tabular-nums")}
                    />
                  </label>
                  <label className={fieldLabel}>
                    {isAr ? "مرجع الدفع (اختياري)" : "Payment reference (optional)"}
                    <input
                      value={payRef}
                      onChange={(e) => setPayRef(e.target.value)}
                      maxLength={255}
                      className={cn(inputClass, "mt-1")}
                      placeholder={
                        isAr ? "رقم التحويل أو الإيصال" : "Transfer or receipt number"
                      }
                    />
                  </label>
                </div>
                {codContext && (
                  <label className="flex items-start gap-2 text-[14px] leading-[22px]">
                    <input
                      type="checkbox"
                      checked={inShopAttested}
                      onChange={(e) => setInShopAttested(e.target.checked)}
                      className="mt-1 h-4 w-4 accent-[hsl(var(--primary))]"
                    />
                    <span>
                      {isAr
                        ? "الفلوس دي وصلت المحل فعلًا ومش مع المندوب"
                        : "This money actually reached the shop and is not with the courier"}
                    </span>
                  </label>
                )}
                <button type="submit" disabled={Boolean(busy)} className={btnGhost}>
                  {busy === "manual-payment" && (
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  )}
                  {isAr ? "تسجيل الدفع" : "Record payment"}
                </button>
              </form>
            )}
        </div>
      )}

      {/* Payment ledger, refund per captured payment. */}
      <section
        id="order-payment-ledger"
        className="mt-6"
        aria-label={isAr ? "سجل الدفع والتحصيل" : "Payment ledger"}
      >
        <h2 className={sectionTitle}>
          {counterSale ? (isAr ? "سجل الدفع" : "Payment ledger") : isAr ? "سجل الدفع والتحصيل" : "Payment and collection ledger"}
        </h2>
        {sectionErrors?.payments ? (
          <SectionError isAr={isAr} onRetry={onRetry} />
        ) : payments.length === 0 ? (
          <p className={cn(secondary, "mt-2")}>
            {isAr ? "لا دفعات مسجلة على هذا الطلب بعد." : "No payments recorded on this order yet."}
          </p>
        ) : (
          <ul className="mt-2 grid gap-x-10 xl:grid-cols-2">
            {payments.map((payment) => (
              <li key={payment.id} className="border-b border-border py-3">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[14px] leading-[22px]">
                  <span className="font-semibold tabular-nums">
                    <bdi>{money(payment.amount)}</bdi>
                  </span>
                  <span>{label(PAYMENT_METHOD_LABELS[payment.method], isAr, payment.method)}</span>
                  <Badge
                    tone={
                      payment.status === "captured"
                        ? "success"
                        : payment.status === "authorized"
                          ? "warning"
                          : "neutral"
                    }
                  >
                    {label(PAYMENT_STATUS_LABELS[payment.status], isAr, payment.status)}
                  </Badge>
                  {payment.provider_ref && (
                    <span className={secondary}>
                      <bdi>{payment.provider_ref}</bdi>
                    </span>
                  )}
                  <span className={cn(secondary, "ms-auto")}>
                    {formatOrderDate(payment.paid_at || payment.created_at, isAr)}
                  </span>
                  {moneyCents(payment.refunded) > 0 && (
                    <span className={secondary}>
                      {isAr ? "استُرد منه" : "Refunded so far"}{" "}
                      <bdi className="tabular-nums">{money(payment.refunded)}</bdi>
                    </span>
                  )}
                  {moneyEditable &&
                    isRefundablePayment(payment) &&
                    refundableCents(payment) > 0 &&
                    openRefundId !== payment.id && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpenRefundId(payment.id);
                        setRefundAmounts((previous) => ({
                          ...previous,
                          [payment.id]:
                            previous[payment.id] || centsMoney(refundableCents(payment)),
                        }));
                      }}
                      className={cn(
                        "rounded-[8px] px-2 py-1 text-[12px] font-semibold leading-[18px] text-destructive hover:bg-destructive/5",
                        focusRing,
                      )}
                    >
                      {isAr ? "استرداد" : "Refund"}
                    </button>
                  )}
                </div>
                {moneyEditable && openRefundId === payment.id && (
                  <form
                    className="mt-3 space-y-3 rounded-[8px] border border-destructive/30 bg-destructive/5 p-3"
                    onSubmit={(event) => {
                      event.preventDefault();
                      const amount = cappedAmount(
                        refundAmounts[payment.id] ?? centsMoney(refundableCents(payment)),
                        refundableCents(payment),
                      );
                      if (!amount) {
                        setFormError(amountError);
                        return;
                      }
                      setFormError(null);
                      act(
                        `refund-${payment.id}`,
                        moneyPost(
                          `${order.id}:refund:${payment.id}`,
                          `/orders/${order.id}/payments/${payment.id}/refunds`,
                          {
                            amount,
                            reason: (refundReasons[payment.id] || "").trim() || null,
                          },
                          () => {
                            setRefundAmounts((previous) => ({
                              ...previous,
                              [payment.id]: "",
                            }));
                            setRefundReasons((previous) => ({
                              ...previous,
                              [payment.id]: "",
                            }));
                          },
                        ),
                        "تم تسجيل الاسترداد للعميل.",
                        "Refund to the customer recorded.",
                      ).then((ok) => ok && setOpenRefundId(null));
                    }}
                  >
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className={fieldLabel}>
                        {isAr ? "مبلغ الاسترداد" : "Refund amount"}
                        <input
                          value={refundAmounts[payment.id] ?? centsMoney(refundableCents(payment))}
                          onChange={(e) =>
                            setRefundAmounts((previous) => ({
                              ...previous,
                              [payment.id]: e.target.value,
                            }))
                          }
                          inputMode="decimal"
                          dir="ltr"
                          className={cn(inputClass, "mt-1 text-start tabular-nums")}
                        />
                      </label>
                      <label className={fieldLabel}>
                        {isAr ? "سبب الاسترداد" : "Refund reason"}
                        <input
                          value={refundReasons[payment.id] || ""}
                          onChange={(e) =>
                            setRefundReasons((previous) => ({
                              ...previous,
                              [payment.id]: e.target.value,
                            }))
                          }
                          maxLength={512}
                          className={cn(inputClass, "mt-1")}
                          placeholder={
                            isAr ? "مثال: مرتجع بعد التسليم" : "e.g. returned after delivery"
                          }
                        />
                      </label>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button type="submit" disabled={Boolean(busy)} className={btnDanger}>
                        {busy === `refund-${payment.id}` && (
                          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        )}
                        {isAr ? "تأكيد الاسترداد" : "Confirm refund"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setOpenRefundId(null)}
                        className={btnGhost}
                      >
                        {isAr ? "تراجع" : "Keep"}
                      </button>
                    </div>
                  </form>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Shipments */}
      {(shipments.length > 0 || sectionErrors?.shipments) && (
        <section className="mt-6" aria-label={isAr ? "الشحنات" : "Shipments"}>
          <h2 className={sectionTitle}>{isAr ? "الشحنات" : "Shipments"}</h2>
          {sectionErrors?.shipments ? (
            <SectionError isAr={isAr} onRetry={onRetry} />
          ) : (
            <ul className="mt-2 grid gap-x-10 xl:grid-cols-2">
              {shipments.map((shipment) => (
                <li
                  key={shipment.id}
                  className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-border py-3 text-[14px] leading-[22px]"
                >
                  <Truck className="h-4 w-4 text-muted-foreground" aria-hidden="true" />
                  <span className="font-medium">
                    {shipment.carrier || (isAr ? "شحنة يدوية" : "Manual shipment")}
                  </span>
                  {shipment.tracking_number && (
                    <bdi className="tabular-nums text-muted-foreground">
                      {shipment.tracking_number}
                    </bdi>
                  )}
                  <Badge
                    tone={
                      shipment.status === "delivered"
                        ? "success"
                        : shipment.status === "failed" || shipment.status === "returned"
                          ? "danger"
                          : "accent"
                    }
                  >
                    {label(SHIPMENT_STATUS_LABELS[shipment.status], isAr, shipment.status)}
                  </Badge>
                  {shipment.label_url && (
                    <a
                      href={shipment.label_url}
                      target="_blank"
                      rel="noreferrer"
                      className={cn("text-[12px] font-semibold text-primary hover:underline", focusRing)}
                    >
                      {isAr ? "بوليصة شركة الشحن" : "Carrier label"}
                    </a>
                  )}
                  <span className={cn(secondary, "ms-auto")}>
                    {formatOrderDate(shipment.delivered_at || shipment.shipped_at, isAr)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Timeline: from -> to, actor when the server names one. */}
      {(history.length > 0 || sectionErrors?.history) && (
        <section className="mt-6" aria-label={isAr ? "سجل حالة الطلب" : "Status history"}>
          <h2 className={sectionTitle}>{isAr ? "اللي حصل" : "What happened"}</h2>
          {sectionErrors?.history ? (
            <SectionError isAr={isAr} onRetry={onRetry} />
          ) : (
            <ol className="mt-2 grid gap-x-10 xl:grid-cols-2">
              {history.map((entry) => {
                const actor =
                  entry.actor_name ||
                  entry.changed_by_name ||
                  entry.actor?.name ||
                  (entry.changed_by_user_id
                    ? String(entry.changed_by_user_id).slice(0, 8)
                    : null);
                return (
                  <li
                    key={entry.id}
                    className="flex flex-wrap items-baseline gap-x-2 border-b border-border py-2.5 text-[14px] leading-[22px]"
                  >
                    <span className="font-semibold">
                      {entry.from_status
                        ? `${label(STATUS_LABELS[entry.from_status], isAr, entry.from_status)} ${isAr ? "←" : "→"} ${label(STATUS_LABELS[entry.to_status], isAr, entry.to_status)}`
                        : label(STATUS_LABELS[entry.to_status], isAr, entry.to_status)}
                    </span>
                    <span className={secondary}>
                      {formatOrderDate(entry.created_at, isAr)} ·{" "}
                      {formatOrderTime(entry.created_at, isAr)}
                    </span>
                    {actor && (
                      <span className={secondary}>
                        {isAr ? "بواسطة" : "by"} <bdi>{actor}</bdi>
                      </span>
                    )}
                    {entry.note && <span className={secondary}>· {localizeHistoryNote(entry.note, isAr)}</span>}
                  </li>
                );
              })}
            </ol>
          )}
        </section>
      )}


      {/* Partial return / size-colour exchange after delivery (item 14),
          plus the recorded returns history. */}
      {!counterSale && (order.returns || []).length > 0 && (
        <section className="mt-6" aria-label={isAr ? "سجل المرتجعات" : "Returns history"}>
          <h2 className={sectionTitle}>{isAr ? "مرتجعات واستبدالات" : "Returns & exchanges"}</h2>
          <ul className="mt-2 space-y-2">
            {(order.returns || []).map((entry, index) => (
              <li
                key={entry.idempotency_key || index}
                className="rounded-[12px] border border-border px-4 py-3 text-[14px] leading-[22px]"
              >
                <span className="font-semibold">
                  {entry.kind === "exchange"
                    ? isAr
                      ? "استبدال"
                      : "Exchange"
                    : isAr
                      ? "مرتجع جزئي"
                      : "Partial return"}
                </span>
                {" · "}
                {isAr
                  ? `قيمة الراجع ${money(entry.returned_amount)}`
                  : `Returned value ${money(entry.returned_amount)}`}
                {entry.kind === "exchange" && (
                  <>
                    {" · "}
                    {isAr
                      ? `البديل ${money(entry.replacement_total)} · رصيد الراجع ${money(entry.credit_applied)}`
                      : `Replacement ${money(entry.replacement_total)} · credit ${money(entry.credit_applied)}`}
                    {moneyCents(entry.amount_due) > 0 &&
                      (isAr
                        ? ` · على العميل ${money(entry.amount_due)}`
                        : ` · customer owes ${money(entry.amount_due)}`)}
                    {entry.replacement_order_id && (
                      <>
                        {" · "}
                        <Link
                          to={`/orders?order=${entry.replacement_order_id}`}
                          className="font-semibold text-primary underline"
                        >
                          {isAr
                            ? `طلب البديل ${entry.replacement_order_number || ""}`
                            : `Replacement order ${entry.replacement_order_number || ""}`}
                        </Link>
                      </>
                    )}
                  </>
                )}
                {moneyCents(entry.refund_due) > 0 && (
                  <span className="font-semibold text-destructive">
                    {isAr
                      ? ` · مستحق رد ${money(entry.refund_due)} من سجل الدفع`
                      : ` · ${money(entry.refund_due)} refund due from the payment ledger`}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {moneyEditable && canPartialReturn(order) && (
        <section className="mt-6" aria-label={isAr ? "مرتجع جزئي أو استبدال" : "Partial return or exchange"}>
          <h2 className={sectionTitle}>
            {isAr ? "مرتجع جزئي / استبدال مقاس أو لون" : "Partial return / size-colour exchange"}
          </h2>
          <p className={cn(secondary, "mt-1")}>
            {isAr
              ? "اختار القطع الراجعة وعددها. الراجع بيرجع للمخزون وقيمته بتتخصم من الطلب؛ لو وصلت فلوسه المحل بيبان مستحق رد. الاستبدال بيفتح طلب بديل بنفس الموديل وبيحسب فرق السعر."
              : "Pick the returning pieces and quantities. They restock and their value leaves the order total; money already in shop shows as refund due. Exchange opens a replacement order of the same model and states the price difference."}
          </p>
          <form
            className="mt-3 space-y-3 rounded-[12px] border border-border p-4"
            onSubmit={async (event) => {
              event.preventDefault();
              const lines = (order.items || [])
                .filter((item) => Number(returnQtys[item.id] || 0) > 0)
                .map((item) => ({
                  order_item_id: item.id,
                  quantity: Number(returnQtys[item.id]),
                }));
              if (!lines.length) {
                setFormError(
                  isAr ? "اختار قطعة راجعة واحدة على الأقل." : "Choose at least one returning piece.",
                );
                return;
              }
              // Fingerprint-bound to this exact content: a retry of the
              // same submit replays, an edit after a failure mints a
              // fresh key (never the old key + new lines). Only the
              // replacements/shipping that actually go out are signed.
              const key = moneyKeysRef.current.take(
                `${order.id}:partial-return`,
                {
                  mode: returnMode,
                  lines,
                  replacements:
                    returnMode === "exchange"
                      ? lines.map((line) => replacementVariants[line.order_item_id] || null)
                      : null,
                  shipping: returnMode === "exchange" ? exchangeShipping.trim() : null,
                },
              );
              setFormError(null);
              let ok = false;
              if (returnMode === "exchange") {
                const exchangeLines = lines.map((line) => ({
                  order_item_id: line.order_item_id,
                  quantity: line.quantity,
                  replacement_variant_id: replacementVariants[line.order_item_id],
                }));
                if (exchangeLines.some((line) => !line.replacement_variant_id)) {
                  setFormError(
                    isAr
                      ? "اختار المقاس/اللون البديل لكل قطعة راجعة."
                      : "Choose the replacement size/colour for each returning piece.",
                  );
                  return;
                }
                ok = await act(
                  "exchange",
                  () =>
                    api(`/orders/${order.id}/exchange`, {
                      method: "POST",
                      body: {
                        lines: exchangeLines,
                        shipping_total: exchangeShipping.trim() || null,
                        idempotency_key: key,
                      },
                    }),
                  "تم الاستبدال واتفتح طلب البديل — فرق السعر باين في سجل المرتجعات.",
                  "Exchange done; replacement order opened — the difference is in the returns history.",
                );
              } else {
                ok = await act(
                  "partial-return",
                  () =>
                    api(`/orders/${order.id}/partial-return`, {
                      method: "POST",
                      body: { lines, idempotency_key: key },
                    }),
                  "اتسجل المرتجع الجزئي ورجعت القطع للمخزون.",
                  "Partial return recorded and restocked.",
                );
              }
              if (ok) {
                moneyKeysRef.current.done(`${order.id}:partial-return`);
                setReturnQtys({});
                setReplacementVariants({});
              }
            }}
          >
            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={isAr ? "نوع العملية" : "Operation"}>
              {[
                ["return", isAr ? "مرتجع" : "Return"],
                ["exchange", isAr ? "استبدال" : "Exchange"],
              ].map(([value, text]) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={returnMode === value}
                  onClick={() => setReturnMode(value)}
                  className={returnMode === value ? btnAccent : btnGhost}
                >
                  {text}
                </button>
              ))}
            </div>
            <ul className="space-y-3">
              {(order.items || [])
                .filter((item) => returnableQuantity(item) > 0)
                .map((item) => {
                  const variant = parseItemVariant(item);
                  const qty = Number(returnQtys[item.id] || 0);
                  const options = variantOptions[item.id] || [];
                  return (
                    <li key={item.id} className="flex flex-wrap items-end gap-3 border-b border-border pb-3">
                      <span className="min-w-40 flex-1">
                        <span className="block text-[14px] font-semibold leading-[22px]">
                          <bdi>{variant.name}</bdi>
                        </span>
                        <span className={secondary}>
                          {variant.variant && <bdi>{variant.variant}</bdi>}
                          {isAr
                            ? ` · قابل للرجوع ${returnableQuantity(item)} من ${item.quantity}`
                            : ` · ${returnableQuantity(item)} of ${item.quantity} returnable`}
                        </span>
                      </span>
                      <label className={fieldLabel}>
                        {isAr ? "عدد الراجع" : "Returning"}
                        <input
                          type="number"
                          min="0"
                          max={returnableQuantity(item)}
                          value={returnQtys[item.id] ?? ""}
                          onChange={(e) =>
                            setReturnQtys((previous) => ({
                              ...previous,
                              [item.id]: e.target.value,
                            }))
                          }
                          className={cn(inputClass, "mt-1 w-24 tabular-nums")}
                        />
                      </label>
                      {returnMode === "exchange" && qty > 0 && (
                        <label className={fieldLabel}>
                          {isAr ? "المقاس/اللون البديل" : "Replacement size/colour"}
                          <select
                            value={replacementVariants[item.id] || ""}
                            onFocus={async () => {
                              if (!item.product_id || variantOptions[item.id]) return;
                              try {
                                const answer = await api(
                                  `/products/${item.product_id}/variants`,
                                );
                                setVariantOptions((previous) => ({
                                  ...previous,
                                  [item.id]: Array.isArray(answer) ? answer : answer?.items || [],
                                }));
                              } catch {
                                setFormError(
                                  isAr
                                    ? "تعذر تحميل مقاسات/ألوان الموديل."
                                    : "Could not load the model's variants.",
                                );
                              }
                            }}
                            onChange={(e) =>
                              setReplacementVariants((previous) => ({
                                ...previous,
                                [item.id]: e.target.value,
                              }))
                            }
                            className={cn(inputClass, "mt-1 w-56")}
                          >
                            <option value="">{isAr ? "اختار البديل" : "Choose replacement"}</option>
                            {options.map((option) => (
                              <option key={option.id} value={option.id}>
                                {option.title ||
                                  Object.values(option.option_values || {})
                                    .filter(Boolean)
                                    .join(" / ") ||
                                  [option.size, option.color].filter(Boolean).join(" / ") ||
                                  option.sku ||
                                  option.id}
                                {option.sku ? ` · ${option.sku}` : ""}
                                {option.price ? ` · ${money(option.price)}` : ""}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                    </li>
                  );
                })}
            </ul>
            {returnMode === "exchange" && (
              <label className={fieldLabel}>
                {isAr ? "مصاريف شحن الاستبدال (اختياري)" : "Exchange shipping (optional)"}
                <input
                  value={exchangeShipping}
                  onChange={(e) => setExchangeShipping(e.target.value)}
                  inputMode="decimal"
                  dir="ltr"
                  placeholder="0.00"
                  className={cn(inputClass, "mt-1 w-40 text-start tabular-nums")}
                />
              </label>
            )}
            <button type="submit" disabled={Boolean(busy)} className={btnAccent}>
              {(busy === "partial-return" || busy === "exchange") && (
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              )}
              {returnMode === "exchange"
                ? isAr
                  ? "تنفيذ الاستبدال"
                  : "Do the exchange"
                : isAr
                  ? "تسجيل المرتجع الجزئي"
                  : "Record partial return"}
            </button>
          </form>
        </section>
      )}

      {/* Cancel / return: two-step, at the end, never the primary. */}
      {moneyEditable &&
        ((order.status === "pending" || order.status === "confirmed") ||
          canReturnOrder(order)) && (
          <section
            className="mt-6 flex flex-wrap items-center gap-3"
            aria-label={isAr ? "إلغاء أو مرتجع" : "Cancel or return"}
          >
            <h2 className={sectionTitle}>{isAr ? "إلغاء / مرتجع" : "Cancel / return"}</h2>
            <div className="ms-auto flex flex-wrap gap-2">
              {(order.status === "pending" || order.status === "confirmed") &&
                paidCents > 0 && (
                  <span className="flex flex-wrap items-center gap-2 rounded-[8px] border border-warning/50 bg-warning-soft/40 p-2">
                    <span className="text-[12px] font-medium leading-[18px]">
                      {isAr
                        ? `الطلب مدفوع (${money(centsMoney(paidCents))}) — الاسترداد الأول من سجل الدفع، وبعدها الإلغاء. الإلغاء قبل الاسترداد مرفوض عشان الفلوس ما تضيعش.`
                        : `This order is paid (${money(centsMoney(paidCents))}) — refund first from the payment ledger, then cancel. Cancelling before the refund is refused so the money cannot vanish.`}
                    </span>
                    <button
                      type="button"
                      onClick={() => scrollToForm("order-payment-ledger")}
                      className={btnGhost}
                    >
                      {isAr ? "الاسترداد من سجل الدفع" : "Refund from the payment ledger"}
                    </button>
                  </span>
                )}
              {(order.status === "pending" || order.status === "confirmed") &&
                paidCents <= 0 &&
                (confirmingCancel ? (
                  <span className="flex flex-wrap items-center gap-2 rounded-[8px] border border-destructive/40 bg-destructive/5 p-2">
                    <span className="text-[12px] font-medium leading-[18px]">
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
                        ).then((ok) => ok && setConfirmingCancel(false))
                      }
                      className={btnDanger}
                    >
                      {isAr ? "نعم، إلغاء الطلب" : "Yes, cancel it"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmingCancel(false)}
                      className={btnGhost}
                    >
                      {isAr ? "تراجع" : "Keep order"}
                    </button>
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmingCancel(true)}
                    className={btnGhost}
                  >
                    {isAr ? "إلغاء الطلب" : "Cancel order"}
                  </button>
                ))}
              {canReturnOrder(order) &&
                (confirmingReturn ? (
                  <span className="flex flex-wrap items-center gap-2 rounded-[8px] border border-destructive/40 bg-destructive/5 p-2">
                    <span className="text-[12px] font-medium leading-[18px]">
                      {isAr
                        ? "المرتجع يرجع البضاعة للمخزون ويقفل الطلب، والفلوس لا تتحرك إلا باسترداد منفصل. متأكد؟"
                        : "The return restocks the goods and closes the order; money only moves through a separate refund. Sure?"}
                    </span>
                    <label className={fieldLabel}>
                      {isAr ? "سبب المرتجع" : "Return reason"}
                      <select
                        value={returnReason}
                        onChange={(e) => setReturnReason(e.target.value)}
                        className={cn(inputClass, "mt-1 h-8 w-auto")}
                      >
                        <option value="customer_return">
                          {isAr ? "مرتجع عميل" : "Customer return"}
                        </option>
                        <option value="delivery_failed">
                          {isAr ? "تعذر التسليم" : "Delivery failed"}
                        </option>
                      </select>
                    </label>
                    <button
                      type="button"
                      disabled={Boolean(busy)}
                      onClick={() =>
                        act(
                          "return",
                          () =>
                            api(`/orders/${order.id}/return`, {
                              method: "POST",
                              body: { reason: returnReason },
                            }),
                          "تم تسجيل المرتجع وإرجاع البضاعة للمخزون.",
                          "Return recorded and goods restocked.",
                        ).then((ok) => ok && setConfirmingReturn(false))
                      }
                      className={btnDanger}
                    >
                      {isAr ? "نعم، تسجيل المرتجع" : "Yes, record return"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmingReturn(false)}
                      className={btnGhost}
                    >
                      {isAr ? "تراجع" : "Keep order"}
                    </button>
                  </span>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmingReturn(true)}
                    className={btnGhost}
                  >
                    {isAr ? "تسجيل مرتجع" : "Record return"}
                  </button>
                ))}
            </div>
          </section>
        )}

      {/* Sticky next action. */}
      {!counterSale && (
        <div className="sticky bottom-0 mt-6 flex flex-wrap items-center gap-3 border-t border-border bg-card py-3">
          <div className="min-w-0">
            <span className={secondary}>{isAr ? "الخطوة الجاية" : "Next step"}</span>
            <span className="block text-[14px] font-bold leading-[22px]">
              {label(ACTION_LABELS[action], isAr, action)}
            </span>
          </div>
          <div className="ms-auto flex flex-wrap gap-2">
            <button type="button" onClick={() => setMessageOpen(true)} className={btnGhost}>
              {isAr ? "معاينة رسالة" : "Message preview"}
            </button>
            {editable && action === "confirm" && (
              <button
                type="button"
                disabled={
                  Boolean(busy) ||
                  confirmBlockers(order).filter((code) => code !== "reservation").length > 0
                }
                title={
                  confirmBlockers(order).filter((code) => code !== "reservation").length > 0
                    ? isAr
                      ? "كمّل العنوان/العربون من التنبيه فوق الأول"
                      : "Complete address/deposit above first"
                    : undefined
                }
                onClick={() => changeStatus("confirmed", "تم تأكيد الطلب.", "Order confirmed.")}
                className={btnAccent}
              >
                {busy === "status-confirmed" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "تأكيد الطلب" : "Confirm order"}
              </button>
            )}
            {editable && action === "prepare" && (
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() =>
                  changeStatus("processing", "بدأ تجهيز الطلب.", "Preparation started.")
                }
                className={btnAccent}
              >
                {busy === "status-processing" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "بدء التجهيز" : "Start preparing"}
              </button>
            )}
            {editable && action === "pickup_handover" && !confirmingPickup && (
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() => {
                  if (collectableCents > 0) {
                    setConfirmingPickup(true);
                    return;
                  }
                  changeStatus(
                    "delivered",
                    "تم تسليم الطلب للعميل من الفرع.",
                    "Order handed to the customer at the branch.",
                  );
                }}
                className={btnAccent}
              >
                {busy === "status-delivered" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "تسليم العميل من الفرع" : "Hand over at the branch"}
              </button>
            )}
            {editable && action === "pickup_handover" && confirmingPickup && (
              <span className="flex flex-wrap items-center gap-2 rounded-[8px] border border-warning/50 bg-warning-soft/40 p-2">
                <span className="text-[12px] font-medium leading-[18px]">
                  {isAr
                    ? `لسه في ${money(centsMoney(collectableCents))} مطلوب من العميل. حصّله الأول، أو سلّم الطلب على أي حال؟`
                    : `${money(centsMoney(collectableCents))} is still due from the customer. Collect it first, or hand over anyway?`}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setConfirmingPickup(false);
                    scrollToForm("order-manual-payment-form");
                  }}
                  className={btnGhost}
                >
                  {isAr ? "تسجيل الدفع الأول" : "Record payment first"}
                </button>
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={() =>
                    changeStatus(
                      "delivered",
                      "تم تسليم الطلب للعميل من الفرع.",
                      "Order handed to the customer at the branch.",
                    ).then((ok) => ok && setConfirmingPickup(false))
                  }
                  className={btnAccent}
                >
                  {isAr ? "التسليم على أي حال" : "Hand over anyway"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmingPickup(false)}
                  className={btnGhost}
                >
                  {isAr ? "تراجع" : "Keep"}
                </button>
              </span>
            )}
            {editable && action === "deliver" && (
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() =>
                  changeStatus(
                    "delivered",
                    "تم تأكيد تسليم الطلب إلى العميل.",
                    "Delivery to the customer confirmed.",
                  )
                }
                className={btnAccent}
              >
                {busy === "status-delivered" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "تم التسليم" : "Mark delivered"}
              </button>
            )}
            {(editable || moneyEditable) && action === "shipment_problem" && (
              <button
                type="button"
                onClick={() => scrollToForm("order-shipment-problem")}
                className={btnDanger}
              >
                {isAr ? "حل مشكلة التسليم" : "Resolve delivery problem"}
              </button>
            )}
            {editable && action === "ship" && (
              <button
                type="button"
                onClick={() => scrollToForm("order-shipment-form")}
                className={btnAccent}
              >
                {isAr ? "تسجيل شحنة يدوية" : "Record manual shipment"}
              </button>
            )}
            {moneyEditable && action === "collect_cod" && !pickup && (
              <button
                type="button"
                onClick={() => scrollToForm("order-cod-collection-form")}
                className={btnAccent}
              >
                {isAr ? "تحصيل عند الاستلام" : "Collect COD"}
              </button>
            )}
            {moneyEditable && action === "collect_cod" && pickup && (
              <button
                type="button"
                onClick={() => scrollToForm("order-manual-payment-form")}
                className={btnAccent}
              >
                {isAr ? "تسجيل دفع الاستلام" : "Record pickup payment"}
              </button>
            )}
            {moneyEditable && action === "settle_cod" && awaitingPayments[0] && (
              <button
                type="button"
                onClick={() => scrollToForm(`order-cod-settle-${awaitingPayments[0].id}`)}
                className={btnAccent}
              >
                {isAr ? "تسوية نقد المحصّل" : "Settle collected cash"}
              </button>
            )}
            {editable && action === "complete" && (
              <button
                type="button"
                disabled={Boolean(busy)}
                onClick={() => changeStatus("completed", "اكتمل الطلب.", "Order completed.")}
                className={btnAccent}
              >
                {busy === "status-completed" && (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {isAr ? "إتمام الطلب" : "Complete order"}
              </button>
            )}
          </div>
        </div>
      )}

      {messageOpen && (
        <MessagePreviewDialog
          order={{ ...order, remaining: centsMoney(collectableCents) }}
          isAr={isAr}
          moneyText={money(centsMoney(collectableCents))}
          onClose={() => setMessageOpen(false)}
        />
      )}
    </div>
  );
}

function MoneyRow({ label: text, hint, value, strong = false, text: isText = false }) {
  return (
    <div className="flex items-baseline gap-3 border-b border-border py-2.5 last:border-b-0">
      <span className="min-w-0">
        <span className="block text-[14px] leading-[22px] text-muted-foreground">{text}</span>
        {hint && <span className={cn(secondary, "block")}>{hint}</span>}
      </span>
      <span
        className={cn(
          "ms-auto shrink-0 text-end text-[14px] leading-[22px]",
          strong ? "font-bold" : "font-semibold",
          !isText && "tabular-nums",
        )}
      >
        <bdi>{value}</bdi>
      </span>
    </div>
  );
}

function SectionError({ isAr, onRetry }) {
  return (
    <p
      role="alert"
      className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-[14px] leading-[22px] text-destructive"
    >
      <span>
        {isAr
          ? "تعذر تحميل هذا الجزء — بقية الطلب ظاهرة كما هي."
          : "This section could not load — the rest of the order is shown as-is."}
      </span>
      <button type="button" onClick={onRetry} className="shrink-0 font-semibold underline">
        {isAr ? "إعادة المحاولة" : "Retry"}
      </button>
    </p>
  );
}

function OrderSteps({ order, cod, isAr }) {
  if (["cancelled", "returned", "refunded"].includes(order.status)) {
    return (
      <p
        className={cn(
          "mt-4 rounded-[12px] border px-4 py-3 text-[14px] font-semibold leading-[22px]",
          order.status === "cancelled"
            ? "border-border bg-muted/50 text-muted-foreground"
            : "border-destructive/40 bg-destructive/5 text-destructive",
        )}
      >
        {label(STATUS_LABELS[order.status], isAr, order.status)}
        {order.status === "returned" &&
          (isAr
            ? " — البضاعة رجعت للمخزون، وأي فلوس تتحرك باسترداد منفصل من سجل الدفع."
            : " — goods are back in stock; any money moves through a separate refund in the ledger.")}
      </p>
    );
  }
  const steps = isAr
    ? ["تأكيد", "تجهيز", "خروج", "تسليم", "تحصيل وتوريد"]
    : ["Confirm", "Prepare", "Leave", "Deliver", "Collect & settle"];
  const moneyDone = cod.remaining === 0 && cod.awaiting === 0;
  const current =
    order.status === "pending"
      ? 0
      : order.status === "confirmed"
        ? 1
        : order.status === "processing"
          ? 2
          : order.status === "shipped"
            ? 3
            : order.status === "delivered"
              ? moneyDone
                ? 5
                : 4
              : 5;
  return (
    <ol
      className="mt-4 flex items-center"
      aria-label={isAr ? "تقدم الطلب" : "Order progress"}
    >
      {steps.map((text, index) => {
        const done = index < current;
        const now = index === current;
        return (
          <React.Fragment key={text}>
            {index > 0 && (
              <span aria-hidden="true" className="mx-2 h-px min-w-4 flex-1 bg-border" />
            )}
            <li
              aria-current={now ? "step" : undefined}
              className={cn(
                "flex shrink-0 items-center gap-1.5 text-[12px] font-semibold leading-[18px]",
                done ? "text-primary" : now ? "text-foreground" : "text-muted-foreground",
              )}
            >
              <span
                aria-hidden="true"
                className={cn(
                  "grid h-6 w-6 place-items-center rounded-full border text-[12px] tabular-nums",
                  done
                    ? "border-primary bg-primary text-primary-foreground"
                    : now
                      ? "border-primary text-primary"
                      : "border-border text-muted-foreground",
                )}
              >
                {done ? <Check className="h-3.5 w-3.5" /> : index + 1}
              </span>
              <span className="hidden sm:inline">{text}</span>
            </li>
          </React.Fragment>
        );
      })}
    </ol>
  );
}

/**
 * Message preview: copy it, or open the conversation and send it by
 * hand. There is deliberately no send button here — no auto-send.
 */
function MessagePreviewDialog({ order, isAr, moneyText, onClose }) {
  const [text, setText] = useState(() => messagePreview(order, isAr, moneyText));
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const closeRef = useRef(null);
  const dialogRef = useRef(null);

  useEffect(() => {
    const previouslyFocused = document.activeElement;
    closeRef.current?.focus();
    function onKey(event) {
      if (event.key === "Escape") onClose();
      if (event.key !== "Tab" || !dialogRef.current) return;
      const focusables = dialogRef.current.querySelectorAll(
        'button, [href], textarea, input, select, [tabindex]:not([tabindex="-1"])',
      );
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      if (previouslyFocused instanceof HTMLElement) previouslyFocused.focus();
    };
  }, [onClose]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setCopyFailed(false);
    } catch {
      setCopied(false);
      setCopyFailed(true);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-foreground/40 p-4"
      role="presentation"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={isAr ? "معاينة رسالة للعميل" : "Customer message preview"}
        className="w-full max-w-[520px] rounded-[12px] border border-border bg-card p-4"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start gap-3">
          <div>
            <h2 className={sectionTitle}>
              {isAr ? "معاينة رسالة للعميل" : "Customer message preview"}
            </h2>
            <p className={secondary}>
              {isAr
                ? "مفيش إرسال تلقائي من هنا. انسخ الرسالة، أو افتح المحادثة وابعتها بنفسك."
                : "Nothing sends automatically from here. Copy the message, or open the conversation and send it yourself."}
            </p>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label={isAr ? "إغلاق" : "Close"}
            className={cn(
              "ms-auto grid h-9 w-9 shrink-0 place-items-center rounded-[8px] border border-input text-muted-foreground hover:bg-muted",
              focusRing,
            )}
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <label className={cn(fieldLabel, "mt-3")}>
          {isAr ? "نص الرسالة" : "Message text"}
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={4}
            className={cn(inputClass, "mt-1 h-auto py-2 leading-[22px]")}
          />
        </label>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" onClick={copy} className={btnPrimary}>
            <Copy className="h-4 w-4" aria-hidden="true" />
            {copied
              ? isAr
                ? "اتنسخت"
                : "Copied"
              : isAr
                ? "نسخ الرسالة"
                : "Copy message"}
          </button>
          {copyFailed && (
            <span role="alert" className="text-[12px] font-medium leading-[18px] text-destructive">
              {isAr
                ? "تعذر النسخ تلقائيًا — حدّد النص وانسخه يدويًا."
                : "Copying failed — select the text and copy it manually."}
            </span>
          )}
          {order.conversation_id && (
            <Link to={`/inbox?conversation=${order.conversation_id}`} className={btnGhost}>
              <MessageCircle className="h-4 w-4" aria-hidden="true" />
              {isAr ? "فتح المحادثة" : "Open conversation"}
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Print-only section: the loaded queue, a picking list, or a COD
 * label — whichever was asked for, honestly labelled as loaded/shown.
 */
function PrintableSection({ kind, isAr, stage, rows, detail }) {
  if (!kind) return null;
  const money = (value, currency) => formatCurrency(Number(value), false, currency);
  return (
    <div className="hidden print:block" aria-hidden="true">
      {kind === "queue" && (
        <div>
          <h1 className="text-[20px] font-bold leading-[28px]">
            {isAr ? "الطلبات" : "Orders"} · {isAr ? stage.labelAr : stage.labelEn}
          </h1>
          <p className={secondary}>
            {isAr
              ? `الطلبات المحمّلة المعروضة فقط (${rows.length}) — ليست بالضرورة كل المرحلة.`
              : `Loaded orders shown only (${rows.length}) — not necessarily the whole stage.`}
          </p>
          <table className="mt-3 w-full border-collapse text-[14px] leading-[22px]">
            <thead>
              <tr className="border-b border-border text-start">
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "الطلب" : "Order"}</th>
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "العميل" : "Customer"}</th>
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "القطع" : "Pieces"}</th>
                <th className="py-2 pe-3 text-start font-semibold">{isAr ? "الحالة" : "Status"}</th>
                <th className="py-2 text-end font-semibold">{isAr ? "الإجمالي" : "Total"}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-border">
                  <td className="py-2 pe-3 tabular-nums">{row.number}</td>
                  <td className="py-2 pe-3">{row.customer_name || "—"}</td>
                  <td className="py-2 pe-3 tabular-nums">{row.pieces_count ?? "—"}</td>
                  <td className="py-2 pe-3">{label(STATUS_LABELS[row.status], isAr, row.status)}</td>
                  <td className="py-2 text-end tabular-nums">
                    {money(row.grand_total, row.currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(kind === "picking" || kind === "label" || kind === "invoice") && detail?.order && (
        <div>
          <h1 className="text-[20px] font-bold leading-[28px]">
            {kind === "picking"
              ? isAr
                ? "قائمة تجهيز"
                : "Picking list"
              : kind === "invoice"
                ? isAr
                  ? "فاتورة طلب"
                  : "Order invoice"
                : isAr
                  ? "ملصق COD"
                  : "COD label"}{" "}
            · {detail.order.number}
          </h1>
          <p className="mt-1 text-[14px] leading-[22px]">
            {detail.order.customer_name || "—"}
            {detail.order.customer_phone ? ` · ${detail.order.customer_phone}` : ""}
          </p>
          {kind === "label" && (
            <>
              <p className="mt-1 text-[14px] leading-[22px]">
                {addressFields(detail.order.shipping_address, isAr)
                  .map((row) => `${row.label}: ${row.value}`)
                  .join(" · ") || (isAr ? "العنوان غير ظاهر" : "Address not shown")}
              </p>
              <p className="mt-3 text-[24px] font-bold leading-8 tabular-nums">
                {isAr ? "المطلوب عند التسليم: " : "Due on delivery: "}
                {money(
                  detail.order.remaining ??
                    centsMoney(
                      Math.max(
                        moneyCents(detail.order.grand_total) -
                          moneyCents(detail.order.net_collected),
                        0,
                      ),
                    ),
                  detail.order.currency,
                )}
              </p>
            </>
          )}
          {kind === "invoice" && (
            <>
              <table className="mt-3 w-full border-collapse text-[14px] leading-[22px]">
                <tbody>
                  {(detail.order.items || []).map((item) => {
                    const variant = parseItemVariant(item);
                    return (
                      <tr key={item.id} className="border-b border-border">
                        <td className="py-2 pe-3 font-semibold">{variant.name}</td>
                        <td className="py-2 pe-3">{variant.variant || "—"}</td>
                        <td className="py-2 pe-3 tabular-nums">{item.quantity}×</td>
                        <td className="py-2 pe-3 tabular-nums">{money(item.unit_price, detail.order.currency)}</td>
                        <td className="py-2 text-end tabular-nums">{money(item.total, detail.order.currency)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="mt-3 text-[16px] font-bold leading-6 tabular-nums">
                {isAr ? "الإجمالي: " : "Total: "}
                {money(detail.order.grand_total, detail.order.currency)}
                {moneyCents(detail.order.discount_total ?? detail.order.discount) !== 0 &&
                  ` · ${isAr ? "بعد خصم" : "after discount"} ${money(detail.order.discount_total ?? detail.order.discount, detail.order.currency)}`}
                {!detail.order.channel?.includes("pos") && moneyCents(detail.order.shipping_total ?? detail.order.shipping) !== 0 &&
                  ` · ${isAr ? "منه شحن" : "incl. shipping"} ${money(detail.order.shipping_total ?? detail.order.shipping, detail.order.currency)}`}
              </p>
              <p className="mt-1 text-[14px] leading-[22px] tabular-nums">
                {isAr ? "وصل المحل: " : "Received in shop: "}
                {money(detail.order.received_in_shop ?? detail.order.net_collected ?? "0", detail.order.currency)}
                {" · "}
                {isAr ? "المتبقي: " : "Remaining: "}
                {money(detail.order.remaining ?? "0", detail.order.currency)}
              </p>
            </>
          )}
          {kind === "picking" && (
            <table className="mt-3 w-full border-collapse text-[14px] leading-[22px]">
              <tbody>
                {(detail.order.items || []).map((item) => {
                  const variant = parseItemVariant(item);
                  return (
                    <tr key={item.id} className="border-b border-border">
                      <td className="py-2 pe-3">☐</td>
                      <td className="py-2 pe-3 font-semibold">{variant.name}</td>
                      <td className="py-2 pe-3">{variant.variant || "—"}</td>
                      <td className="py-2 pe-3 tabular-nums">{item.sku || "—"}</td>
                      <td className="py-2 text-end tabular-nums">{item.quantity}×</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
