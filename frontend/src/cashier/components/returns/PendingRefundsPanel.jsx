import { useState } from "react";
import { toast } from "sonner";
import { posApi } from "@/cashier/api/posApi";
import { fmtMoney } from "@/cashier/lib/format";
import { useOptionalT } from "@/lib/i18n";

const METHOD_LABEL = { cash: "نقدي", card: "بطاقة", transfer: "تحويل", bank_transfer: "تحويل بنكي", wallet: "محفظة" };

/**
 * رد البطاقة أو المحفظة بيحصل على ماكينة المحل، مش هنا.
 *
 * الخادم بيسجّل الجزء ده `pending` وبيقول للمتصفح إنه مستني تأكيد. الشاشة لازم تعرضه وتاخد رقم
 * المرجع من الماكينة، وإلا كان النظام بيدّعي إن الفلوس رجعت والعميل لسه مستنيها.
 *
 * `readOnly`: no shift is open, so the panel only SHOWS what is owed. Confirming a reversal
 * flips a pending refund to processed and moves payment state and LTV, and rejecting one
 * frees the reserved amount (or records a cash replacement from the drawer) — both move
 * money, so both stay closed until the day starts.
 */
export default function PendingRefundsPanel({ pending = [], sessionId, onConfirmed, onRejected, readOnly = false }) {
  const t = useOptionalT();
  const methodLabel = (method) =>
    METHOD_LABEL[method] ? t(`cashier.returns.method.${method}`, METHOD_LABEL[method]) : method;
  const [references, setReferences] = useState({});
  const [busyId, setBusyId] = useState(null);
  const [done, setDone] = useState({});
  const [rejectingId, setRejectingId] = useState(null);
  const [rejectReason, setRejectReason] = useState("");
  const [replacementMethod, setReplacementMethod] = useState("");

  if (!pending.length) return null;

  const reference = (row) => String(references[row.refund_id] ?? "").trim();
  const remaining = pending.filter((row) => !done[row.refund_id]);

  async function confirm(row) {
    const value = reference(row);
    if (!value) return toast.error(t("cashier.returns.writeReference", "اكتب رقم مرجع الماكينة (RRN أو كود الموافقة) قبل التأكيد"));
    setBusyId(row.refund_id);
    try {
      const res = await posApi.confirmRefund(row.refund_id, value);
      setDone((prev) => ({ ...prev, [row.refund_id]: res }));
      toast.success(
        t("cashier.returns.confirmedToast", { amount: fmtMoney(res.amount), method: methodLabel(res.method), reference: res.external_reference, _fallback: "تم تأكيد رد {amount} على {method} بالمرجع {reference}" }),
        { duration: 10000 },
      );
      onConfirmed?.(res);
    } catch (e) {
      toast.error(e?.message || t("cashier.returns.confirmFailed", "تعذّر تأكيد الرد، أعد المحاولة أو راجع الماكينة"));
    } finally {
      setBusyId(null);
    }
  }

  /**
   * الماكينة رفضت العملية. لازم يتسجل السبب، وإلا المبلغ يفضل محجوز للأبد ومش ممكن يترد بطريقة تانية.
   * ولو الكاشير رد نقديًا بدلًا منها، بنسجّل رد جديد على النقدي — مش بنعدّل القديم.
   */
  async function reject(row) {
    const reason = rejectReason.trim();
    if (!reason) return toast.error(t("cashier.returns.writeRejectReason", "اكتب سبب رفض الماكينة قبل التسجيل"));
    setBusyId(row.refund_id);
    try {
      if (replacementMethod === "cash" && !sessionId) {
        return toast.error(t("cashier.returns.openShiftCash", "افتح الوردية أولاً ليُسجَّل الرد النقدي على الدرج"));
      }
      const res = await posApi.rejectRefund(row.refund_id, {
        reason,
        replacement_method: replacementMethod || undefined,
        session_id: replacementMethod === "cash" ? sessionId : undefined,
      });
      setDone((prev) => ({ ...prev, [row.refund_id]: res }));
      toast.success(
        res?.replacement
          ? t("cashier.returns.rejectedWithReplacement", { amount: fmtMoney(res.replacement.amount), method: methodLabel(res.replacement.method), _fallback: "تم تسجيل رفض العملية، ورُدّ {amount} على {method}" })
          : t("cashier.returns.rejectedReleased", "سُجّل رفض العملية، وتحرر المبلغ ولم يبق محجوزاً"),
        { duration: 10000 },
      );
      setRejectingId(null);
      setRejectReason("");
      setReplacementMethod("");
      onRejected?.(res);
    } catch (e) {
      toast.error(e?.message || t("cashier.returns.rejectFailed", "تعذّر تسجيل رفض العملية"));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div
      className="shrink-0 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2"
      data-testid="pending-refunds"
    >
      <p className="text-[12px] font-bold text-amber-900">
        {t("cashier.returns.pendingTitle", "رد مطلوب على الماكينة: اعكس المبلغ على جهاز الدفع واكتب رقم المرجع هنا")}
      </p>
      {readOnly ? (
        <p className="mt-0.5 text-[11px] font-semibold text-amber-800" role="status">
          {t("cashier.returns.pendingReadOnly", "عرض فقط — تأكيد أو رفض الردود المعلقة يحتاج وردية مفتوحة. افتح اليوم أولاً.")}
        </p>
      ) : null}
      <ul className="mt-1 flex flex-col gap-1">
        {remaining.map((row) => (
          <li key={row.refund_id} className="flex flex-wrap items-center gap-3 text-[12px]">
            <span className="font-semibold text-foreground">
              {methodLabel(row.method)}: {fmtMoney(row.amount)}
            </span>
            {row.receipt_number || row.order_number ? (
              <span className="num text-[11px] text-muted-foreground">{t("cashier.returns.invoiceOf", { number: row.receipt_number || row.order_number, _fallback: "فاتورة {number}" })}</span>
            ) : null}
            <input
              value={references[row.refund_id] ?? ""}
              onChange={(e) => setReferences((prev) => ({ ...prev, [row.refund_id]: e.target.value }))}
              placeholder={t("cashier.returns.referencePlaceholder", "رقم المرجع (RRN)")}
              aria-label={t("cashier.returns.referenceOf", { method: methodLabel(row.method), _fallback: "رقم مرجع {method}" })}
              className="h-7 w-40 rounded-md border border-border bg-background px-2 text-[12px]"
            />
            <button
              type="button"
              onClick={() => confirm(row)}
              disabled={!reference(row) || busyId === row.refund_id || readOnly}
              title={readOnly ? t("cashier.returns.openDayConfirm", "افتح اليوم أولاً لتأكيد الرد") : undefined}
              className="h-7 rounded-md bg-[#A94C08] px-3 text-[12px] font-bold text-white disabled:opacity-50"
            >
              {busyId === row.refund_id ? t("cashier.returns.confirming", "جارٍ التأكيد…") : t("cashier.returns.confirmRefund", "تأكيد الرد")}
            </button>
            <button
              type="button"
              onClick={() => setRejectingId(rejectingId === row.refund_id ? null : row.refund_id)}
              disabled={readOnly}
              title={readOnly ? t("cashier.returns.openDayReject", "افتح اليوم أولاً لتسجيل الرفض") : undefined}
              className="h-7 rounded-md border border-red-300 px-3 text-[12px] font-bold text-red-700 disabled:opacity-50"
            >
              {t("cashier.returns.terminalRejected", "الماكينة رفضت")}
            </button>
            {rejectingId === row.refund_id ? (
              <span className="flex flex-wrap items-center gap-3">
                <input
                  value={rejectReason}
                  onChange={(e) => setRejectReason(e.target.value)}
                  placeholder={t("cashier.returns.rejectReasonPlaceholder", "سبب الرفض")}
                  aria-label={t("cashier.returns.rejectReasonLabel", "سبب رفض الماكينة")}
                  className="h-7 w-48 rounded-md border border-border bg-background px-2 text-[12px]"
                />
                <select
                  value={replacementMethod}
                  onChange={(e) => setReplacementMethod(e.target.value)}
                  aria-label={t("cashier.returns.alternativeMethod", "وسيلة بديلة")}
                  className="h-7 rounded-md border border-border bg-background px-2 text-[12px]"
                >
                  <option value="">{t("cashier.returns.noAlternative", "بدون رد بديل")}</option>
                  <option value="cash">{t("cashier.returns.cashAlternative", "رد نقدي من الدرج")}</option>
                </select>
                <button
                  type="button"
                  onClick={() => reject(row)}
                  disabled={busyId === row.refund_id || readOnly}
                  title={readOnly ? t("cashier.returns.openDayReject", "افتح اليوم أولاً لتسجيل الرفض") : undefined}
                  className="h-7 rounded-md bg-red-600 px-3 text-[12px] font-bold text-white disabled:opacity-50"
                >
                  {t("cashier.returns.recordRejection", "تسجيل الرفض")}
                </button>
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      {remaining.length === 0 ? (
        <p className="text-[12px] font-semibold text-emerald-700">{t("cashier.returns.allConfirmed", "تم تأكيد كل الردود على الماكينة")}</p>
      ) : null}
    </div>
  );
}
