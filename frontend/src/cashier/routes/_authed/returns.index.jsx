import { useNavigate, useSearchParams } from "react-router-dom";
import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useAuth } from "@/lib/AuthContext";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import ReturnHeaderBar from "@/cashier/components/returns/ReturnHeaderBar";
import ExchangeInvoiceSearch from "@/cashier/components/exchanges/ExchangeInvoiceSearch";
import ReturnOriginalTable from "@/cashier/components/returns/ReturnOriginalTable";
import ReturnItemsTable from "@/cashier/components/returns/ReturnItemsTable";
import ReturnTotalsBar from "@/cashier/components/returns/ReturnTotalsBar";
import PendingRefundsPanel from "@/cashier/components/returns/PendingRefundsPanel";
import { applyRejectedRefund, mergePendingRefunds, withoutPendingRefund } from "@/cashier/api/pendingRefunds";
import ReturnSettlementBar from "@/cashier/components/returns/ReturnSettlementBar";
import ReturnActionsBar from "@/cashier/components/returns/ReturnActionsBar";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { fmtMoney } from "@/cashier/lib/format";
import { isPlainFunctionKey } from "@/cashier/lib/fkeys";
import { RETURNS_VISIBLE_ROWS } from "@/cashier/components/returns/returnTableLayout";
import { fingerprint as fingerprintOf } from "@/cashier/api/intentStore";
import { newIntent, posApi } from "@/cashier/api/posApi";
import WorkingSessionGate from "@/cashier/components/pos/WorkingSessionGate";
import { RECEIPT_SEARCH_MIN, useReceiptSearch, useReturnPolicy, useReturnableSales } from "@/cashier/api/usePosSale";
import { estimateRefund, refundPreview, returnErrorMessage, returnRequest, returnSettlementSummary, returnableLines, sendReturn, setLineCondition, setLineRestock, setQty, tableLine } from "@/cashier/api/returnPlan";
import ReturnDocumentDialog from "@/cashier/components/returns/ReturnDocumentDialog";
import { playSynthTone } from "@/lib/notificationToneSynth";

const asInvoice = (d, cashCustomer = "عميل نقدي") => ({
  id: d.receipt.id,
  number: d.receipt.number,
  date: d.receipt.issued_at,
  total: Number(d.order.grand_total),
  pieces: (d.lines ?? []).reduce((s, l) => s + Number(l.quantity), 0),
  // The buyer the sale was recorded for; a walk-in sale carries no name, so it reads as a
  // cash customer rather than inventing one.
  customerName: d.order?.customer_name?.trim() || cashCustomer,
  customerPhone: "",
  detail: d,
});

export default function NewReturnPage() {
  // Reading an old invoice needs no open drawer; recording a NEW return — or confirming /
  // rejecting a pending card reversal — moves money and stock, so those stay closed until
  // the day starts.
  return <WorkingSessionGate allowReadOnly>{({ session }) => <ReturnScreen session={session} />}</WorkingSessionGate>;
}

