import { TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { useSearchParams } from "react-router-dom";
import PosHeaderBar from "@/cashier/components/pos/PosHeaderBar";
import PosCustomerFields from "@/cashier/components/pos/PosCustomerFields";
import PosInvoiceTable from "@/cashier/components/pos/PosInvoiceTable";
import PosActionsBar from "@/cashier/components/pos/PosActionsBar";
import PosInvoiceDiscounts from "@/cashier/components/pos/PosInvoiceDiscounts";
import PosInvoiceSummary from "@/cashier/components/pos/PosInvoiceSummary";
import ConfirmSaleDialog from "@/cashier/components/pos/ConfirmSaleDialog";
import ReceiptDialog from "@/cashier/components/pos/ReceiptDialog";
import SuspendedDialog from "@/cashier/components/pos/SuspendedDialog";
import HoldDialog from "@/cashier/components/pos/HoldDialog";
import NoteDialog from "@/cashier/components/pos/NoteDialog";
import TraceabilityDialog from "@/cashier/components/pos/TraceabilityDialog";
import CashMovementDialog from "@/cashier/components/pos/CashMovementDialog";
import ShiftHandoverDialog from "@/cashier/components/pos/ShiftHandoverDialog";
import PrinterSetupDialog from "@/cashier/components/pos/PrinterSetupDialog";
import VariantPickerDialog from "@/cashier/components/pos/VariantPickerDialog";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import { Button } from "@/cashier/components/ui/button";
import { CATALOG_KEY, HELD_KEY, SESSION_CATALOG_KEY, fetchSessionCatalog, useCustomerSearch, useHeldCarts, usePosSale, useSessionCatalog, useShiftProfile } from "@/cashier/api/usePosSale";
import { customerBlock } from "@/cashier/api/customerRule";
import WorkingSessionGate from "@/cashier/components/pos/WorkingSessionGate";
import { resolveTypedCode } from "@/cashier/api/catalogAdapter";
import { posApi } from "@/cashier/api/posApi";
import { createIntentStore } from "@/cashier/api/intentStore";
import { isPlainFunctionKey } from "@/cashier/lib/fkeys";
import { supplyChainApi } from "@/lib/supplyChainApi";
import { useAuth } from "@/lib/AuthContext";
import { registerScanHandler, unregisterScanHandler } from "@/lib/scannerBridge";
import { clearedIfStill, createScanQueue } from "@/cashier/lib/scanQueue";
import { scanRefusalText } from "../../api/scanRefusal";
import { useOfflineSync } from "@/cashier/lib/useOfflineSync";
import { enqueueOfflineSale } from "@/cashier/lib/offlineQueue";
import { saleTender, whenOffline } from "@/cashier/api/tenderPlan";
import { printableReceipt, receiptBytes } from "@/cashier/lib/receiptPrint";
import { isPrinterConnected, printRaw, kickCashDrawer } from "@/cashier/lib/printerBridge";
import { drawerFailureNotice, printFailureNotice } from "@/cashier/lib/printFailure";
import { useDrawerExpected } from "@/cashier/api/useShifts";
import { fmtMoney } from "@/cashier/lib/format";

// Only methods the backend accepts; the profile's own list narrows this further once loaded.

// مُعرّف ثابت لرسالة الحذف: كل حذف جديد يستبدل الرسالة السابقة، فيكون التراجع لأحدث حذف.
const UNDO_TOAST_ID = "pos-undo-remove";
// رسالة فشل الطباعة: واحدة أحدث تستبدل السابقة.
const PRINT_FAILED_TOAST_ID = "pos-print-failed";
// الدرج جهاز تاني: رسالته منفصلة عشان ما تمسحش تحذير الطباعة اللي فيه زرار إعادة الطبع.
const DRAWER_FAILED_TOAST_ID = "pos-drawer-failed";

export default function PosPage() {
  const { user } = useAuth?.() ?? {};
  return <WorkingSessionGate>{({ session }) => <PosScreen user={user} session={session} />}</WorkingSessionGate>;
}

function PosScreen({ user, session }) {
  const qc = useQueryClient();
  // One idempotency intent per deliberate cash movement / handover: a double
  // tap or a retry after a lost response replays the same key instead of
  // posting the movement twice. Changed content is a new intention.
  const intentsRef = useRef(null);
  intentsRef.current ??= createIntentStore();
  const catalogQuery = useSessionCatalog(session.id); // this till's items, price and warehouse stock
  const catalog = useMemo(() => catalogQuery.data ?? [], [catalogQuery.data]);
  const [receipt, setReceipt] = useState(null);
  const [lastReceipt, setLastReceipt] = useState(null);
  const sale = usePosSale({
    sessionId: session.id,
    registerId: session.register_id,
    catalog,
    loadFreshCatalog: async () => (await qc.fetchQuery({ queryKey: SESSION_CATALOG_KEY(session.id), queryFn: () => fetchSessionCatalog(session.id), staleTime: 0 })) ?? [],
    onSold: (r) => {
      setReceipt(r);
      setLastReceipt(r);
      setDialog("receipt");
      qc.invalidateQueries({ queryKey: CATALOG_KEY }); // stock changed
    },
  });
  const { lines } = sale;
  const heldQuery = useHeldCarts(session.id, catalog);
  const [heldBusy, setHeldBusy] = useState(null);
  const [heldError, setHeldError] = useState(null);
  const [holding, setHolding] = useState(false);
  const refreshHeld = () => qc.invalidateQueries({ queryKey: HELD_KEY(session.id) });

  const [barcode, setBarcode] = useState("");
  const [scanError, setScanError] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [pickedCustomer, setPickedCustomer] = useState(null); // a picked customer; a typed name alone also books the sale to that customer (server find-or-create by name, finding 6)
  useEffect(() => {
    // The quote judges offers against the customer the sale will resolve:
    // the pick, else the typed phone/name exactly as confirmSale sends
    // them (the walk-in label is not a typed name).
    const typedName = customerName.trim();
    sale.setQuoteCustomer({
      customerId: pickedCustomer?.id ?? null,
      customerPhone,
      customerName: typedName === "عميل نقدي" ? "" : typedName,
    });
  }, [pickedCustomer, customerPhone, customerName]);
  const profile = useShiftProfile(session.profile_id);
  const requireCustomer = Boolean(profile.data?.require_customer);
  const customerSearch = useCustomerSearch(pickedCustomer ? "" : customerName);
  const needCustomer = customerBlock({ requireCustomer, customerId: pickedCustomer?.id });
  const [activeLineId, setActiveLineId] = useState(null);
  const [invoiceDiscountPct, setInvoiceDiscountPct] = useState(0);
  const [invoiceDiscountAmt, setInvoiceDiscountAmt] = useState(0);
  // The shift screen links here with ?held=1 to review parked invoices before closing: open that list once.
  const [searchParams, setSearchParams] = useSearchParams();
  const [dialog, setDialog] = useState(() => (searchParams.get("held") === "1" ? "held" : null)); // payment | receipt | cancel | held | note
  const [traceabilityDialog, setTraceabilityDialog] = useState(null);
  const [cashMovementOpen, setCashMovementOpen] = useState(false);
  const [cashMovementPending, setCashMovementPending] = useState(false);
  const [cashMovementError, setCashMovementError] = useState(null);
  const [handoverOpen, setHandoverOpen] = useState(false);
  // The handover dialog shows what the drawer should hold before it asks for the count.
  const drawerOn = Boolean(session?.tender?.take_payments);
  const drawerNow = useDrawerExpected(session?.id, handoverOpen && drawerOn);
  const [handoverPending, setHandoverPending] = useState(false);
  const [handoverError, setHandoverError] = useState(null);
  const [printerOpen, setPrinterOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const offlineSync = useOfflineSync({
    onSaleSynced: (result) => {
      toast.success(`تمت مزامنة فاتورة غير متصلة: ${result?.number || "OK"}`);
    },
    onError: (err) => {
      toast.error(`خطأ أثناء مزامنة فاتورة: ${err?.message || "خطأ"}`);
    },
  });
  useEffect(() => {
    if (searchParams.get("held") === "1") setSearchParams({}, { replace: true });
  }, [searchParams, setSearchParams]);
  const removedRef = useRef(null);

  const cashier = user?.full_name || user?.email || "";
  const hasLines = lines.length > 0;
  const displayCustomer = pickedCustomer?.name || customerName.trim() || "عميل نقدي";
  const quoteReady = hasLines && !sale.quote.loading && !sale.quote.error && !needCustomer;

  // Invoice discount = percentage of the subtotal + a fixed amount, sent to the backend as ONE amount.
  const subtotalNumber = Number(sale.quote.subtotal) || 0;
  // The lines' own discounts are priced first; the invoice discount (percentage + fixed) can only
  // take what is left of the invoice, whatever order the cashier typed things in.
  const lineDiscountsTotal = lines.reduce((sum, l) => sum + (Number(l.discount) || 0), 0);
  // Typed vs applied: the % is of the gross subtotal, but line discounts eat
  // the room first — say so instead of silently applying less.
  const typedInvoiceDiscount = +(
    (subtotalNumber * (Number(invoiceDiscountPct) || 0)) / 100 +
    (Number(invoiceDiscountAmt) || 0)
  ).toFixed(2);
  const appliedInvoiceDiscount = Math.min(
    Math.max(0, +(subtotalNumber - lineDiscountsTotal).toFixed(2)),
    typedInvoiceDiscount,
  );
  const offerNote =
    Number(sale.quote.offerDiscount) > 0
      ? `خصم العرض ${fmtMoney(Number(sale.quote.offerDiscount))}${sale.quote.appliedOffers?.length ? `: ${sale.quote.appliedOffers.map((a) => a.name).join("، ")}` : ""}`
      : "";
  const discountCapNote =
    typedInvoiceDiscount > appliedInvoiceDiscount + 0.004
      ? `الخصم المطبّق ${fmtMoney(appliedInvoiceDiscount)} فقط: خصومات الأصناف أخذت الباقي من قيمة الفاتورة.`
      : "";
  useEffect(() => {
    const room = Math.max(0, +(subtotalNumber - lineDiscountsTotal).toFixed(2));
    const fromPct = (subtotalNumber * (Number(invoiceDiscountPct) || 0)) / 100;
    const amount = Math.min(room, +(fromPct + (Number(invoiceDiscountAmt) || 0)).toFixed(2));
    sale.setInvoiceDiscount(amount > 0 ? String(amount) : "");

  }, [invoiceDiscountPct, invoiceDiscountAmt, subtotalNumber, lineDiscountsTotal]);

  // A fixed amount typed before the quote settled was kept as typed; once the
  // real room is known, the box itself shows the capped amount, not a number
  // the sale will silently not apply.
  useEffect(() => {
    if (!(subtotalNumber > 0) || sale.quote.loading) return;
    const pctDiscount = (subtotalNumber * (Number(invoiceDiscountPct) || 0)) / 100;
    const left = Math.max(0, +(subtotalNumber - lineDiscountsTotal - pctDiscount).toFixed(2));
    if ((Number(invoiceDiscountAmt) || 0) > left) setInvoiceDiscountAmt(left);
  }, [invoiceDiscountPct, invoiceDiscountAmt, subtotalNumber, lineDiscountsTotal, sale.quote.loading]);

  const finalTotals = {
    pieces: lines.reduce((s, l) => s + l.qty, 0),
    subTotal: Number(sale.quote.subtotal) || 0,
    linesDiscount: 0,
    invoiceDiscount: Number(sale.quote.discountTotal) || 0,
    pctDiscount: Number(sale.quote.discountTotal) || 0,
    total: Number(sale.quote.total) || 0,
  };

  async function addVariant(variant) {
    try {
      const trace = await supplyChainApi.getCheckoutTraceability(variant.id);
      if (trace && (trace.mode === "serial" || trace.mode === "batch")) {
        setTraceabilityDialog({
          variant,
          quantity: 1,
          traceInfo: trace,
        });
        return true;
      }
    } catch {
      /* proceed with regular add if traceability check is unavailable */
    }

    const r = sale.add(variant);
    if (!r.ok) {
      const looks = [variant.color, variant.size].filter(Boolean).join(" / ");
      setScanError(`${variant.productName}${looks ? ` (${looks})` : ""}: ${r.reason}`);
      return false;
    }
    setActiveLineId(String(variant.id));
    return true;
  }

  function handleTraceabilityConfirm({ serialCodes, lotId, lotCode }) {
    if (!traceabilityDialog?.variant) return;
    const v = traceabilityDialog.variant;
    const r = sale.add({
      ...v,
      serialCodes,
      lotId,
      lotCode,
    });
    setTraceabilityDialog(null);
    if (!r.ok) {
      const looks = [v.color, v.size].filter(Boolean).join(" / ");
      setScanError(`${v.productName}${looks ? ` (${looks})` : ""}: ${r.reason}`);
      return;
    }
    setActiveLineId(String(v.id));
    toast.success(`تمت إضافة ${v.productName}`);
  }

  // A scanner fires the next code before the previous answer is back. Codes are handled strictly one after
  // another (a queue), and the field is cleared only if it still holds the code we just handled, so the
  // next scanned code is never wiped by the previous one finishing.
  const scanQueue = useRef(createScanQueue());
  const clearIfStill = (clean) => setBarcode((cur) => clearedIfStill(cur, clean));

  function submitBarcode() {
    const clean = barcode.trim();
    if (!clean) return;
    scanQueue.current.push(() => handleBarcode(clean));
  }

  async function handleBarcode(clean) {
    // 1) a barcode scan is answered by the backend, 2) otherwise it is a name / code search.
    try {
      const scan = await sale.scan(clean);
      if (scan && scan.found === false && scan.refusal) {
        setScanError(scanRefusalText(scan.refusal, clean)); // a misread barcode or an out-of-catalog item: say so instead of "not found"
        return;
      }
      const hit = scan?.found ? catalog.find((v) => v.id === scan.variant_id) : null;
      if (hit) {
        if (await addVariant(hit)) {
          setScanError("");
          clearIfStill(clean);
          toast.success(`تمت إضافة ${hit.productName}`);
        }
        return;
      }
    } catch {
      /* fall through to the local search */
    }
    const hit = resolveTypedCode(catalog, clean);
    if (hit.kind === "one") {
      if (await addVariant(hit.variant)) {
        setScanError("");
        clearIfStill(clean);
        toast.success(`تمت إضافة ${hit.variant.productName}`);
      }
      return;
    }
    if (hit.kind === "soldout") {
      setScanError(`«${hit.variant.productName}» نفد من المخزون`);
      return;
    }
    setScanError(hit.kind === "many" ? `أكثر من صنف يطابق «${clean}» — اكتب الباركود أو الكود بالكامل` : `لا يوجد صنف بـ ${clean}`);
  }

  function removeLine(line) {
    const index = lines.findIndex((l) => l.lineId === line.lineId);
    removedRef.current = { line, index };
    sale.remove(line.lineId);
    toast.info(`تم حذف ${line.name} من الفاتورة`, {
      id: UNDO_TOAST_ID,
      action: {
        label: "تراجع",
        onClick: () => {
          const removed = removedRef.current;
          if (!removed) return;
          removedRef.current = null;
          const v = catalog.find((c) => c.id === removed.line.variantId);
          const r = sale.restoreLine(removed.line, removed.index, v?.stock);
          toast.dismiss(UNDO_TOAST_ID);
          if (!r.ok) toast.warning(r.reason);
          else if (r.clamped) toast.warning(`المتاح من ${removed.line.name} أقل الآن، اتخفضت الكمية`);
        },
      },
    });
  }

  function applyLineDiscount(lineId, pct) {
    const value = Math.min(100, Math.max(0, Number(pct) || 0));
    sale.setLineDiscount(lineId, value);
  }

  function applyInvoiceDiscount(value) {
    const pct = Math.min(100, Math.max(0, Number(value) || 0));
    setInvoiceDiscountPct(pct);
  }

  function applyInvoiceAmount(value) {
    const amount = Math.max(0, Number(value) || 0);
    // Typed before the quote settles, the subtotal is still 0 and clamping
    // against it would silently zero the cashier's number. Keep what was
    // typed; the effect above caps what is actually sent once the quote
    // lands, and the cap note names the applied amount.
    if (!(subtotalNumber > 0) || sale.quote.loading) {
      setInvoiceDiscountAmt(amount);
      return;
    }
    // A fixed discount can only take what is LEFT: the subtotal minus the lines' own discounts and
    // the invoice percentage. Capping at the bare subtotal let the three add up past the invoice,
    // which the server then refuses, so the sale got stuck instead of the box refusing the number.
    // The quote is debounced: typed before it lands, subtotalNumber is still 0 and the cap
    // would zero the box and keep it there. The lines' own gross is known synchronously and
    // is the same figure the quote prices from, so cap against it until the quote arrives.
    const gross = lines.reduce((sum, l) => sum + (Number(l.price) || 0) * l.qty, 0);
    const base = subtotalNumber > 0 ? subtotalNumber : gross;
    const pctDiscount = (base * (Number(invoiceDiscountPct) || 0)) / 100;
    const left = Math.max(0, +(base - lineDiscountsTotal - pctDiscount).toFixed(2));
    setInvoiceDiscountAmt(Math.min(amount, left));
  }

  function resetInvoice() {
    removedRef.current = null;
    toast.dismiss(UNDO_TOAST_ID);
    sale.clear();
    setInvoiceDiscountPct(0);
    setInvoiceDiscountAmt(0);
    setActiveLineId(null);
    setScanError("");
  }


  async function confirmHold(label) {
    if (holding) return;
    setHolding(true);
    setHeldError(null);
    try {
      await sale.hold({ label });
      await refreshHeld();
      resetInvoice();
      setDialog(null);
      toast.success("تم تعليق الفاتورة");
    } catch (e) {
      setHeldError(e?.message || "تعذّر تعليق الفاتورة");
    } finally {
      setHolding(false);
    }
  }

  async function resumeHeld(h) {
    if (hasLines) {
      setHeldError("أكمل الفاتورة الحالية أو علّقها أو ألغها أولاً قبل استعادة فاتورة أخرى");
      return;
    }
    setHeldBusy(h.id);
    setHeldError(null);
    try {
      const r = await sale.restore(h.id);
      await refreshHeld();
      if (r.lines.length === 0) {
        setHeldError("لا يمكن استعادة هذه الفاتورة: كل أصنافها نافدة أو غير متاحة. بقيت معلقة كما هي.");
        return;
      }
      setDialog(null);
      if (r.releaseError) toast.warning(`تمت الاستعادة لكن بقيت نسخة معلقة: ${r.releaseError}`);
      for (const d of r.dropped) toast.warning(`${d.name}: ${d.reason === "out_of_stock" ? "نافد من المخزون فتم حذفه" : "غير متاح فتم حذفه"}`);
      for (const a of r.adjusted) toast.warning(`${a.name}: المتاح ${a.got} فقط (كان ${a.wanted})`);
      toast.success(`تمت استعادة «${h.label}»`);
    } catch (e) {
      setHeldError(e?.message || "تعذّرت الاستعادة");
    } finally {
      setHeldBusy(null);
    }
  }

  async function deleteHeld(h) {
    setHeldBusy(h.id);
    setHeldError(null);
    try {
      await posApi.releaseHeldCart(h.id);
    } catch (e) {
      if (e?.status !== 404) setHeldError(e?.message || "تعذّر الحذف");
    } finally {
      await refreshHeld();
      setHeldBusy(null);
    }
  }

  async function confirmSale(tender = {}) {
    if (!offlineSync.isOnline) {
      // A till that records payments cannot settle a sale later: the server would refuse it.
      const offline = whenOffline(session.tender);
      if (!offline.queue) {
        toast.error(offline.message);
        return;
      }
      try {
        const { payload, intentKey } = sale.offlineSale({
          customerId: pickedCustomer?.id,
          customerPhone,
          customerName: displayCustomer === "عميل نقدي" ? "" : displayCustomer,
        });
        await enqueueOfflineSale({ registerId: session.register_id, payload, intentKey });
        await offlineSync.refreshCount();
        toast.info("تم حفظ الفاتورة محلياً وستُرسل تلقائياً فور عودة الاتصال.");
        resetInvoice();
        setDialog(null);
        return;
      } catch (err) {
        toast.error("تعذر حفظ الفاتورة دون اتصال: " + (err.message || "خطأ"));
        return;
      }
    }

    try {
      const r = await sale.confirm({
        cashier,
        customerName: displayCustomer === "عميل نقدي" ? "" : displayCustomer,
        customerId: pickedCustomer?.id,
        customerPhone,
        ...saleTender(tender),
      });

      for (const line of lines) {
        if (line.serialCodes && line.serialCodes.length > 0) {
          try {
            await supplyChainApi.markSerialsSold(line.variantId, line.serialCodes);
          } catch {
            // One retry, then say it out loud: a serial left "in stock" after
            // its sale silently corrupts serial stock.
            try {
              await supplyChainApi.markSerialsSold(line.variantId, line.serialCodes);
            } catch {
              toast.warning(
                `البيع تم، لكن تعذّر تعليم أرقام السيريال (${line.serialCodes.join("، ")}) كمباعة. بلّغ المسؤول لتصحيح مخزون السيريال.`,
                { duration: 20000 },
              );
            }
          }
        }
      }

      // The sale is already saved, so a printer failure never blocks it - but it is never silent
      // either: the cashier is told the paper is missing and offered the reprint.
      if (isPrinterConnected()) {
        try {
          const bytes = receiptBytes(printableReceipt(r, { fallbackName: session?.profile?.name || "فهرست" }));
          // The owner decides how many copies a till prints. Awaited, so a dead printer is noticed here.
          for (let n = 0; n < (r?.shop?.copies ?? 1); n += 1) await printRaw(bytes);
        } catch (err) {
          const notice = printFailureNotice(err, { receiptNumber: r?.number });
          if (notice) {
            toast.warning(notice.message, {
              id: PRINT_FAILED_TOAST_ID,
              duration: 15000,
              action: { label: notice.actionLabel, onClick: () => setReceipt(r) },
            });
          }
        }
        // The drawer opens for cash, not for a card-only sale. A till that
        // records no payments has no tender to read, so it keeps opening.
        const cashTendered = (r.payments ?? []).some((p) => p.method === "cash" && p.amount > 0);
        if (!r.hasPayment || cashTendered) {
          try {
            await kickCashDrawer();
          } catch {
            toast.warning(drawerFailureNotice().message, { id: DRAWER_FAILED_TOAST_ID, duration: 12000 });
          }
        }
      }

      setDialog("receipt");
      toast.success(`تم إتمام البيع ${r.number} بمبلغ ${fmtMoney(r.total)}`);
      if (r.customerNotice === "name_duplicate_created") {
        toast.warning("تم البيع وتسجيل العميل بالاسم، لكن يوجد أكثر من عميل بالاسم نفسه — اختر العميل من القائمة في المرة التالية لتذهب الفاتورة إلى ملفه.", { duration: 9000 });
      }
      if (r.customerNotice === "phone_not_recorded") {
        // Sold, but the number could not be attached: the customer will not find this invoice from a chat.
        toast.warning("تم البيع، لكن رقم التليفون غير صحيح فلم يُسجَّل على الفاتورة. راجع الرقم مع العميل.", { duration: 9000 });
      }
      setInvoiceDiscountPct(0);
      setInvoiceDiscountAmt(0);
      setCustomerName("");
      setCustomerPhone("");
      setPickedCustomer(null);
    } catch (e) {
      if ((!navigator.onLine || e?.message?.includes("Failed to fetch") || e?.message?.includes("NetworkError")) && whenOffline(session.tender).queue) {
        try {
          const { payload, intentKey } = sale.offlineSale({
            customerId: pickedCustomer?.id,
            customerPhone,
            customerName: displayCustomer === "عميل نقدي" ? "" : displayCustomer,
          });
          await enqueueOfflineSale({ registerId: session.register_id, payload, intentKey });
          await offlineSync.refreshCount();
          toast.info("انقطع الاتصال: تم حفظ الفاتورة محلياً وستُرسل تلقائياً فور عودة الاتصال.");
          resetInvoice();
          setDialog(null);
          return;
        } catch {
          /* fallback to showing payError */
        }
      }
      /* the confirm dialog shows sale.payError and stays open so the cashier can retry safely */
    }
  }

  const handleCashMovementConfirm = async ({ reason, amount, notes, category }) => {
    setCashMovementError(null);
    setCashMovementPending(true);
    try {
      await posApi.addCashMovement(
        session.id,
        { reason, amount, notes, category },
        intentsRef.current.take("cash-movement", { sessionId: session.id, reason, amount, notes, category }),
      );
      intentsRef.current.done("cash-movement");
      toast.success("تم تسجيل الحركة النقدية بالدرج بنجاح.");
      setCashMovementOpen(false);
      qc.invalidateQueries({ queryKey: ["cashier", "session", session.id] });
    } catch (err) {
      setCashMovementError(err?.message || "فشل تسجيل الحركة النقدية.");
    } finally {
      setCashMovementPending(false);
    }
  };

  const handleHandoverConfirm = async ({ newCashierId, countedCash, varianceReason, denominations }) => {
    setHandoverError(null);
    setHandoverPending(true);
    try {
      await posApi.handoverSession(
        session.id,
        { newCashierId, countedCash, varianceReason, denominations },
        intentsRef.current.take("handover", { sessionId: session.id, newCashierId, countedCash, varianceReason, denominations }),
      );
      intentsRef.current.done("handover");
      toast.success("تم تسليم الوردية بنجاح.");
      setHandoverOpen(false);
      qc.invalidateQueries({ queryKey: ["cashier", "session", session.id] });
      window.location.reload();
    } catch (err) {
      setHandoverError(err?.message || "فشل تسليم الوردية.");
    } finally {
      setHandoverPending(false);
    }
  };

  useEffect(() => {
    function onKey(e) {
      if (isPlainFunctionKey(e, "F2") && quoteReady && !dialog) {
        e.preventDefault();
        setDialog("payment");
      }
      if (isPlainFunctionKey(e, "F4") && hasLines && !dialog) {
        e.preventDefault();
        setHeldError(null);
        setDialog("hold");
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [quoteReady, hasLines, dialog]);

  // جسر الماسح من صدفة سطح المكتب: عندما لا يكون التركيز داخل حقل إدخال يصل الكود عبر حدث
  // "fihrist:scan" فيُدفَع لنفس طابور المعالجة. handleBarcode يتجدد كل رسمة، لذا يُمسك عبر
  // ref (على نمط clearIfStill) ليقرأ الجسر أحدث نسخة منها دائمًا.
  const handleBarcodeRef = useRef(() => {});
  useEffect(() => {
    handleBarcodeRef.current = handleBarcode;
  });
  useEffect(() => {
    const onShellScan = (code) => scanQueue.current.push(() => handleBarcodeRef.current(code));
    registerScanHandler(onShellScan);
    return () => unregisterScanHandler(onShellScan);
  }, []);

  return (
    <div className="animate-fade-up flex h-full min-h-0 flex-col gap-3 overflow-hidden">
      <PosHeaderBar
        invoiceNo={lastReceipt ? `بعد ${lastReceipt.number}` : "جديدة"}
        cashier={cashier}
        shiftOpenedAt={session.opened_at}
        suspendedCount={heldQuery.data?.length ?? 0}
        onRestore={() => {
          setHeldError(null);
          refreshHeld();
          setDialog("held");
        }}
        onCashMovement={() => {
          setCashMovementError(null);
          setCashMovementOpen(true);
        }}
        onHandover={() => {
          setHandoverError(null);
          setHandoverOpen(true);
        }}
        onPrinterSetup={() => setPrinterOpen(true)}
        onPickVariant={() => setPickerOpen(true)}
        isOnline={offlineSync.isOnline}
        offlineCount={offlineSync.pendingCount}
        onSyncOffline={offlineSync.syncPending}
      />

      <PosInvoiceTable
        lines={lines}
        totals={finalTotals}
        barcode={barcode}
        onBarcodeChange={setBarcode}
        onBarcodeSubmit={submitBarcode}
        activeLineId={activeLineId}
        onActivate={setActiveLineId}
        onQty={sale.setQty}
        onQtyStep={sale.stepQty}
        onDiscount={applyLineDiscount}
        onRemove={removeLine}
      >
        <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-3 border-t border-border bg-muted/30 px-3 py-2">
          {scanError || sale.quote.error || catalogQuery.isError ? (
            <p className="flex w-full items-center gap-3 text-[11px] font-semibold text-rose-600" role="alert">
              <TriangleAlert className="h-3.5 w-3.5" />
              {scanError || sale.quote.error || "تعذّر تحميل الأصناف من الخادم"}
            </p>
          ) : null}

          <PosInvoiceDiscounts
            pct={invoiceDiscountPct}
            onPctChange={applyInvoiceDiscount}
            amount={invoiceDiscountAmt}
            onAmountChange={applyInvoiceAmount}
            disabled={!hasLines}
            note={discountCapNote}
            couponCode={sale.couponCode}
            onCouponChange={sale.setCouponCode}
            offerNote={offerNote}
          />

          <PosCustomerFields
            name={customerName}
            onNameChange={setCustomerName}
            phone={customerPhone}
            onPhoneChange={setCustomerPhone}
            customer={pickedCustomer}
            onPick={(c) => {
              setPickedCustomer(c);
              if (c) setCustomerName("");
            }}
            results={customerSearch.data ?? []}
            searching={customerSearch.isFetching}
            required={requireCustomer}
          />
          {hasLines && needCustomer ? <p role="alert" className="max-w-[230px] text-[11px] font-bold text-destructive">{needCustomer}</p> : null}

          <PosInvoiceSummary subTotal={finalTotals.subTotal} discount={finalTotals.invoiceDiscount} total={finalTotals.total} />
        </div>
      </PosInvoiceTable>

      <PosActionsBar
        hasLines={quoteReady}
        hasLastReceipt={!!lastReceipt}
        hasNote={Boolean(sale.note)}
        payLabel="دفع وطباعة"
        onPay={() => setDialog("payment")}
        onSuspend={() => {
          setHeldError(null);
          setDialog("hold");
        }}
        onCancel={() => setDialog("cancel")}
        onNew={() => {
          resetInvoice();
          toast.info("تم بدء فاتورة جديدة");
        }}
        onReprint={() => {
          setReceipt(lastReceipt);
          setDialog("receipt");
        }}
        onNote={() => setDialog("note")}
      />

      <ConfirmSaleDialog
        open={dialog === "payment"}
        onOpenChange={(open) => setDialog(open ? "payment" : null)}
        total={sale.quote.total}
        customerName={displayCustomer}
        onConfirm={confirmSale}
        pending={sale.paying}
        error={sale.payError}
        rules={session.tender}
        saleKey={`${sale.lines.map((l) => `${l.variantId}:${l.qty}:${l.discountPct}`).join("|")}#${sale.couponCode.trim().toUpperCase()}`}
        customer={{ customerId: pickedCustomer?.id, customerPhone }}
      />

      <NoteDialog
        open={dialog === "note"}
        onOpenChange={(open) => setDialog(open ? "note" : null)}
        value={sale.note}
        onSave={(text) => {
          sale.setNote(text);
          setDialog(null);
        }}
      />

      <HoldDialog open={dialog === "hold"} onOpenChange={(open) => setDialog(open ? "hold" : null)} defaultLabel={customerName.trim()} pending={holding} error={heldError} onConfirm={confirmHold} />

      <SuspendedDialog
        open={dialog === "held"}
        onOpenChange={(open) => setDialog(open ? "held" : null)}
        held={heldQuery.data ?? []}
        loading={heldQuery.isLoading}
        error={heldError || (heldQuery.isError ? "تعذّر تحميل الفواتير المعلقة" : null)}
        busyId={heldBusy}
        onResume={resumeHeld}
        onDelete={deleteHeld}
      />

      <ConfirmDialog
        open={dialog === "cancel"}
        onOpenChange={(open) => setDialog(open ? "cancel" : null)}
        title="إلغاء الفاتورة الحالية"
        description="سيتم حذف كل الأصناف والخصومات المسجلة في هذه الفاتورة. لا يمكن التراجع."
        confirmLabel="إلغاء الفاتورة"
        onConfirm={() => {
          resetInvoice();
          toast.info("تم إلغاء الفاتورة الحالية");
        }}
      />

      <ReceiptDialog
        open={dialog === "receipt"}
        onOpenChange={(open) => {
          if (!open) {
            setDialog(null);
            setReceipt(null);
          }
        }}
        receipt={receipt}
        onNewSale={() => resetInvoice()}
      />

      {traceabilityDialog ? (
        <TraceabilityDialog
          open={Boolean(traceabilityDialog)}
          onOpenChange={(open) => {
            if (!open) setTraceabilityDialog(null);
          }}
          variant={traceabilityDialog.variant}
          quantity={traceabilityDialog.quantity}
          traceInfo={traceabilityDialog.traceInfo}
          onConfirm={handleTraceabilityConfirm}
        />
      ) : null}

      <CashMovementDialog
        open={cashMovementOpen}
        onOpenChange={setCashMovementOpen}
        pending={cashMovementPending}
        error={cashMovementError}
        onConfirm={handleCashMovementConfirm}
      />

      <ShiftHandoverDialog
        open={handoverOpen}
        onOpenChange={setHandoverOpen}
        currentCashierId={session.cashier_user_id}
        drawerOn={drawerOn}
        expectedCash={drawerNow.data?.expected_cash ?? null}
        pending={handoverPending}
        error={handoverError}
        onConfirm={handleHandoverConfirm}
      />

      <PrinterSetupDialog
        open={printerOpen}
        onOpenChange={setPrinterOpen}
      />

      <VariantPickerDialog
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        catalog={catalog}
        onPick={async (variant) => {
          if (await addVariant(variant)) toast.success(`تمت إضافة ${variant.productName}`);
        }}
      />
    </div>
  );
}
