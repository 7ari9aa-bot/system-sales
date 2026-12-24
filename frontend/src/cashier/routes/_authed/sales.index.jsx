import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Bell, Download, FilePlus2, Printer } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import SalesLogFilters from "@/cashier/components/sales/SalesLogFilters";
import SalesLogTable from "@/cashier/components/sales/SalesLogTable";
import LogBadge from "@/cashier/components/sales/LogBadge";
import InvoiceDrawer, { STATUS_META } from "@/cashier/components/sales/InvoiceDrawer";
import ReceiptDialog from "@/cashier/components/pos/ReceiptDialog";
import VoidInvoiceDialog from "@/cashier/components/sales/VoidInvoiceDialog";
import ManagerPinPrompt from "@/cashier/components/sales/ManagerPinPrompt";
import { useShiftList, useWorkingSession } from "@/cashier/api/useShifts";
import { useAllShiftSales } from "@/cashier/api/usePosSale";
import PendingRefundsPanel from "@/cashier/components/returns/PendingRefundsPanel";
import { mergePendingRefunds, withoutPendingRefund } from "@/cashier/api/pendingRefunds";
import { posApi } from "@/cashier/api/posApi";
import { createIntentStore } from "@/cashier/api/intentStore";
import { receiptFromApi } from "@/cashier/api/receiptAdapter";
import { etaLabel, filterRows, totalsOf } from "@/cashier/api/salesLog";
import { shopDayOf, shopToday } from "@/cashier/lib/period";
import { fmtDateTime, fmtInt, fmtMoney, fmtMoneyShort } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";

const BTN =
  "inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--ds-line-strong)] bg-white px-3 text-[14px] font-semibold text-[var(--ds-ink)] hover:bg-[var(--ds-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50";
const BTN_PRIMARY =
  "inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--ds-ink)] bg-[var(--ds-ink)] px-3 text-[14px] font-semibold !text-white disabled:cursor-not-allowed disabled:opacity-50";
const SUB = "block text-[12px] font-normal leading-[18px] text-[var(--ds-ink-muted)]";

const DEFAULT_FILTERS = { period: "today", from: "", to: "", term: "", status: "", payment: "", sessionId: "" };