function ReturnScreen({ session }) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const cashCustomer = t("cashier.shared.cashCustomer", "عميل نقدي");
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { user } = useAuth();
  const { invoice: invoiceParam } = Object.fromEntries(useSearchParams()[0]);
  const salesQuery = useReturnableSales(session?.id);
  const sales = useMemo(() => (salesQuery.data ?? []).map((d) => asInvoice(d, cashCustomer)), [salesQuery.data, cashCustomer]);

  const [invoice, setInvoice] = useState(null);
  const [lines, setLines] = useState([]);
  const [term, setTerm] = useState("");
  const [error, setError] = useState("");
  // null = the cashier has not touched it: the box shows the shop's own default, and the server
  // applies that same default, so what is shown is what happens.
  const [restockChoice, setRestock] = useState(null);
  const [reason, setReason] = useState(null);
  const policy = useReturnPolicy(session?.id).data;
  const restock = restockChoice ?? policy?.restock_default ?? true;
  const [busy, setBusy] = useState(false);
  // The card/wallet part of the refund that the terminal still has to confirm. Kept after the draft
  // resets, because the cashier has to walk to the machine and come back with the reference.
  const [pendingRefunds, setPendingRefunds] = useState([]);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [documentId, setDocumentId] = useState(null);
  const intentRef = useRef(null); // one intent per deliberate return: a retry after a network drop replays, never double-refunds
  const intentFor = useRef("");

  const key = term.trim().toLowerCase();
  // The server finds a sale on ANY shift; wait for a pause in typing so each keystroke is not a request.
  const [searchTerm, setSearchTerm] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setSearchTerm(term), 300);
    return () => clearTimeout(t);
  }, [term]);
  const remote = useReceiptSearch(searchTerm);
  const remoteSales = useMemo(() => (remote.data ?? []).map((d) => asInvoice(d, cashCustomer)), [remote.data, cashCustomer]);
  const local = key ? sales.filter((s) => s.number.toLowerCase().includes(key) || s.detail.lines.some((l) => String(l.sku ?? "").toLowerCase().includes(key))) : sales;
  const seen = new Set(local.map((s) => s.id));
  const matches = [...local, ...(key ? remoteSales.filter((s) => !seen.has(s.id)) : [])].slice(0, 6);
  const quickPicks = sales.filter((s) => s.detail.lines.some((l) => Number(l.quantity) - Number(l.returned_qty ?? 0) > 0)).slice(0, 3);

  const tableLines = useMemo(() => lines.map(tableLine), [lines]);
  const pickedLines = tableLines.filter((l) => l.returnQty > 0);
  const refund = invoice ? estimateRefund(invoice.detail, lines) : "0.00";
  // While invoices load, totals are unknown — never fake zeros.
  const loadingTotals = salesQuery.isLoading && !invoice;
  const totals = loadingTotals ? { pieces: null, value: null } : { pieces: pickedLines.reduce((s, l) => s + l.returnQty, 0), value: Number(refund) };
  const hasDraft = !!invoice || pickedLines.length > 0;
  // Recording the return pays money out of the drawer and restocks the shelf, so it needs the
  // open shift the return is booked on. Looking the invoice up does not.
  const canComplete = !!invoice && pickedLines.length > 0 && !busy && !!session;

  // The key follows the EXACT body that will be sent, not a hand-picked list of fields. The list
  // used to leave out the piece condition, so a cashier who picked "damaged" after a refusal kept
  // the old key and the server answered 409 for reusing it with a different body — a refusal the
  // user could never get out of. Building it from the body means a new field can never be missed.
  const request = useMemo(() => {
    if (!invoice) return null;
    try {
      return returnRequest(invoice.detail, lines, { restock: restockChoice ?? undefined, reason });
    } catch {
      return null; // nothing picked yet: there is no request to fingerprint
    }
  }, [invoice, lines, restockChoice, reason]);
  const requestPrint = request ? fingerprintOf(request) : "";
  useEffect(() => {
    if (intentFor.current !== requestPrint) {
      intentRef.current = null;
      intentFor.current = requestPrint;
    }
  }, [requestPrint]);

  function selectInvoice(inv) {
    setInvoice(inv);
    setLines(returnableLines(inv.detail));
    setTerm(inv.number);
    setError("");
    intentRef.current = null;
    toast.success(t("cashier.returns.loadedInvoice", { number: inv.number, _fallback: "تم تحميل الفاتورة {number}" }));
  }
  function resetDraft() {
    setInvoice(null);
    setLines([]);
    setRestock(null);
    setReason(null);
    setTerm("");
    setError("");
    intentRef.current = null;
  }
  function submitSearch() {
    const clean = term.trim().toLowerCase();
    if (!clean) return setError(t("cashier.returns.writeInvoiceOrCode", "اكتب رقم الفاتورة أو كود الصنف أولًا"));
    const exact = [...sales, ...remoteSales].find((s) => s.number.toLowerCase() === clean);
    if (exact) return selectInvoice(exact);
    if (matches.length === 1) return selectInvoice(matches[0]);
    if (matches.length) return setError(t("cashier.returns.multipleMatches", "أكثر من فاتورة مطابقة. اختر من القائمة"));
    if (clean.length < RECEIPT_SEARCH_MIN) return setError(t("cashier.returns.minChars", { n: RECEIPT_SEARCH_MIN, _fallback: "اكتب {n} أحرف على الأقل من رقم الفاتورة" }));
    if (remote.isFetching || searchTerm.trim().toLowerCase() !== clean) return setError(t("cashier.returns.searchingRetry", "جارٍ البحث… أعد المحاولة بعد لحظة"));
    setError(t("cashier.returns.noSaleInvoice", "لا توجد فاتورة بيع بهذا الرقم"));
  }
  const start = (k) => setLines((p) => setQty(p, k, 1));
  const cancelLine = (k) => setLines((p) => setQty(p, k, 0));
  const setPieceRestock = (k, v) => setLines((p) => setLineRestock(p, k, v));
  const setLineCondition_ = (key, condition) => setLines((p) => setLineCondition(p, key, condition));
  const setLineQty = (k, v) => setLines((p) => setQty(p, k, Math.max(1, Number(v) || 1)));
  const step = (k, d) => setLines((p) => setQty(p, k, Math.max(1, (p.find((l) => l.variantId === k)?.returnQty ?? 1) + d)));

  async function confirmReturn() {
    if (!canComplete || busy || !session) return;
    setBusy(true);
    try {
      const req = request ?? returnRequest(invoice.detail, lines, { restock: restockChoice ?? undefined, reason });
      intentRef.current ??= newIntent();
      const res = await sendReturn(() => posApi.returnSale(session.id, req, intentRef.current));
      toast.success(t("cashier.returns.recorded", { number: res.receipt_number, summary: returnSettlementSummary(res, lang), _fallback: "تم تسجيل المرتجع {number}. {summary}" }), { duration: 12000 });
      playSynthTone("shared-quiet-chime");
      // The customer leaves with the document (print/email explicitly inside, never auto-sent).
      if (res.receipt_id) setDocumentId(res.receipt_id);
      // Merge, never replace: an older card reversal may still be waiting for its terminal.
      setPendingRefunds((prev) => mergePendingRefunds(prev, res?.awaiting_confirmation));
      intentRef.current = null;
      await Promise.all([qc.invalidateQueries({ queryKey: ["cashier"] })]);
      resetDraft();
    } catch (e) {
      playSynthTone("messenger-soft-ding");
      setError(returnErrorMessage(e, lang));
      toast.error(returnErrorMessage(e, lang));
    } finally {
      setBusy(false);
    }
  }

  // A link from the sales log carries an invoice number that may belong to an earlier shift.
  const paramSearch = useReceiptSearch(invoiceParam && !invoice ? invoiceParam : "");
  useEffect(() => {
    if (!invoiceParam || invoice || salesQuery.isLoading || paramSearch.isLoading) return;
    const wanted = invoiceParam.toLowerCase();
    const pool = [...sales, ...(paramSearch.data ?? []).map((d) => asInvoice(d, cashCustomer))];
    const found = pool.find((s) => s.number.toLowerCase() === wanted);
    if (found) selectInvoice(found);
    else setError(t("cashier.returns.notFoundNumber", { number: invoiceParam, _fallback: "لم نجد فاتورة بيع بالرقم {number}" }));
     
  }, [invoiceParam, sales, paramSearch.data, paramSearch.isLoading, salesQuery.isLoading]);

  // The promise outlives the page: a card reversal taken before a reload is still owed.
  useEffect(() => {
    let alive = true;
    posApi
      .listPendingRefunds()
      .then((rows) => {
        if (alive) setPendingRefunds(rows ?? []);
      })
      .catch(() => {}); // a read failure must not block the till
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    function onKey(e) {
      if (isPlainFunctionKey(e, "F2") && canComplete && !cancelOpen) {
        e.preventDefault();
        confirmReturn();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="animate-fade-up flex h-full min-h-0 flex-col gap-3 bg-white">
      <ReturnHeaderBar employee={user?.full_name || user?.email || ""} />
      <PendingRefundsPanel
        sessionId={session?.id ?? null}
        readOnly={!session}
        pending={pendingRefunds}
        onConfirmed={(res) =>
          setPendingRefunds((prev) => withoutPendingRefund(prev, res.refund_id))
        }
        // The attempt is rejected but the customer was not paid: the follow-up row is the money
        // still owed, and it appears on this screen in the same update.
        onRejected={(res) => setPendingRefunds((prev) => applyRejectedRefund(prev, res))}
      />
      <ExchangeInvoiceSearch
        term={term}
        onTermChange={(v) => { setTerm(v); setError(""); }}
        onSubmit={submitSearch}
        error={error}
        invoice={invoice}
        matches={matches}
        quickPicks={quickPicks}
        searching={key.length >= RECEIPT_SEARCH_MIN && (remote.isFetching || searchTerm.trim().toLowerCase() !== key)}
        onPick={selectInvoice}
        onClear={resetDraft}
      />
      {salesQuery.isError ? <p role="alert" className="text-xs font-semibold text-rose-600">{t("cashier.returns.loadInvoicesFailed", "تعذّر تحميل الفواتير")}</p> : null}
      {/* HAMED: both tables side by side from 1024px, page fills the screen, no
          whole-page scroll; each table scrolls internally, bars stay visible. */}
      <div className="grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)_minmax(0,1fr)] items-stretch gap-3 min-[1024px]:grid-cols-2 min-[1024px]:grid-rows-[minmax(0,1fr)]">
        <div className="flex min-h-0 min-w-0 flex-col gap-3">
          <ReturnOriginalTable invoice={invoice} lines={tableLines} onStart={start} onQty={setLineQty} onQtyStep={step} onCancel={cancelLine} onRestock={setPieceRestock} wholeRestock={restock} totals={totals} readOnly={!session} minRows={RETURNS_VISIBLE_ROWS} />
          <ReturnTotalsBar totals={totals} />
        </div>
        <div className="flex min-h-0 min-w-0 flex-col gap-3">
          <ReturnItemsTable lines={pickedLines} totals={totals} onQty={setLineQty} onQtyStep={step} onRemove={(l) => cancelLine(l.key)} onCondition={setLineCondition_} readOnly={!session} minRows={RETURNS_VISIBLE_ROWS} />
          <ReturnSettlementBar value={totals.value} restock={restock} onRestockChange={(v) => { setRestock(v); setLines((p) => p.map((l) => ({ ...l, restock: null }))); }} reasons={policy?.reasons} reason={reason} onReasonChange={setReason} lines={lines} takePayments={session?.tender?.take_payments ?? null} readOnly={!session} preview={invoice ? refundPreview(invoice.detail, lines) : []} />
        </div>
      </div>
      {/* contents: the sticky actions bar must stick within the tall page root, not
          inside this wrapper (a plain wrapper is exactly bar-height, so sticky never
          engages and the complete button sits below the fold). */}
      <div className="contents">
        {!session ? (
          <p role="status" className="mb-2 text-center text-xs font-semibold text-amber-700">
            {hasDraft
              ? t("cashier.returns.openDayApprove", "لاعتماد هذا المرتجع افتح اليوم أولاً — الرد بيخرج من درج الوردية المفتوحة.")
              : t("cashier.returns.openDayCreate", "لإنشاء مرتجع جديد افتح اليوم أولاً — تقدر تبحث في الفواتير القديمة من غير وردية.")}
          </p>
        ) : null}
        <ReturnActionsBar canComplete={canComplete} hasDraft={hasDraft} busy={busy} readOnly={!session} onComplete={() => confirmReturn()} onCancel={() => setCancelOpen(true)} />
      </div>
      <ReturnDocumentDialog receiptId={documentId} onClose={() => setDocumentId(null)} />
      <ConfirmDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
        title={t("cashier.returns.cancelTitle", "إلغاء عملية المرتجع")}
        description={t("cashier.returns.cancelBody", "سيتم حذف الفاتورة المختارة والأصناف المحددة في هذه العملية، دون أي تأثير على المخزون أو تسجيل مرتجع.")}
        confirmLabel={t("cashier.returns.cancelOp", "إلغاء العملية")}
        onConfirm={() => { resetDraft(); toast.info(t("cashier.returns.cancelledToast", "تم إلغاء عملية المرتجع")); }}
      />
    </div>
  );
}
