import { useMemo, useState } from "react";
import { Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ConfirmDialog from "@/cashier/components/ui-kit/ConfirmDialog";
import SupplierReturnFilters from "@/cashier/components/supplier-returns/SupplierReturnFilters";
import SupplierReturnDialog from "@/cashier/components/supplier-returns/SupplierReturnDialog";
import SupplierReturnDetailsDialog from "@/cashier/components/supplier-returns/SupplierReturnDetailsDialog";
import supplierReturnColumns from "@/cashier/components/supplier-returns/supplierReturnColumns";
import { fromMinor, sumMoney, toMinor } from "@/cashier/api/money";
import {
  RETURN_STATUS_LABEL,
  SETTLEMENT_LABEL,
  buildReturnAcceptance,
  filterReturns,
  purchasingErrorMessage,
  returnsSummary,
} from "@/cashier/api/purchasingAdapter";
import { useWorkingSession } from "@/cashier/api/useShifts";
import { INVENTORY_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
import { useOptionalT } from "@/lib/i18n";
import {
  useAcceptSupplierReturn,
  useCancelSupplierReturn,
  useCreateSupplierReturn,
  useLinkSupplierReturnReplacement,
  usePurchaseOrders,
  usePurchasingCatalog,
  useRejectSupplierReturn,
  useSupplierReturns,
  useSuppliers,
} from "@/cashier/api/usePurchasing";
import { fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { shopToday } from "@/cashier/lib/period";
import { exportCsv } from "@/cashier/lib/exportCsv";

const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/933844b43_generated_image.png";
const HERO_ALT = "صندوق مرتجع مغلق على منضدة المخزن";

const EXPORT_COLUMNS = [
  { header: "رقم المرتجع", key: "number" },
  { header: "التاريخ", value: (r) => fmtDate(r.date) },
  { header: "المورد", key: "supplierName" },
  { header: "فاتورة التوريد", key: "poNumber" },
  { header: "الأصناف", value: (r) => r.items.map((i) => `${i.name} ${i.color} ${i.size} ×${i.qty}`.replace(/\s+/g, " ")).join(" ; ") },
  { header: "الكمية المرسلة", key: "qty" },
  { header: "الكمية المقبولة", value: (r) => (r.status === "accepted" || r.status === "partial" ? r.acceptedQty : "") },
  { header: "القيمة", key: "amount" },
  { header: "التسوية", value: (r) => SETTLEMENT_LABEL[r.settlement] ?? "—" },
  // A return under review or refused is not money: Excel must not sum it as such.
  { header: "قرار المورد", value: (r) => RETURN_STATUS_LABEL[r.status] ?? "—" },
  { header: "فاتورة البديل", value: (r) => r.replacementNumber ?? "" },
];

/**
 * Supplier returns — the sole goods-out-to-supplier page. White surface,
 * compact hero image, one filter line, dynamic summary stated once, table
 * fills the remaining height with its own thin scrollbar. Matches the
 * approved model in supplier-returns-page/index.html.
 */
export default function SupplierReturnsPage() {
  const t = useOptionalT();
  const suppliers = useSuppliers();
  const names = useMemo(() => Object.fromEntries((suppliers.data ?? []).map((s) => [s.id, s.name])), [suppliers.data]);
  const catalog = usePurchasingCatalog();
  const variants = useMemo(() => Object.fromEntries((catalog.data ?? []).map((v) => [v.id, v])), [catalog.data]);
  const orders = usePurchaseOrders({ suppliers: names, variants });
  const orderNumbers = useMemo(() => Object.fromEntries((orders.data ?? []).map((o) => [o.id, o.number])), [orders.data]);
  const returns = useSupplierReturns({ suppliers: names, variants, orders: orderNumbers });
  const create = useCreateSupplierReturn();
  const accept = useAcceptSupplierReturn();
  const reject = useRejectSupplierReturn();
  const cancel = useCancelSupplierReturn();
  const linkReplacement = useLinkSupplierReturnReplacement();
  // A cash settlement comes back over the counter, so it goes into the OPEN drawer.
  const { data: working } = useWorkingSession();
  const sessionId = working?.status === "open" ? (working.session?.id ?? null) : null;

  const [term, setTerm] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [settlement, setSettlement] = useState("");
  const [status, setStatus] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [detailsId, setDetailsId] = useState(null);
  const [confirming, setConfirming] = useState(null); // { ret, action: accept|reject|cancel, acceptedLines }
  const access = usePermissions();
  const canWrite = mayWrite(access, INVENTORY_WRITE);
  const writeTitle = canWrite ? undefined : t("pur.needsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل مرتجعات الموردين");

  const records = returns.data ?? [];
  const rows = filterReturns(records, { term, supplierId, settlement, status, dateFrom, dateTo });
  const summary = returnsSummary(records, { todayIso: shopToday() });
  const details = records.find((r) => r.id === detailsId) ?? null;
  const busyId = [accept, reject, cancel].find((m) => m.isPending)?.variables?.id ?? null;
  const decisionError = [accept.error, reject.error, cancel.error, linkReplacement.error].find(Boolean);
  const firstDay = !returns.isLoading && !returns.error && records.length === 0;

  function submit(payload) {
    if (!canWrite) { toast.error(t("sret.createNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية تسجيل مرتجعات الموردين.")); return; }
    create.mutate(
      { slot: "create", payload },
      {
        onSuccess: (ret) => {
          setDialogOpen(false);
          toast.success(t("sret.createdToast", {
            number: ret.number,
            _fallback: "تم تسجيل المرتجع {number}: البضاعة خرجت من المخزن وبانتظار قرار المورد",
          }));
        },
      },
    );
  }

  function decide(ret, action, acceptedLines = null) {
    if (!canWrite) { toast.error(t("sret.decisionNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية قبول أو رفض مرتجعات الموردين.")); return; }
    if (action === "reject") {
      reject.mutate({ slot: `reject:${ret.id}`, id: ret.id },
        { onSuccess: () => toast.success(t("sret.rejectedToast", { number: ret.number, _fallback: "تم رفض المرتجع {number}: البضاعة رجعت للمخزن" })) });
      return;
    }
    if (action === "cancel") {
      cancel.mutate({ slot: `cancel:${ret.id}`, id: ret.id },
        { onSuccess: () => toast.success(t("sret.cancelledToast", { number: ret.number, _fallback: "أُلغي المرتجع {number} ورجعت البضاعة للمخزن" })) });
      return;
    }
    const body = buildReturnAcceptance(ret, { sessionId, acceptedLines });
    if (!body.ok) { toast.error(body.error); return; }
    accept.mutate(
      { slot: `accept:${ret.id}`, id: ret.id, payload: body.payload },
      {
        onSuccess: (updated) => {
          if (updated.status === "rejected") {
            toast.success(t("sret.rejectedToast", { number: ret.number, _fallback: "تم رفض المرتجع {number}: البضاعة رجعت للمخزن" }));
          } else if (updated.status === "partial") {
            toast.success(t("sret.partialToast", { number: ret.number, _fallback: "قبول جزئي للمرتجع {number}: المرفوض رجع للمخزن" }));
          } else {
            toast.success(ret.settlement === "cash"
              ? t("sret.acceptedCashToast", { number: ret.number, _fallback: "تم قبول المرتجع {number} والفلوس دخلت درج الوردية" })
              : t("sret.acceptedToast", { number: ret.number, _fallback: "تم قبول المرتجع {number}: التسوية على حساب المورد" }));
          }
        },
      },
    );
  }

  const columns = supplierReturnColumns({
    t, canWrite, busyId,
    onDetails: (r) => setDetailsId(r.id),
    onAccept: (r) => setConfirming({ ret: r, action: "accept", acceptedLines: null }),
    onReject: (r) => setConfirming({ ret: r, action: "reject" }),
  });
  const shownAmount = sumMoney(rows.filter((r) => r.status === "accepted" || r.status === "partial").map((r) => r.amount));
  const shownQty = rows.reduce((s, r) => s + r.qty, 0);
  const stalePending = summary.oldestPendingDays !== null && summary.oldestPendingDays >= 7;

  const stats = [
    summary.review > 0 && {
      label: t("sret.pendingAll", "بانتظار المورد"),
      value: `${fmtInt(summary.review)} ${t("sret.returnsWord", "مرتجعات")}`,
      hint: t("sret.pendingHint", {
        amount: fmtMoney(summary.pendingAmount),
        days: fmtInt(summary.oldestPendingDays ?? 0),
        _fallback: "قيمتها {amount} — ليست مالًا بعد · أقدمها منذ {days} أيام",
      }),
      alert: stalePending,
    },
    toMinor(summary.credit) > 0 && {
      label: t("sret.creditAll", "خصم من الحساب (مقبول)"),
      value: fmtMoney(summary.credit),
      hint: t("sret.creditHint", "قلّلت المستحق للموردين"),
    },
    toMinor(summary.cash) > 0 && {
      label: t("sret.cashAll", "استرداد نقدي (مقبول)"),
      value: fmtMoney(summary.cash),
      hint: t("sret.cashHint", "دخلت درج الوردية — المستحق لم يتغير بها"),
    },
    summary.replaceAwaiting > 0 && {
      label: t("sret.replaceAwaiting", "بديل منتظر"),
      value: fmtInt(summary.replaceAwaiting),
      hint: t("sret.replaceHint", "استبدال مقبول لم تصل فاتورة بديله بعد"),
    },
  ].filter(Boolean);

  return (
    <div dir="rtl" className="flex h-full min-h-0 flex-col gap-3 bg-white p-3 text-foreground sm:p-4">
      <PageHero compact image={HERO_IMAGE} imageAlt={HERO_ALT}
        title={t("sret.title", "مرتجعات الموردين")}
        description={t("sret.subtitle", "البضاعة الراجعة للمورد تخرج من المخزن فورًا، والمال يتحرك عند قبول المورد: خصم من حسابه، أو نقدي يدخل الدرج، أو بديل يصل لاحقًا.")}>
        <Button variant="outline" className="h-10 bg-white"
          onClick={() => {
            exportCsv("مرتجعات-الموردين.csv", EXPORT_COLUMNS, rows);
            toast.success(t("sret.exportedToast", { count: fmtInt(rows.length), _fallback: "تم تصدير {count} مرتجعًا" }));
          }}>
          <Download className="h-4 w-4" />{t("pur.exportCsv", "تصدير ملف CSV")}
        </Button>
        <Button className="h-10 font-bold" disabled={!canWrite} title={writeTitle}
          data-testid={canWrite ? undefined : "supplier-return-create-readonly"}
          onClick={() => { create.reset(); setDialogOpen(true); }}>
          <Plus className="h-4 w-4" />{t("sret.createTitle", "تسجيل مرتجع للمورد")}
        </Button>
      </PageHero>

      {returns.error ? (
        <div role="alert" className="flex flex-none items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>{t("sret.loadError", "تعذّر تحميل المرتجعات")}: {purchasingErrorMessage(returns.error)}</span>
          <Button variant="outline" className="h-8" onClick={() => returns.refetch()}>{t("pur.retry", "إعادة المحاولة")}</Button>
        </div>
      ) : null}
      {decisionError ? (
        <div role="alert" className="flex-none rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          {purchasingErrorMessage(decisionError)}
        </div>
      ) : null}

      {!firstDay ? (
        <SupplierReturnFilters
          term={term} onTerm={setTerm}
          supplierId={supplierId} onSupplier={setSupplierId}
          settlement={settlement} onSettlement={setSettlement}
          status={status} onStatus={setStatus}
          dateFrom={dateFrom} onDateFrom={setDateFrom}
          dateTo={dateTo} onDateTo={setDateTo}
          suppliers={suppliers.data ?? []}
          onReset={() => { setTerm(""); setSupplierId(""); setSettlement(""); setStatus(""); setDateFrom(""); setDateTo(""); }}
        />
      ) : null}

      {!firstDay && stats.length > 0 ? (
        <section aria-label={t("sret.summary", "ملخص المرتجعات")}
          className="flex flex-none flex-wrap overflow-hidden rounded-xl border border-border bg-white">
          {stats.map((stat) => (
            <div key={stat.label} className={`min-w-[190px] flex-1 border-border px-4 py-2.5 [&+&]:border-s ${stat.alert ? "bg-amber-50" : ""}`}>
              <span className="block text-[12px] text-muted-foreground">{stat.label}</span>
              <b className={`num block text-[20px] font-bold leading-7 ${stat.alert ? "text-amber-800" : ""}`}>
                {returns.isLoading ? "…" : stat.value}
              </b>
              <span className="block text-[12px] leading-[18px] text-muted-foreground">{stat.hint}</span>
            </div>
          ))}
        </section>
      ) : null}

      {firstDay ? (
        <section className="flex min-h-0 flex-1 flex-col gap-4 rounded-xl border border-border bg-white p-4">
          <div className="flex shrink-0 flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-base font-semibold">{t("sret.firstDayTitle", "لا توجد مرتجعات للموردين بعد")}</h2>
              <p className="mt-1 max-w-xl text-sm leading-6 text-muted-foreground">
                {t("sret.firstDayBody", "أول بضاعة ترجع لمورد تُسجَّل هنا بمستند واحد، وتخرج من المخزن فورًا.")}
              </p>
            </div>
            {canWrite ? (
              <Button className="font-bold" onClick={() => setDialogOpen(true)}>
                <Plus className="h-4 w-4" />{t("sret.createTitle", "تسجيل مرتجع للمورد")}
              </Button>
            ) : null}
          </div>
          {/* Real readiness, from the shop's own records: what a first return
              can be recorded against right now. */}
          <dl className="grid shrink-0 gap-3 sm:grid-cols-3">
            {[
              [t("pur.suppliersWord", "الموردين"), (suppliers.data ?? []).length],
              [t("pur.countShown", "عدد فواتير التوريد المعروضة"), (orders.data ?? []).length],
              [t("pur.catalogWord", "كتالوج الأصناف"), (catalog.data ?? []).length],
            ].map(([label, count]) => (
              <div key={label} className="flex items-center justify-between gap-3 rounded-xl border border-border bg-white px-4 py-3">
                <dt className="text-[12px] font-semibold text-muted-foreground">{label}</dt>
                <dd className="num text-[15px] font-bold">{fmtInt(count)}</dd>
              </div>
            ))}
          </dl>
          {/* The workflow itself, distributed over the full remaining height. */}
          <div className="grid min-h-0 flex-1 gap-3 lg:grid-cols-3">
            {[
              [t("sret.step1Title", "١ — سجّل المرتجع"), t("sret.step1Body", "اختر المورد وفاتورة التوريد إن وُجدت، وأضف البنود لونًا ومقاسًا. البضاعة تخرج من المخزن فورًا.")],
              [t("sret.step2Title", "٢ — ابعث إذن الإرجاع"), t("sret.step2Body", "اطبع الإذن أو انسخ رسالة واتساب من تفاصيل المرتجع. لا إرسال تلقائي أبدًا.")],
              [t("sret.step3Title", "٣ — سجّل قرار المورد"), t("sret.step3Body", "قبول كلي أو جزئي أو رفض. عندها فقط يتحرك المال أو ترجع البضاعة للرف.")],
            ].map(([title, body]) => (
              <div key={title} className="flex min-h-0 flex-col justify-between gap-3 rounded-xl border border-border bg-white p-4 text-start">
                <b className="block text-sm">{title}</b>
                <span className="block text-[12px] leading-[18px] text-muted-foreground">{body}</span>
              </div>
            ))}
          </div>
        </section>
      ) : !returns.isLoading && !returns.error && rows.length === 0 ? (
        <section className="flex min-h-0 flex-1 flex-col justify-between gap-4 rounded-xl border border-border bg-white p-4">
          <div>
            <h2 className="text-base font-semibold">{t("sret.emptyFiltered", "لا توجد مرتجعات مطابقة")}</h2>
            <p className="mt-1 max-w-xl text-sm leading-6 text-muted-foreground">
              {t("sret.emptyFilteredBody", "غيّر الفلاتر أو وسّع نطاق التاريخ.")}
            </p>
          </div>
          {/* The filters that produced this empty result, spread over the
              height so the owner sees exactly what to widen. */}
          <ul className="flex min-h-0 flex-1 flex-col">
            {[
              [t("sret.searchLabel", "بحث برقم المرتجع أو المورد أو الصنف"), term],
              [t("sret.supplier", "المورد"), names[supplierId] ?? ""],
              [t("sret.settlement", "التسوية"), SETTLEMENT_LABEL[settlement] ?? ""],
              [t("sret.decision", "قرار المورد"), RETURN_STATUS_LABEL[status] ?? ""],
              [t("sret.dateFrom", "من تاريخ"), dateFrom],
              [t("sret.dateTo", "إلى تاريخ"), dateTo],
            ].map(([label, value]) => (
              <li key={label} className="flex min-h-[34px] flex-1 items-center justify-between gap-3 border-b border-border/70 py-1.5 last:border-b-0">
                <span className="text-[12px] font-semibold">{label}</span>
                <span className="num text-[12px] text-muted-foreground">{value || "—"}</span>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="num text-[12px] text-muted-foreground">
              {fmtInt(records.length)} {t("sret.shownWord", "مرتجعًا معروضًا")}
            </p>
            <Button variant="outline" className="bg-white"
              onClick={() => { setTerm(""); setSupplierId(""); setSettlement(""); setStatus(""); setDateFrom(""); setDateTo(""); }}>
              {t("sret.reset", "إعادة تعيين")}
            </Button>
          </div>
        </section>
      ) : (
        <DataTable
          className="overflow-hidden rounded-xl border border-border bg-white !shadow-none [&_thead_tr]:bg-white [&_tbody_tr]:border-b [&_tbody_tr]:border-border"
          columns={columns}
          rows={rows}
          loading={returns.isLoading}
          loadingLabel={t("sret.loading", "جارٍ تحميل مرتجعات الموردين…")}
          emptyTitle={returns.error ? t("sret.loadError", "تعذّر تحميل المرتجعات") : t("sret.emptyFiltered", "لا توجد مرتجعات مطابقة")}
          emptyDescription={returns.error
            ? t("sret.loadErrorBody", "الأرقام غير معروضة لأن التحميل توقف — جرّب إعادة المحاولة أعلاه.")
            : t("sret.emptyFilteredBody", "غيّر الفلاتر أو وسّع نطاق التاريخ.")}
          onRowClick={(r) => setDetailsId(r.id)}
          footerNote={`${fmtInt(rows.length)} ${t("sret.shownWord", "مرتجعًا معروضًا")} • ${t("sret.shownAccepted", "المقبول المعروض")} ${fmtMoney(shownAmount)} • ${fmtInt(shownQty)} ${t("sret.piecesWord", "قطعة")} • ${t("sret.cairoDay", "حدود اليوم بتوقيت القاهرة")}`}
        />
      )}

      <SupplierReturnDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        suppliers={(suppliers.data ?? []).filter((s) => s.status === "active")}
        orders={orders.data ?? []}
        catalog={catalog.data ?? []}
        onSubmit={submit}
        pending={create.isPending}
        error={create.error ? purchasingErrorMessage(create.error) : ""}
      />

      <SupplierReturnDetailsDialog
        ret={details}
        open={Boolean(details)}
        onOpenChange={(open) => { if (!open) setDetailsId(null); }}
        canWrite={canWrite}
        busy={busyId === details?.id || linkReplacement.isPending}
        orders={orders.data ?? []}
        onAccept={(ret, acceptedLines) => setConfirming({ ret, action: "accept", acceptedLines })}
        onReject={(ret) => setConfirming({ ret, action: "reject" })}
        onCancel={(ret) => setConfirming({ ret, action: "cancel" })}
        onLinkReplacement={(ret, purchaseOrderId) => {
          if (!canWrite) { toast.error(t("sret.decisionNeedsPermission", "اطلب من صاحب المحل يفتح لك صلاحية قرار مرتجعات الموردين.")); return; }
          linkReplacement.mutate(
            { slot: `replacement:${ret.id}`, id: ret.id, payload: { purchase_order_id: purchaseOrderId } },
            { onSuccess: () => toast.success(t("sret.replacementLinkedToast", { number: ret.number, _fallback: "رُبطت فاتورة البديل بالمرتجع {number}" })) },
          );
        }}
      />

      <ConfirmDialog
        open={!!confirming}
        onOpenChange={(next) => !next && setConfirming(null)}
        title={
          confirming?.action === "accept"
            ? t("sret.confirmAcceptTitle", { number: confirming.ret.number, _fallback: "قبول المرتجع {number}؟" })
            : confirming?.action === "cancel"
              ? t("sret.confirmCancelTitle", { number: confirming.ret.number, _fallback: "إلغاء المرتجع {number}؟" })
              : t("sret.confirmRejectTitle", { number: confirming?.ret.number ?? "", _fallback: "رفض المرتجع {number}؟" })
        }
        description={
          confirming?.action === "accept"
            ? confirming.ret.settlement === "cash"
              ? t("sret.confirmCashBody", { amount: fmtMoney(acceptedAmount(confirming)), _fallback: "المورد قبل المرتجع والتسوية نقدية ({amount}): الفلوس هتدخل درج الوردية المفتوحة. القرار لا يمكن التراجع عنه." })
              : t("sret.confirmCreditBody", { amount: fmtMoney(acceptedAmount(confirming)), _fallback: "المورد قبل المرتجع ({amount}): التسوية هتتسجل على حساب المورد. القرار لا يمكن التراجع عنه." })
            : confirming?.action === "cancel"
              ? t("sret.confirmCancelBody", "هتلغي المرتجع قبل قرار المورد: البضاعة هترجع للمخزن، ولن يُسجَّل رفضًا من المورد.")
              : t("sret.confirmRejectBody", "المورد رفض المرتجع: البضاعة هترجع للمخزن. القرار لا يمكن التراجع عنه.")
        }
        confirmLabel={
          confirming?.action === "accept" ? t("sret.accept", "قبول المرتجع")
            : confirming?.action === "cancel" ? t("sret.cancelReturn", "إلغاء المرتجع")
              : t("sret.reject", "رفض المرتجع")
        }
        tone={confirming?.action === "accept" ? "primary" : "danger"}
        onConfirm={() => {
          const { ret, action, acceptedLines } = confirming;
          setConfirming(null);
          decide(ret, action, acceptedLines);
        }}
      />
    </div>
  );
}


/** Accepted value for the confirm text: full total, or the pro-rata partial share. */
function acceptedAmount(confirming) {
  if (!confirming?.acceptedLines) return confirming.ret.amount;
  const byVariant = Object.fromEntries(confirming.acceptedLines.map((l) => [l.variantId, l.acceptedQty]));
  const minor = confirming.ret.items.reduce(
    (sum, i) => sum + Math.round((toMinor(i.total) * (byVariant[i.variantId] ?? 0)) / i.qty),
    0,
  );
  return fromMinor(minor);
}