function periodRange(filters, now = new Date()) {
  const today = shopToday(now);
  const shiftDay = (key, days) =>
    new Date(Date.parse(`${key}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
  switch (filters.period) {
    case "today":
      return { from: today, to: today };
    case "yesterday": {
      const y = shiftDay(today, -1);
      return { from: y, to: y };
    }
    case "week":
      return { from: shiftDay(today, -6), to: today };
    case "month":
      return { from: shiftDay(today, -29), to: today };
    case "custom":
      return { from: filters.from, to: filters.to };
    default:
      return { from: "", to: "" };
  }
}

function cairoDateLine(now = new Date()) {
  return new Intl.DateTimeFormat("ar-EG-u-nu-latn", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Africa/Cairo",
  }).format(now);
}

const escHtml = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function printHtml(title, bodyHtml) {
  const win = window.open("", "_blank", "width=800,height=900");
  if (!win) {
    toast.error("المتصفح منع نافذة الطباعة — اسمح بالنوافذ المنبثقة وحاول تاني");
    return;
  }
  win.document.write(
    `<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>${title}</title>` +
      `<style>body{font-family:'IBM Plex Sans Arabic',Tahoma,Arial,sans-serif;padding:24px;color:#17242b}` +
      `table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #e3e8ea;padding:6px;text-align:right}` +
      `.num{font-variant-numeric:tabular-nums}.center{text-align:center}</style></head><body>${bodyHtml}</body></html>`,
  );
  win.document.close();
  win.focus();
  win.print();
}

export default function SalesLogPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const intentsRef = useRef(null);
  intentsRef.current ??= createIntentStore();

  const [filters, setFilters] = useState(() => ({
    ...DEFAULT_FILTERS,
    period: searchParams.get("period") || DEFAULT_FILTERS.period,
    from: searchParams.get("from") || "",
    to: searchParams.get("to") || "",
    term: searchParams.get("q") || "",
    status: searchParams.get("status") || "",
    payment: searchParams.get("payment") || "",
    sessionId: searchParams.get("shift") || "",
  }));
  const [receipt, setReceipt] = useState(null);
  const [voidInvoice, setVoidInvoice] = useState(null);
  const [voidError, setVoidError] = useState(null);
  const [voidPending, setVoidPending] = useState(false);
  const [pendingRefunds, setPendingRefunds] = useState([]);
  const [manualReversals, setManualReversals] = useState([]);
  const [showPending, setShowPending] = useState(false);
  const [pinPrompt, setPinPrompt] = useState(null); // {actionLabel, retry}
  const [lastUpdated, setLastUpdated] = useState(null);
  const [newCount, setNewCount] = useState(0);
  const seenCountRef = useRef(null);

  const shiftsQuery = useShiftList();
  const shifts = useMemo(() => shiftsQuery.data ?? [], [shiftsQuery.data]);
  const salesQuery = useAllShiftSales(shifts, { enabled: true });
  const working = useWorkingSession();
  const openSessionId = working.data?.session?.id ?? working.data?.id ?? null;
  const hasOpenSession = working.data?.status === "open" && Boolean(openSessionId);
  const openShift = shifts.find((s) => s.id === openSessionId);

  const allRows = useMemo(() => salesQuery.data ?? [], [salesQuery.data]);
  const range = periodRange(filters);
  const rows = useMemo(
    () => filterRows(allRows, { ...filters, from: range.from, to: range.to }),
    [allRows, filters, range.from, range.to],
  );
  const totals = useMemo(() => totalsOf(rows), [rows]);
  const pendingTotal = pendingRefunds.reduce((s, r) => s + Number(r.amount ?? 0), 0);
  const etaStuck = rows.filter(
    (r) => r.etaStatus === "rejected" || r.etaStatus === "failed" || (r.status === "cancelled" && !r.etaReturnStatus),
  ).length;
  const bellCount = pendingRefunds.length + etaStuck;

  // Band under the table: payment / status / ETA split of exactly the
  // displayed rows, so a short day fills the screen with its own facts
  // instead of a bordered void under the last invoice.
  const band = useMemo(() => {
    const pay = new Map();
    const status = new Map();
    let etaApproved = 0;
    let etaPending = 0;
    let etaStuckBand = 0;
    for (const r of rows) {
      status.set(r.status, (status.get(r.status) ?? 0) + 1);
      if (r.status !== "cancelled") {
        for (const payRow of r.payments ?? []) pay.set(payRow.label, (pay.get(payRow.label) ?? 0) + payRow.amount);
        if (r.remaining > 0) pay.set("آجل على الحساب", (pay.get("آجل على الحساب") ?? 0) + r.remaining);
      }
      if (r.etaStatus === "rejected" || r.etaStatus === "failed" || (r.status === "cancelled" && !r.etaReturnStatus)) etaStuckBand += 1;
      else if (r.etaStatus === "reported" || r.etaStatus === "cleared" || r.etaReturnStatus === "reported" || r.etaReturnStatus === "cleared") etaApproved += 1;
      else if (r.etaStatus || r.etaReturnStatus) etaPending += 1;
    }
    return {
      pay: [...pay.entries()].sort((a, b) => b[1] - a[1]),
      status: ["paid", "partial", "partial_return", "returned", "cancelled"]
        .filter((k) => status.get(k))
        .map((k) => [STATUS_META[k]?.label ?? k, status.get(k)]),
      eta: [
        ["معتمد عند المصلحة", etaApproved],
        ["قيد التحقق / الإرسال", etaPending],
        ["متعثر — يحتاج متابعة", etaStuckBand],
        ["بلا حالة مسجلة بعد", rows.length - etaApproved - etaPending - etaStuckBand],
      ].filter(([, n]) => n > 0),
    };
  }, [rows]);

  const activeCount = ["term", "status", "payment", "sessionId"].filter((k) => filters[k]).length +
    (filters.period !== DEFAULT_FILTERS.period ? 1 : 0);
  const shiftById = useMemo(() => new Map(shifts.map((s) => [s.id, s])), [shifts]);
  const drawerRow = useMemo(() => {
    const id = searchParams.get("invoice");
    return id ? allRows.find((r) => r.id === id) ?? null : null;
  }, [searchParams, allRows]);

  // Filters + open invoice live in the URL: shareable, back-button honest.
  useEffect(() => {
    const next = new URLSearchParams(searchParams);
    const put = (key, value, fallback = "") => {
      if (value && value !== fallback) next.set(key, value);
      else next.delete(key);
    };
    put("period", filters.period, DEFAULT_FILTERS.period);
    put("from", filters.from);
    put("to", filters.to);
    put("q", filters.term);
    put("status", filters.status);
    put("payment", filters.payment);
    put("shift", filters.sessionId);
    if (next.toString() !== searchParams.toString()) setSearchParams(next, { replace: true });
  }, [filters]);

  const openDrawer = useCallback(
    (row) => {
      const next = new URLSearchParams(searchParams);
      next.set("invoice", row.id);
      setSearchParams(next);
    },
    [searchParams, setSearchParams],
  );
  const closeDrawer = useCallback(() => {
    const next = new URLSearchParams(searchParams);
    next.delete("invoice");
    setSearchParams(next);
  }, [searchParams, setSearchParams]);

  const loadPending = useCallback(() => {
    posApi
      .listPendingRefunds()
      .then((list) => setPendingRefunds((prev) => mergePendingRefunds(prev, list)))
      .catch(() => {});
  }, []);

  useEffect(loadPending, [loadPending]);

  // Polite liveness: re-read every minute; new invoices announce themselves
  // instead of jumping the scroll or stealing focus.
  useEffect(() => {
    if (salesQuery.data === undefined) return;
    setLastUpdated(new Date());
    if (seenCountRef.current === null) seenCountRef.current = allRows.length;
    else if (allRows.length > seenCountRef.current) setNewCount(allRows.length - seenCountRef.current);
  }, [salesQuery.data, allRows.length]);

  useEffect(() => {
    const timer = setInterval(() => {
      salesQuery.refetch();
      loadPending();
    }, 60_000);
    return () => clearInterval(timer);
  }, []);

  async function printRow(row) {
    try {
      const detail = await posApi.receipt(row.id);
      setReceipt(receiptFromApi(detail, { cashier: row.cashier ?? "" }));
    } catch {
      toast.error("تعذّر تحميل الفاتورة للطباعة");
    }
  }

  function giftReceipt(row, invoice) {
    const items = (invoice?.items ?? row.items ?? [])
      .map((i) => `<tr><td>${escHtml(i.name ?? i.title ?? "")}</td><td class="num">${escHtml(i.qty ?? i.quantity ?? "")} قطعة</td></tr>`)
      .join("");
    printHtml(
      `إيصال هدية ${row.number}`,
      `<div class="center"><h2>إيصال هدية</h2><p>إثبات شراء بلا سعر — الاستبدال خلال 14 يومًا بالإيصال ده</p></div>` +
        `<table>${items}</table><p class="center num">الفاتورة الأصلية: ${escHtml(row.number)}</p>` +
        `<p class="center num">||||| ${escHtml(row.number)} |||||</p>`,
    );
    toast.success("اتجهّز إيصال الهدية للطباعة — من غير أي سعر");
  }

  function whatsappReceipt(row, { phone, message }) {
    const digits = phone.replace(/[^\d]/g, "").replace(/^0/, "20");
    window.open(`https://wa.me/${digits}?text=${encodeURIComponent(message)}`, "_blank", "noopener");
    toast.success("اتفتح واتساب بالرسالة بعد معاينتك — الإرسال يدوي، مفيش إرسال تلقائي");
  }

  async function emailReceipt(row, email) {
    await posApi.emailReceipt(row.id, email);
    toast.success("اتبعت الإيصال بالبريد");
  }

  async function moneyAction(kind, row, payload) {
    if (!hasOpenSession) {
      toast.error("الحركة دي تحتاج وردية مفتوحة — افتح اليوم أولاً");
      throw new Error("no open session");
    }
    try {
      if (kind === "collect") {
        const res = await posApi.collectRemaining(
          openSessionId,
          { orderId: row.orderId, amount: payload.amount, method: payload.method },
          intentsRef.current.take("collect", { orderId: row.orderId, ...payload }),
        );
        intentsRef.current.done("collect");
        toast.success(`اتحصّل ${fmtMoney(payload.amount)} من فاتورة ${row.number} — المتبقي ${fmtMoney(res.remaining)}`);
      } else {
        const res = await posApi.priceAdjustment(
          openSessionId,
          { orderId: row.orderId, amount: payload.amount, reason: payload.reason },
          intentsRef.current.take("adjust", { orderId: row.orderId, ...payload }),
        );
        intentsRef.current.done("adjust");
        setPendingRefunds((prev) => mergePendingRefunds(prev, res?.awaiting_confirmation));
        setManualReversals(res?.terminal_only ?? []);
        toast.success(`اتسجل الرد الجزئي بمستند ${res.receipt_number} — المخزون ما اتحركش`);
      }
      await salesQuery.refetch();
    } catch (e) {
      if (e?.status === 403 && kind === "adjust") {
        setPinPrompt({ actionLabel: "تعديل سعر / رد جزئي", retry: () => moneyAction(kind, row, payload) });
        return;
      }
      toast.error(e?.message || "الخادم رفض الحركة");
      throw e;
    }
  }

  async function confirmVoid({ orderId, reason }) {
    if (voidPending) return;
    if (!hasOpenSession) {
      setVoidError("لا توجد وردية مفتوحة تُرد منها الأموال. افتح اليوم أولاً.");
      return;
    }
    setVoidPending(true);
    setVoidError(null);
    try {
      const res = await posApi.voidSale(
        openSessionId,
        { orderId, reason },
        intentsRef.current.take("void", { sessionId: openSessionId, orderId, reason }),
      );
      intentsRef.current.done("void");
      toast.success(
        `أُلغيت الفاتورة ${voidInvoice?.number ?? ""} — مستند الإلغاء ${res?.void_receipt_number ?? ""}، وإيصال المرتجع الإلكتروني في طريقه للمصلحة`.trim(),
      );
      setPendingRefunds((prev) => mergePendingRefunds(prev, res?.awaiting_confirmation));
      setManualReversals(res?.terminal_only ?? []);
      setVoidInvoice(null);
      await salesQuery.refetch();
    } catch (e) {
      if (e?.status === 403) {
        setPinPrompt({ actionLabel: "إلغاء الفاتورة", retry: () => confirmVoid({ orderId, reason }) });
      } else {
        setVoidError(e?.message || "الخادم رفض الإلغاء");
      }
    } finally {
      setVoidPending(false);
    }
  }

  function exportRows() {
    const periodLabel =
      filters.period === "custom"
        ? `${filters.from || "بداية"}-إلى-${filters.to || "اليوم"}`
        : { today: "اليوم", yesterday: "أمس", week: "أسبوع", month: "شهر", all: "كل-الفترات" }[filters.period];
    exportCsv(
      `سجل-المبيعات-${periodLabel}-${shopToday()}.csv`,
      [
        { header: "رقم الفاتورة", key: "number" },
        { header: "التاريخ والوقت", value: (r) => fmtDateTime(r.date) },
        { header: "يوم القاهرة", value: (r) => shopDayOf(r.date) },
        { header: "العميل", key: "customerName" },
        { header: "موبايل العميل", key: "customerPhone" },
        { header: "عدد القطع", key: "pieces" },
        { header: "عدد القطع صافي", key: "piecesNet" },
        { header: "طريقة الدفع", value: (r) => r.paymentLabel },
        { header: "الكاشير", key: "cashier" },
        { header: "الوردية", value: (r) => shiftById.get(r.sessionId)?.number ?? "" },
        { header: "الإجمالي قبل المرتجعات", key: "total" },
        { header: "المرتجعات", key: "returnedTotal" },
        { header: "الصافي بعد المرتجعات", key: "netTotal" },
        { header: "المتبقي على العميل", key: "remaining" },
        { header: "الحالة", value: (r) => STATUS_META[r.status]?.label ?? r.status },
        { header: "استبدال", value: (r) => (r.isExchange ? "نعم" : "") },
        { header: "محسوبة في المبيعات", value: (r) => (r.status === "cancelled" ? "لا — ملغاة" : "نعم") },
        { header: "الإيصال الإلكتروني", value: (r) => etaLabel(r) },
      ],
      rows,
    );
    toast.success(`تم تصدير ${rows.length} فاتورة معروضة بعد الفلاتر كملف CSV يفتح في Excel`);
  }

  function printDaySummary() {
    const byMethod = {};
    rows
      .filter((r) => r.status !== "cancelled")
      .forEach((r) =>
        (r.payments ?? []).forEach((p) => {
          byMethod[p.label] = (byMethod[p.label] ?? 0) + p.amount;
        }),
      );
    const methodRows = Object.entries(byMethod)
      .map(([label, amount]) => `<tr><td>${label}</td><td class="num">${fmtMoney(amount)}</td></tr>`)
      .join("");
    printHtml(
      "ملخص مبيعات اليوم",
      `<h2>ملخص مبيعات ${filters.period === "today" ? "اليوم" : "الفترة المعروضة"}</h2>` +
        `<p>${cairoDateLine()} · حدود اليوم بتوقيت القاهرة</p><table>` +
        `<tr><td>صافي المبيعات</td><td class="num">${fmtMoney(totals.net)}</td></tr>` +
        `<tr><td>إجمالي قبل المرتجعات</td><td class="num">${fmtMoney(totals.total)}</td></tr>` +
        `<tr><td>المرتجعات</td><td class="num">${fmtMoney(totals.returned)}</td></tr>` +
        `<tr><td>ملغاة خارج المبيعات</td><td class="num">${fmtMoney(totals.voided)}</td></tr>` +
        `<tr><td>متبقي على العملاء</td><td class="num">${fmtMoney(totals.remaining)}</td></tr>` +
        `<tr><td>ردود معلّقة على الماكينة</td><td class="num">${fmtMoney(pendingTotal)}</td></tr>${methodRows}</table>`,
    );
  }

  const columns = [
    {
      key: "number",
      width: "13%",
      header: "رقم الفاتورة",
      sortValue: (r) => r.date,
      render: (inv) => (
        <span>
          <span className={`num font-bold ${inv.status === "cancelled" ? "line-through" : "text-[var(--ds-action)]"}`}>
            {inv.number}
          </span>
          {inv.isExchange ? (
            <span className="ms-1.5">
              <LogBadge label="استبدال" tone="accent" />
            </span>
          ) : null}
          {(inv.items ?? []).length ? (
            <span className={`${SUB} max-w-full truncate`} title={inv.items.map((i) => i.name).filter(Boolean).join("، ")}>
              {inv.items[0]?.name}
              {inv.items.length > 1 ? ` +${fmtInt(inv.items.length - 1)} صنف` : ""}
            </span>
          ) : null}
          {etaLabel(inv) ? <span className={SUB}>{etaLabel(inv)}</span> : null}
        </span>
      ),
    },
    {
      key: "date",
      width: "10%",
      header: "الوقت",
      sortValue: (r) => r.date,
      render: (inv) => <span className="num text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">{fmtDateTime(inv.date)}</span>,
    },
    {
      key: "customer",
      width: "12%",
      header: "العميل",
      sortValue: (r) => r.customerName,
      render: (inv) => (
        <span className="block max-w-[150px] xl:max-w-[220px] truncate" title={inv.customerName}>
          {inv.customerName}
          {inv.customerPhone ? (
            <span className={SUB}>
              <bdi className="num" dir="ltr">{inv.customerPhone}</bdi>
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "pieces",
      width: "6%",
      header: "القطع",
      align: "end",
      sortValue: (r) => r.pieces,
      render: (inv) => (
        <span className="num">
          {fmtInt(inv.pieces)}
          {(inv.items ?? []).length ? <span className={SUB}>{fmtInt(inv.items.length)} صنف</span> : null}
        </span>
      ),
    },
    {
      key: "payment",
      width: "10%",
      header: "الدفع",
      sortable: false,
      render: (inv) => (
        <span>
          {inv.paymentLabel || "—"}
          {(inv.payments ?? []).length > 1 ? (
            <span className={`${SUB} num`}>
              {inv.payments.map((pay) => `${pay.label} ${fmtMoney(pay.amount)}`).join(" · ")}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "cashier",
      width: "13%",
      header: "الكاشير · الوردية",
      sortable: false,
      render: (inv) => (
        <span>
          {inv.cashier || "—"}
          <span className={`${SUB} num`}>{shiftById.get(inv.sessionId)?.number ?? ""}</span>
        </span>
      ),
    },
    {
      key: "total",
      width: "12%",
      header: "الإجمالي",
      align: "end",
      sortValue: (r) => r.total,
      render: (inv) => (
        <span className="num font-semibold">
          {fmtMoney(inv.total)}
          {inv.returnedTotal > 0 ? (
            <>
              <span className={SUB}>مرتجع {fmtMoney(inv.returnedTotal)}</span>
              <span className={SUB}>صافي {fmtMoney(inv.netTotal)}</span>
            </>
          ) : null}
          {inv.remaining > 0 ? <span className={SUB}>متبقي {fmtMoney(inv.remaining)}</span> : null}
        </span>
      ),
    },
    {
      key: "status",
      width: "8%",
      header: "الحالة",
      sortable: false,
      render: (inv) => (
        <LogBadge label={STATUS_META[inv.status]?.label ?? inv.status} tone={STATUS_META[inv.status]?.tone} />
      ),
    },
    {
      key: "actions",
      width: "16%",
      header: "الإجراءات",
      sortable: false,
      align: "end",
      render: (inv) => (
        <span className="flex justify-end gap-0.5" onClick={(e) => e.stopPropagation()}>
          <button type="button" className={`${BTN} h-8 px-1.5 text-[12px]`} onClick={() => openDrawer(inv)}>
            التفاصيل
          </button>
          <button type="button" className={`${BTN} h-8 px-1.5 text-[12px]`} onClick={() => printRow(inv)}>
            طباعة
          </button>
          <button type="button" className={`${BTN} h-8 px-1.5 text-[12px]`} onClick={() => openDrawer(inv)}>
            إرسال
          </button>
        </span>
      ),
    },
  ];

  const loading = salesQuery.isLoading || shiftsQuery.isLoading;
  const firstDay = !loading && !salesQuery.isError && allRows.length === 0;
  const periodWord = filters.period === "today" ? "اليوم" : "الفترة";
  const cards = [
    {
      hero: true,
      label: `صافي مبيعات ${periodWord} في المعروض`,
      value: fmtMoneyShort(totals.net),
      basis: `بعد المرتجعات · الملغاة بره الحساب · ${fmtInt(totals.count)} فاتورة`,
    },
    {
      label: "إجمالي قبل المرتجعات",
      value: fmtMoneyShort(totals.total),
      basis: `بعد الخصم · ${fmtInt(totals.pieces)} قطعة`,
    },
    {
      label: "المرتجعات",
      value: fmtMoneyShort(totals.returned),
      basis: `${fmtInt(totals.returnedCount)} فاتورة${totals.exchangeCount ? ` · منها استبدال ${fmtMoneyShort(totals.exchangeTotal)}` : ""}`,
    },
    {
      label: "متبقي على العملاء",
      value: fmtMoneyShort(totals.remaining),
      basis: totals.remainingCount ? `${fmtInt(totals.remainingCount)} فاتورة آجل/عربون` : "مفيش آجل مفتوح في المعروض",
      problem: totals.remaining > 0,
    },
    {
      label: "ردود معلّقة على الماكينة",
      value: fmtMoneyShort(pendingTotal),
      basis: pendingRefunds.length ? `${fmtInt(pendingRefunds.length)} رد بانتظار رقم المرجع` : "مفيش ردود معلّقة",
      problem: pendingRefunds.length > 0,
    },
  ];

  return (
    <div className="-m-4 flex h-[calc(100dvh-48px)] min-h-0 flex-col gap-3 bg-white p-5 text-[var(--ds-ink)] sm:-m-6 lg:-m-8 lg:h-dvh">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0">
          <h1 className="text-[20px] font-bold leading-7">سجل المبيعات</h1>
          <p className="text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
            <span className="me-1 inline-block h-2 w-2 rounded-full bg-[var(--ds-success)]" aria-hidden="true" />
            {cairoDateLine()} · اليوم بتوقيت القاهرة
            {hasOpenSession ? ` · ${openShift?.number ?? "وردية"} مفتوحة` : " · مفيش وردية مفتوحة"}
            {lastUpdated ? ` · آخر تحديث ${fmtDateTime(lastUpdated.toISOString())}` : ""}
          </p>
        </div>
        <div className="ms-auto flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={`${BTN} relative`}
            aria-label={`الإشعارات${bellCount ? ` (${bellCount})` : ""}`}
            onClick={() =>
              toast.info(
                bellCount
                  ? `عندك ${pendingRefunds.length} رد معلّق و${etaStuck} إيصال إلكتروني محتاج متابعة`
                  : "مفيش إشعارات جديدة في سجل المبيعات",
              )
            }
          >
            <Bell className="h-4 w-4" aria-hidden="true" />
            الإشعارات
            {bellCount > 0 ? (
              <span className="num absolute -top-1.5 end-[-6px] rounded-full bg-[var(--ds-danger)] px-1.5 text-[12px] font-semibold leading-4 text-white">
                {bellCount}
              </span>
            ) : null}
          </button>
          <button type="button" className={BTN} onClick={exportRows}>
            <Download className="h-4 w-4" aria-hidden="true" />
            تصدير CSV
          </button>
          <button type="button" className={BTN} onClick={printDaySummary}>
            <Printer className="h-4 w-4" aria-hidden="true" />
            طباعة ملخص اليوم
          </button>
          <Link to="/cashier/pos" className={BTN_PRIMARY}>
            <FilePlus2 className="h-4 w-4" aria-hidden="true" />
            فاتورة بيع جديدة
          </Link>
        </div>
      </div>

      {newCount > 0 ? (
        <button
          type="button"
          className="self-start rounded-full border border-[var(--ds-line-strong)] bg-white px-3 py-1 text-[12px] font-semibold"
          onClick={() => {
            seenCountRef.current = allRows.length;
            setNewCount(0);
          }}
        >
          فواتير جديدة ({fmtInt(newCount)}) — عرض
        </button>
      ) : null}

      {!firstDay ? (
        <section aria-label="فلوس الفترة المختارة" className="grid grid-cols-2 gap-3 lg:grid-cols-[1.4fr_1fr_1fr_1fr_1fr]">
          {cards.map((card) => (
            <div
              key={card.label}
              className={`min-w-0 rounded-xl border p-4 ${
                card.hero
                  ? "border-[var(--ds-action)] bg-[var(--ds-action)] text-white"
                  : `bg-white ${card.problem ? "border-[var(--ds-warning)]" : "border-[var(--ds-line)]"}`
              }`}
            >
              <div className={`truncate text-[14px] font-semibold leading-5 ${card.hero ? "text-white/80" : "text-[var(--ds-ink-muted)]"}`}>
                {card.label}
              </div>
              <div
                className={`num truncate font-bold ${card.hero ? "text-[28px] leading-9" : "text-[24px] leading-8"}`}
                role={loading ? "status" : undefined}
                aria-label={loading ? "جارٍ تحميل إحصائيات المبيعات" : undefined}
              >
                {loading ? "…" : card.value}
              </div>
              <div className={`truncate text-[12px] leading-[18px] ${card.hero ? "text-white/80" : "text-[var(--ds-ink-muted)]"}`}>
                {loading ? "جارٍ التحميل…" : card.basis}
              </div>
            </div>
          ))}
        </section>
      ) : null}

      {pendingRefunds.length > 0 ? (
        <div
          role="alert"
          className="flex flex-wrap items-center gap-3 rounded-xl border border-[var(--ds-warning)] bg-[var(--ds-warning-soft)] px-4 py-3"
        >
          <div className="min-w-0 flex-1 text-[14px] leading-[22px]">
            <b>ردود معلّقة على ماكينة البطاقات</b>{" "}
            <span className="num">
              {fmtMoney(pendingTotal)} · {fmtInt(pendingRefunds.length)} رد
            </span>
            <span className="text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
              {" "}— العميل لسه مستلمش فلوسه؛ سجّل رقم المرجع بعد العكس على الجهاز.
            </span>
          </div>
          <button type="button" className={BTN} onClick={() => setShowPending((v) => !v)}>
            مراجعة الردود المعلّقة
          </button>
        </div>
      ) : null}
      {showPending ? (
        <PendingRefundsPanel
          sessionId={openSessionId}
          readOnly={!hasOpenSession}
          pending={pendingRefunds}
          onConfirmed={(res) => setPendingRefunds((prev) => withoutPendingRefund(prev, res.refund_id))}
          onRejected={(res) =>
            setPendingRefunds((prev) =>
              res?.outstanding
                ? mergePendingRefunds(withoutPendingRefund(prev, res.refund_id), [res.outstanding])
                : withoutPendingRefund(prev, res.refund_id),
            )
          }
        />
      ) : null}
      {manualReversals.length ? (
        <div role="alert" className="rounded-xl border border-[var(--ds-warning)] bg-[var(--ds-warning-soft)] px-4 py-3 text-[14px]" data-testid="manual-reversals">
          <b>يجب رد هذا المبلغ يدويًا على الماكينة: </b>
          {manualReversals.map((r) => `${r.method === "card" ? "بطاقة" : r.method === "wallet" ? "محفظة" : r.method} ${r.amount}`).join(" · ")}
          {" — بعد ما تعكس المبلغ على الجهاز سجّل رقم المرجع في لوحة الردود المعلقة."}
        </div>
      ) : null}

      {salesQuery.isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-[var(--ds-danger)] bg-[var(--ds-danger-soft)] px-4 py-3 text-[14px]">
          <span className="flex-1">
            تعذّر تحميل الفواتير — الاتصال بالخادم انقطع. اللي معروض قبل كده ما اتمسحش من النظام.
          </span>
          <button type="button" className={BTN} onClick={() => salesQuery.refetch()}>
            إعادة المحاولة
          </button>
        </div>
      ) : null}

      {!firstDay ? (
        <SalesLogFilters
          filters={filters}
          onChange={setFilters}
          onReset={() => setFilters(DEFAULT_FILTERS)}
          activeCount={activeCount}
          shifts={shifts}
        />
      ) : null}

      <SalesLogTable
        columns={columns}
        rows={rows}
        loading={loading}
        loadingLabel="جارٍ تحميل الفواتير…"
        onRowClick={openDrawer}
        empty={
          firstDay ? (
            <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
              <h2 className="text-[16px] font-semibold leading-6">لسه مفيش ولا فاتورة بيع</h2>
              <p className="max-w-[520px] text-[14px] leading-[22px] text-[var(--ds-ink-muted)]">
                أول فاتورة تتباع من الكاشير هتظهر هنا فورًا برقمها وعميلها وطريقة دفعها، وتقدر تعيد طباعتها أو تبعتها للعميل في أي وقت.
              </p>
              <div className="flex flex-wrap justify-center gap-3 text-start">
                {[
                  ["افتح اليوم", "افتح وردية بعدّ النقدية اللي في الدرج عشان المبيعات تتربط بوردية وكاشير."],
                  ["بيع أول فاتورة", "من شاشة الكاشير: امسح الباركود أو ابحث بالموديل والمقاس واللون."],
                  ["ابعث الإيصال", "اطبع، أو ابعث واتساب بعد معاينة الرسالة — مفيش إرسال تلقائي أبدًا."],
                ].map(([title, text], i) => (
                  <div key={title} className="w-60 rounded-xl border border-[var(--ds-line)] p-4">
                    <span className="num mb-2 inline-flex h-7 w-7 items-center justify-center rounded-full bg-[var(--ds-action-soft)] font-bold text-[var(--ds-action)]">
                      {i + 1}
                    </span>
                    <b className="block text-[14px] leading-5">{title}</b>
                    <span className="text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">{text}</span>
                  </div>
                ))}
              </div>
              <Link to="/cashier/pos" className={BTN_PRIMARY}>
                ابدأ أول فاتورة بيع
              </Link>
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
              <h2 className="text-[16px] font-semibold leading-6">لا فواتير مطابقة لبحثك</h2>
              <p className="max-w-[520px] text-[14px] leading-[22px] text-[var(--ds-ink-muted)]">
                ده فراغ بحث أو فلتر، مش معناه إن مفيش مبيعات. جرّب رقم الفاتورة أو موبايل العميل، أو امسح الفلاتر.
              </p>
              <button type="button" className={BTN} onClick={() => setFilters({ ...DEFAULT_FILTERS, period: "all" })}>
                مسح البحث والفلاتر
              </button>
            </div>
          )
        }
        footer={
          <>
          {!loading && !firstDay && rows.length > 0 ? (
            <div
              aria-label="ملخص الفواتير المعروضة"
              className="grid shrink-0 gap-x-6 gap-y-3 border-t border-[var(--ds-line)] px-4 py-3 min-[560px]:grid-cols-3"
            >
              {[
                ["الدفع في المعروض", band.pay.map(([label, amount]) => [label, fmtMoney(amount)]), "لا مدفوعات مسجلة في المعروض"],
                ["حالة الفواتير", band.status.map(([label, n]) => [label, `${fmtInt(n)} فاتورة`]), "لا فواتير في المعروض"],
                ["الإيصال الإلكتروني", band.eta.map(([label, n]) => [label, `${fmtInt(n)} فاتورة`]), "لا حالة إيصال إلكتروني مسجلة في المعروض"],
              ].map(([title, entries, emptyText]) => (
                <section key={title} aria-label={title}>
                  <h2 className="mb-1.5 text-[12px] font-semibold leading-[18px] text-[var(--ds-ink-muted)]">{title}</h2>
                  {entries.length ? (
                    <ul className="flex flex-col gap-1">
                      {entries.map(([label, value]) => (
                        <li key={label} className="flex items-baseline justify-between gap-3 text-[13px] leading-[20px]">
                          <span className="min-w-0 truncate">{label}</span>
                          <b className="num shrink-0 font-semibold">{value}</b>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-[13px] leading-[20px] text-[var(--ds-ink-muted)]">{emptyText}</p>
                  )}
                </section>
              ))}
            </div>
          ) : null}
          <div className="flex shrink-0 flex-wrap items-center gap-3 border-t border-[var(--ds-line)] px-4 py-2 text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
            {loading ? (
              <span>جارٍ تحميل الفواتير…</span>
            ) : firstDay ? (
              <span>أول فاتورة هتظهر هنا — مفيش أرقام صفرية للزينة.</span>
            ) : (
              <>
                <span>
                  المعروض <b className="num text-[var(--ds-ink)]">{fmtInt(rows.length)}</b> فاتورة · صافي المعروض{" "}
                  <b className="text-[var(--ds-ink)]">{fmtMoney(totals.net)}</b>
                  {totals.voidedCount > 0 ? (
                    <>
                      {" "}· ملغاة خارج الصافي <b className="text-[var(--ds-ink)]">{fmtMoney(totals.voided)}</b>
                    </>
                  ) : null}
                </span>
                <span className="ms-auto">حدود اليوم بتوقيت القاهرة (Africa/Cairo) — فاتورة 1 فجرًا بتتحسب في يومها الصح.</span>
              </>
            )}
          </div>
          </>
        }
      />

      {drawerRow ? (
        <InvoiceDrawer
          row={drawerRow}
          shiftNumber={shiftById.get(drawerRow.sessionId)?.number}
          onClose={closeDrawer}
          onPrint={printRow}
          onGift={giftReceipt}
          onWhatsApp={whatsappReceipt}
          onEmail={emailReceipt}
          onCollect={(row, payload) => moneyAction("collect", row, payload)}
          onAdjust={(row, payload) => moneyAction("adjust", row, payload)}
          onVoid={(row) => {
            setVoidError(null);
            setVoidInvoice(row);
          }}
          onReturn={(row) => navigate(`/cashier/returns?invoice=${encodeURIComponent(row.number)}`)}
          voidUnavailableReason={hasOpenSession ? null : "إلغاء الفاتورة يحتاج وردية مفتوحة — افتح اليوم أولاً"}
        />
      ) : null}

      <ReceiptDialog open={!!receipt} onOpenChange={(o) => !o && setReceipt(null)} receipt={receipt} />
      <VoidInvoiceDialog
        open={!!voidInvoice}
        onOpenChange={(o) => {
          if (!o) {
            setVoidInvoice(null);
            setVoidError(null);
          }
        }}
        invoice={voidInvoice}
        pending={voidPending}
        error={voidError}
        onConfirm={confirmVoid}
      />
      <ManagerPinPrompt
        open={!!pinPrompt}
        onOpenChange={(o) => {
          if (!o) setPinPrompt(null);
        }}
        actionLabel={pinPrompt?.actionLabel ?? ""}
        onGranted={() => {
          const retry = pinPrompt?.retry;
          setPinPrompt(null);
          retry?.();
        }}
      />
    </div>
  );
}
