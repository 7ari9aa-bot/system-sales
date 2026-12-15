import { Link, useNavigate } from "react-router-dom";
import { Download, FilePlus2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import PageHero from "@/cashier/components/ui-kit/PageHero";

const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/6e1281bb6_generated_image.png";
import SalesLogFilters from "@/cashier/components/sales/SalesLogFilters";
import SalesLogTable from "@/cashier/components/sales/SalesLogTable";
import LogBadge from "@/cashier/components/sales/LogBadge";
import InvoiceRowActions from "@/cashier/components/sales/InvoiceRowActions";
import OperationsLogDialog from "@/cashier/components/sales/OperationsLogDialog";
import ReceiptDialog from "@/cashier/components/pos/ReceiptDialog";
import VoidInvoiceDialog from "@/cashier/components/sales/VoidInvoiceDialog";
import ManagerPinPrompt from "@/cashier/components/sales/ManagerPinPrompt";
import { useAuth } from "@/lib/AuthContext";
import { useShiftList } from "@/cashier/api/useShifts";
import { useAllShiftSales, useShiftSales } from "@/cashier/api/usePosSale";
import { useWorkingSession } from "@/cashier/api/useShifts";
import PendingRefundsPanel from "@/cashier/components/returns/PendingRefundsPanel";
import { mergePendingRefunds, withoutPendingRefund } from "@/cashier/api/pendingRefunds";
import { posApi } from "@/cashier/api/posApi";
import { createIntentStore } from "@/cashier/api/intentStore";
import { receiptFromApi } from "@/cashier/api/receiptAdapter";
import { filterRows, totalsOf } from "@/cashier/api/salesLog";
import { fmtDateTime, fmtInt, fmtMoney, INVOICE_STATUS, arabicCount } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useT } from "@/lib/i18n";


// الفلاتر الافتراضية: آخر أسبوع. «مسح الفلاتر» يرجع لهذه القيم.
const DEFAULT_FILTERS = { from: "", to: "", term: "", status: "" };

const BTN =
  "h-10 gap-3 rounded-[10px] border border-border px-[18px] text-[13px] font-bold shadow-none transition-[background-color,box-shadow,border-color] duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#A94C08] focus-visible:ring-0 active:shadow-[inset_0_2px_4px_rgba(15,23,42,.15)] bg-card text-foreground hover:border-primary hover:bg-muted hover:text-foreground";
const BTN_PRIMARY =
  "h-10 gap-3 rounded-[10px] border px-[18px] text-[13px] font-bold shadow-none transition-[background-color,box-shadow,border-color] duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#A94C08] focus-visible:ring-0 active:shadow-[inset_0_2px_4px_rgba(15,23,42,.15)] border-primary bg-[#A94C08] text-white hover:border-primary hover:bg-[#8F4006] hover:text-white";

export default function SalesLogPage() {
  const t = useT();
  const navigate = useNavigate();
  // One intent per deliberate void: a double tap, a lost-response retry and
  // the manager-PIN retry all replay the same key, never void twice.
  const intentsRef = useRef(null);
  intentsRef.current ??= createIntentStore(undefined, { namespace: "sales" });
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [logInvoice, setLogInvoice] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [voidInvoice, setVoidInvoice] = useState(null);
  const [voidError, setVoidError] = useState(null);
  // A void refunds through the same settlement as a return, so its card reversal is pending too.
  const [pendingRefunds, setPendingRefunds] = useState([]);
  // A void refunds through the same settlement, so its card reversal is owed after a reload too.
  const [manualReversals, setManualReversals] = useState([]);
  const [voidPending, setVoidPending] = useState(false);
  // D15: the refused void waits here while a manager approves with a PIN;
  // the retry runs once, with the same reason, and never loops.
  const [pinPromptOpen, setPinPromptOpen] = useState(false);
  const [pendingVoid, setPendingVoid] = useState(null);

  const { user } = useAuth();
  const shiftsQuery = useShiftList();
  const shifts = shiftsQuery.data ?? [];
  const [pickedShift, setPickedShift] = useState("all");
  // "all" reads every shift at once: past sales are history, and history must not force the
  // reader to open shifts one by one — or to open a shift at all.
  const allMode = pickedShift === "all";
  const shiftId = allMode ? "" : pickedShift || shifts[0]?.id || "";
  const singleQuery = useShiftSales(shiftId, { cashier: shifts.find((x) => x.id === shiftId)?.employeeId === user?.id ? (user.full_name || user.email || "") : "" });
  const allQuery = useAllShiftSales(shifts, { enabled: allMode });
  const salesQuery = allMode ? allQuery : singleQuery;

  const rows = useMemo(() => filterRows(salesQuery.data ?? [], filters), [salesQuery.data, filters]);
  // Never fake zeros: until the first sales answer lands the stat chips are
  // skeletons (a real empty log still shows its real 0 once loaded).
  const shiftsSettledEmpty = shiftsQuery.data !== undefined && shifts.length === 0;
  const statsPending = salesQuery.data === undefined && !salesQuery.isError && !shiftsQuery.isError && !shiftsSettledEmpty;
  const statsUnknown = salesQuery.data === undefined && (salesQuery.isError || shiftsQuery.isError || shiftsSettledEmpty);
  const activeCount = ["from", "to", "term", "status"].filter((k) => filters[k] !== "").length;
  const totals = totalsOf(rows);

  const openInvoice = (inv) => navigate(`/cashier/sales/${inv.id}?shift=${encodeURIComponent(inv.sessionId ?? shiftId)}`);

  // الإلغاء بيرد الفلوس من درج الوردية المفتوحة، فلازم نعرف الوردية المفتوحة الحالية.
  useEffect(() => {
    let alive = true;
    posApi
      .listPendingRefunds()
      .then((rows) => {
        if (alive) setPendingRefunds((prev) => mergePendingRefunds(prev, rows));
      })
      .catch(() => {}); // a read failure must not block the till
    return () => {
      alive = false;
    };
  }, []);

  const working = useWorkingSession();
  // A void refunds through the same settlement as a return, so it needs the open drawer —
  // not just any shift in the list. Until the working session resolves, treat it as closed.
  const hasOpenSession = working.data?.status === "open" && Boolean(working.data?.session?.id);
  async function confirmVoid({ orderId, reason }) {
    if (voidPending) return;
    const sessionId = working.data?.session?.id ?? working.data?.id ?? shiftId;
    if (!sessionId) {
      setVoidError("لا توجد وردية مفتوحة تُرد منها الأموال. افتح اليوم أولاً.");
      return;
    }
    setVoidPending(true);
    setVoidError(null);
    try {
      const res = await posApi.voidSale(
        sessionId,
        { orderId, reason },
        intentsRef.current.take("void", { sessionId, orderId, reason }),
      );
      intentsRef.current.done("void");
      toast.success(`اتلغت الفاتورة ${voidInvoice?.number ?? ""} — مستند الإلغاء ${res?.void_receipt_number ?? ""}`.trim());
      setPendingRefunds((prev) => mergePendingRefunds(prev, res?.awaiting_confirmation));
      setManualReversals(res?.terminal_only ?? []);
      setVoidInvoice(null);
      setPendingVoid(null);
      await salesQuery.refetch();
    } catch (e) {
      // A 403 here is usually "not a manager" — offer the manager-PIN
      // prompt and retry the same void once the grant is minted, instead
      // of leaving the cashier staring at a refusal.
      if (e?.status === 403 && !pendingVoid) {
        setPendingVoid({ orderId, reason });
        setVoidError(null);
        setPinPromptOpen(true);
      } else {
        setVoidError(e?.message || "الخادم رفض الإلغاء");
      }
    } finally {
      setVoidPending(false);
    }
  }
  const shift = shifts.find((x) => x.id === shiftId);
  // "كل الورديات" mixes rows from different shifts: each row names its own, so the reader
  // can tell which day a sale belongs to without opening it.
  const shiftById = useMemo(() => new Map(shifts.map((s) => [s.id, s])), [shifts]);

  const columns = [
    {
      key: "number",
      header: "رقم الفاتورة",
      render: (inv) => (
        <Link
          to={`/cashier/sales/${inv.id}?shift=${encodeURIComponent(inv.sessionId ?? shiftId)}`}
          onClick={(e) => e.stopPropagation()}
          className={`num font-bold underline-offset-2 hover:underline ${inv.status === "cancelled" ? "text-[#9a8f7d] line-through" : "text-[#d9600a]"}`}
        >
          {inv.number}
          {inv.isExchange ? <span className="ms-1.5 rounded bg-muted px-1.5 py-0.5 text-[10px] font-bold text-muted-foreground no-underline">{t("cashier.sales.exchangeBadge", "استبدال")}</span> : null}
        </Link>
      ),
    },
    {
      key: "date",
      header: "التاريخ والوقت",
      render: (inv) => <span className="num text-[12px] text-muted-foreground">{fmtDateTime(inv.date)}</span>,
    },
    ...(allMode
      ? [
          {
            key: "shift",
            header: "الوردية",
            render: (inv) => (
              <span className="num text-[12px] text-muted-foreground">{shiftById.get(inv.sessionId)?.number ?? "—"}</span>
            ),
          },
        ]
      : []),
    {
      key: "customer",
      header: "العميل",
      render: (inv) => <span className="text-[12px] text-muted-foreground">{inv.customerName || "عميل نقدي"}</span>,
    },
    {
      key: "pieces",
      header: <span title="عدد القطع = مجموع وحدات كل الأصناف داخل الفاتورة، والصافي بعد المرتجعات">عدد القطع</span>,
      align: "center",
      render: (inv) => (
        <span className="num">
          {fmtInt(inv.pieces)}
          {inv.returnedTotal > 0 && <span className="block text-[11px] text-muted-foreground">{"صافي "}<bdi className="num">{fmtInt(inv.piecesNet ?? inv.pieces)}</bdi></span>}
        </span>
      ),
    },
    {
      key: "total",
      header: "إجمالي الفاتورة (قبل المرتجعات)",
      render: (inv) => (
        <span className="num font-bold">
          {fmtMoney(inv.total)}
          {inv.returnedTotal > 0 && (
            <span className="block text-[11px] font-semibold text-muted-foreground">
              {"مرتجع "}<bdi className="num">{fmtMoney(inv.returnedTotal)}</bdi>{" · صافي "}<bdi className="num">{fmtMoney(inv.netTotal ?? inv.total)}</bdi>
            </span>
          )}
        </span>
      ),
    },
    {
      key: "status",
      header: "حالة الفاتورة",
      render: (inv) => (
        <LogBadge label={INVOICE_STATUS[inv.status]?.label ?? inv.status} tone={INVOICE_STATUS[inv.status]?.tone} />
      ),
    },
    {
      key: "actions",
      header: "الإجراءات",
      sortable: false,
      align: "center",
      render: (inv) => (
        // منع فتح صفحة التفاصيل عند استخدام قائمة الإجراءات.
        <div onClick={(event) => event.stopPropagation()}>
          <InvoiceRowActions
            invoice={inv}
            onView={() => openInvoice(inv)}
            onPrint={async () => {
              // Rows come from the list endpoint now; the printable receipt
              // is one detail read, only when the owner actually prints.
              try {
                const detail = await posApi.receipt(inv.id);
                setReceipt(receiptFromApi(detail, { cashier: inv.cashier ?? "" }));
              } catch {
                toast.error("تعذّر تحميل الفاتورة للطباعة");
              }
            }}
            onReturn={() => navigate(`/cashier/returns?invoice=${encodeURIComponent(inv.number)}`)}
            onLog={() => setLogInvoice(inv)}
            onVoid={(row) => { setVoidError(null); setVoidInvoice(row); }}
            voidUnavailableReason={
              hasOpenSession ? null : "إلغاء الفاتورة يحتاج وردية مفتوحة — افتح اليوم أولاً"
            }
          />
        </div>
      ),
    },
  ];

  return (
    <div className="-mx-2 -my-2 min-h-[calc(100vh-1rem)] bg-background px-4 pb-12 pt-6 text-foreground sm:-mx-3 sm:px-8 lg:px-10 lg:pt-9">
      <div className="-mx-4 -mt-6 mb-4 sm:-mx-8 lg:-mx-10 lg:-mt-9">
        <PageHero image={HERO_IMAGE} imageAlt="منضدة الكاشير مع عدّ النقدية" title="سجل المبيعات" description={allMode ? "فواتير كل الورديات مع البحث والفلاتر. اضغط أي صف لعرض التفاصيل" : "فواتير الوردية المختارة مع البحث والفلاتر. اضغط أي صف لعرض التفاصيل"} />
      </div>
      <PendingRefundsPanel
        sessionId={working.data?.session?.id ?? working.data?.id ?? null}
        readOnly={!hasOpenSession}
        pending={pendingRefunds}
        onConfirmed={(res) => setPendingRefunds((prev) => withoutPendingRefund(prev, res.refund_id))}
        onRejected={(res) =>
          setPendingRefunds((prev) =>
            // The attempt is rejected, but the customer was not paid: the follow-up row is the
            // money still owed, and it stays in the list until someone settles it.
            res?.outstanding
              ? mergePendingRefunds(withoutPendingRefund(prev, res.refund_id), [res.outstanding])
              : withoutPendingRefund(prev, res.refund_id),
          )
        }
      />
      {manualReversals.length ? (
        <div
          className="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[12px] text-amber-900"
          data-testid="manual-reversals"
        >
          <span className="font-bold">يجب رد هذا المبلغ يدويًا على الماكينة: </span>
          {manualReversals
            .map((row) => `${row.method === "card" ? "بطاقة" : row.method === "wallet" ? "محفظة" : row.method} ${row.amount}`)
            .join(" · ")}
          {" — بعد ما تعكس المبلغ على الجهاز سجّل رقم المرجع في لوحة الردود المعلقة."}
        </div>
      ) : null}
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap border border-border bg-card">
          {[
            { label: "عدد الفواتير", value: arabicCount(rows.length, { zero: "لا فواتير", one: "فاتورة واحدة", two: "فاتورتان", few: "فواتير", many: "فاتورة" }) },
            { label: "إجمالي المبيعات قبل المرتجعات (بعد الخصم)", value: fmtMoney(totals.total) },
            { label: "المرتجعات", value: fmtMoney(totals.returned) },
            { label: "صافي المبيعات بعد المرتجعات", value: fmtMoney(totals.net) },
            { label: "عدد القطع (صافي بعد المرتجعات)", value: fmtInt(totals.piecesNet) },
            ...(totals.voidedCount > 0
              ? [{ label: t("cashier.sales.voidedChip", { n: fmtInt(totals.voidedCount), _fallback: "ملغاة ({n}) — خارج المبيعات" }), value: fmtMoney(totals.voided) }]
              : []),
            ...(totals.exchangeCount > 0
              ? [{ label: t("cashier.sales.exchangeChip", { n: fmtInt(totals.exchangeCount), _fallback: "منها استبدال ({n})" }), value: fmtMoney(totals.exchangeTotal) }]
              : []),
          ].map((chip) => (
            <div
              key={chip.label}
              className="min-w-36 flex-1 border-s border-border px-4 py-2.5 first:border-s-0 sm:min-w-[170px]"
            >
              <small className="block text-[11px] font-semibold text-muted-foreground">{chip.label}</small>
              {statsPending ? (
                <span role="status" aria-label="جارٍ تحميل إحصائيات المبيعات" className="mt-1 block h-6 w-24 animate-pulse rounded-md bg-muted" />
              ) : (
                <b className="num mt-1 block text-[20px] font-bold leading-tight">{statsUnknown ? "—" : chip.value}</b>
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="mb-4 flex flex-wrap gap-3">
        <Button asChild className={BTN_PRIMARY}>
          <Link to="/cashier/pos">
            <FilePlus2 className="h-4 w-4 shrink-0 !text-white" />
            <span className="!text-white font-semibold">فاتورة بيع جديدة</span>
          </Link>
        </Button>
        <Button
          className={BTN}
          onClick={() => {
            exportCsv(
              `سجل-المبيعات-${shift?.number ?? "وردية"}.csv`,
              [
                { header: "رقم الفاتورة", key: "number" },
                { header: "التاريخ", key: "date" },
                { header: "العميل", key: "customerName" },
                { header: "عدد القطع", key: "pieces" },
                { header: "عدد القطع صافي", key: "piecesNet" },
                { header: "الإجمالي قبل المرتجعات", key: "total" },
                { header: "المرتجعات", key: "returnedTotal" },
                { header: "الصافي بعد المرتجعات", key: "netTotal" },
                { header: "الحالة", value: (inv) => INVOICE_STATUS[inv.status]?.label ?? inv.status },
                { header: "استبدال", value: (inv) => (inv.isExchange ? "نعم" : "") },
                { header: "محسوبة في المبيعات", value: (inv) => (inv.status === "cancelled" ? "لا — ملغاة" : "نعم") },
              ],
              rows,
            );
            toast.success(
              `تم تصدير ${rows.length} فاتورة (المعروضة بعد الفلاتر${allMode ? " من كل الورديات" : " من الوردية المختارة"}) كملف CSV يفتح في Excel`,
            );
          }}
        >
          <Download className="h-4 w-4 shrink-0 !text-foreground" />
          <span className="!text-foreground font-medium">{t("cashier.sales.exportCsv", "تصدير CSV (يفتح في Excel)")}</span>
        </Button>
      </div>

      <div className="mb-4 flex flex-wrap items-center gap-3 text-[13px]">
        <label htmlFor="sales-shift" className="font-semibold text-muted-foreground">الوردية</label>
        <select
          id="sales-shift"
          value={allMode ? "all" : shiftId}
          onChange={(e) => setPickedShift(e.target.value)}
          className="h-9 rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card px-3 text-[13px]"
        >
          <option value="all">كل الورديات</option>
          {shifts.map((x) => (
            <option key={x.id} value={x.id}>
              {x.number} • {fmtDateTime(x.date)} • {x.status === "open" ? "مفتوحة" : "مغلقة"}
            </option>
          ))}
        </select>
        {salesQuery.isError ? (
          <span role="alert" className="flex items-center gap-3 font-semibold text-rose-600">
            {t("cashier.sales.loadFailed", "تعذّر تحميل الفواتير")}
            <Button variant="outline" size="sm" onClick={() => salesQuery.refetch()}>إعادة المحاولة</Button>
          </span>
        ) : null}
      </div>

      <SalesLogFilters
        filters={filters}
        onChange={setFilters}
        onReset={() => setFilters(DEFAULT_FILTERS)}
        activeCount={activeCount}
      />

      <SalesLogTable
        columns={columns}
        rows={rows}
        pageSize={10}
        loading={salesQuery.isLoading || shiftsQuery.isLoading}
        loadingLabel="جارٍ تحميل الفواتير…"
        onRowClick={openInvoice}
        emptyTitle={shifts.length === 0 ? "لسه مفيش ورديات" : "لا توجد فواتير مطابقة للفلاتر"}
        emptyDescription={shifts.length === 0 ? "أول ما يتفتح يوم وتتباع أول فاتورة، هتظهر هنا." : "عدّل الفترة أو امسح الفلاتر لعرض كل الفواتير."}
        emptyAction={
          // No shifts yet is first use, not a filter problem: clearing
          // filters that are already clear would be a dead control.
          shifts.length === 0 ? null : (
            <Button variant="outline" size="sm" onClick={() => setFilters(DEFAULT_FILTERS)}>
              مسح الفلاتر
            </Button>
          )
        }
      />

      <OperationsLogDialog open={!!logInvoice} onOpenChange={(o) => !o && setLogInvoice(null)} invoice={logInvoice} />
      <ReceiptDialog open={!!receipt} onOpenChange={(o) => !o && setReceipt(null)} receipt={receipt} />
      <VoidInvoiceDialog
        open={!!voidInvoice}
        onOpenChange={(o) => { if (!o) { setVoidInvoice(null); setVoidError(null); } }}
        invoice={voidInvoice}
        pending={voidPending}
        error={voidError}
        onConfirm={confirmVoid}
      />
      <ManagerPinPrompt
        open={pinPromptOpen}
        onOpenChange={(o) => { setPinPromptOpen(o); if (!o) setPendingVoid(null); }}
        actionLabel="إلغاء الفاتورة"
        onGranted={() => {
          const retry = pendingVoid;
          setPendingVoid(null);
          if (retry) confirmVoid(retry);
        }}
      />
    </div>
  );
}