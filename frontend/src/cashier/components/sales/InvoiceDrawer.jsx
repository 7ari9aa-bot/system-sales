import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { X } from "lucide-react";
import LogBadge from "./LogBadge";
import { etaLabel } from "@/cashier/api/salesLog";
import { useInvoice } from "@/cashier/api/usePosSale";
import { fmtDateTime, fmtInt, fmtMoney } from "@/cashier/lib/format";

export const STATUS_META = {
  paid: { label: "مدفوعة", tone: "success" },
  partial: { label: "متبقي مبلغ", tone: "warning" },
  partial_return: { label: "مرتجع جزئي", tone: "warning" },
  returned: { label: "مرتجعة بالكامل", tone: "neutral" },
  cancelled: { label: "ملغاة — خارج المبيعات", tone: "danger" },
};

const BTN =
  "inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--ds-line-strong)] bg-white px-3 text-[14px] font-semibold text-[var(--ds-ink)] hover:bg-[var(--ds-surface-subtle)] disabled:cursor-not-allowed disabled:opacity-50";
const BTN_PRIMARY =
  "inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--ds-ink)] bg-[var(--ds-ink)] px-3 text-[14px] font-semibold !text-white disabled:cursor-not-allowed disabled:opacity-50";
const BTN_DANGER =
  "inline-flex h-9 items-center gap-2 rounded-lg border border-[var(--ds-danger)] bg-white px-3 text-[14px] font-semibold text-[var(--ds-danger)] disabled:cursor-not-allowed disabled:opacity-50";

function Kv({ label, children, total = false }) {
  return (
    <div className={`flex items-baseline justify-between gap-3 py-0.5 ${total ? "mt-2 border-t border-[var(--ds-line)] pt-2 font-bold" : ""}`}>
      <span className="text-[var(--ds-ink-muted)]">{label}</span>
      <span className="num text-end">{children}</span>
    </div>
  );
}

function Section({ title, children }) {
  return (
    <section>
      <h3 className="mb-2 text-[14px] font-semibold leading-5">{title}</h3>
      {children}
    </section>
  );
}

/**
 * Invoice detail drawer (mock §3): customer, pieces, money split per tender,
 * ETA state, real timeline, and the money actions. Data is the server's
 * receipt detail; the row only seeds the header while it loads.
 */
export default function InvoiceDrawer({
  row,
  shiftNumber,
  onClose,
  onPrint,
  onGift,
  onWhatsApp,
  onEmail,
  onCollect,
  onAdjust,
  onVoid,
  onReturn,
  voidUnavailableReason = null,
}) {
  const invoiceQuery = useInvoice(row?.id, row?.sessionId ?? "", { cashier: row?.cashier ?? "" });
  const invoice = invoiceQuery.data;
  const [dialog, setDialog] = useState(null);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") {
        if (dialog) setDialog(null);
        else onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dialog, onClose]);

  if (!row) return null;
  const meta = STATUS_META[row.status] ?? { label: row.status, tone: "neutral" };
  const eta = etaLabel({
    status: row.status,
    etaStatus: invoice?.etaStatus ?? row.etaStatus,
    etaReturnStatus: invoice?.etaReturnStatus ?? row.etaReturnStatus,
  });
  const returns = invoice?.returns ?? [];
  const cancelled = row.status === "cancelled";

  const timeline = [
    {
      when: row.date,
      what: `اتعملت الفاتورة${row.paymentLabel ? ` واتدفعت (${row.paymentLabel})` : ""}`,
      who: [row.cashier, shiftNumber ? `وردية ${shiftNumber}` : ""].filter(Boolean).join(" · "),
    },
    ...(eta
      ? [{ when: row.date, what: `الإيصال الإلكتروني: ${eta}`, who: "النظام تلقائيًا" }]
      : []),
    ...returns.map((r) => ({
      when: r.date,
      what: `مرتجع ${r.number} وردّ ${fmtMoney(r.amount)} لطريقة الدفع الأصلية`,
      who: r.cashier ?? "",
    })),
    ...(cancelled
      ? [
          {
            when: row.date,
            what: `أُلغيت الفاتورة${row.voidReceiptNumber || invoice?.voidReceiptNumber ? ` — مستند إلغاء ${row.voidReceiptNumber ?? invoice.voidReceiptNumber}` : ""}`,
            who: "بموافقة مدير (PIN)",
          },
        ]
      : []),
  ];

  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true" aria-label={`تفاصيل الفاتورة ${row.number}`}>
      <button type="button" aria-label="إغلاق التفاصيل" className="absolute inset-0 bg-[var(--ds-overlay)]" onClick={onClose} />
      <aside className="absolute inset-y-0 end-0 flex w-[min(560px,94vw)] flex-col bg-white shadow-[0_0_40px_rgba(20,35,40,0.18)]">
        <div className="flex items-start gap-3 border-b border-[var(--ds-line)] px-5 py-4">
          <div className="min-w-0 flex-1">
            <h2 className="flex flex-wrap items-center gap-2 text-[16px] font-semibold leading-6">
              فاتورة <bdi className="num">{row.number}</bdi>
              <LogBadge label={meta.label} tone={meta.tone} />
              {row.isExchange ? <LogBadge label="استبدال" tone="accent" /> : null}
            </h2>
            <p className="mt-0.5 text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
              {fmtDateTime(row.date)}
              {row.cashier ? ` · ${row.cashier}` : ""}
              {shiftNumber ? ` · وردية ${shiftNumber}` : ""} · بيع كاشير فوري (مش طلب توصيل)
            </p>
          </div>
          <button type="button" onClick={onClose} aria-label="إغلاق" className={`${BTN} w-9 justify-center px-0`}>
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="scroll-slim flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-5 py-4 text-[14px] leading-[22px]">
          <Section title="العميل">
            <Kv label="الاسم">{row.customerName}</Kv>
            {row.customerPhone ? (
              <Kv label="الموبايل">
                <bdi dir="ltr">{row.customerPhone}</bdi>
              </Kv>
            ) : null}
            {row.customerId ? (
              <Kv label="ملف العميل وحسابه">
                <Link to={`/customers?customer=${encodeURIComponent(row.customerId)}`} className="font-semibold text-[var(--ds-action)]">
                  فتح الملف في العملاء
                </Link>
              </Kv>
            ) : (
              <Kv label="بدون حساب">عميل نقدي — مفيش ملف يتربط</Kv>
            )}
          </Section>

          <Section title="القطع">
            {invoiceQuery.isLoading ? (
              <p role="status" className="text-[var(--ds-ink-muted)]">جارٍ تحميل تفاصيل الفاتورة…</p>
            ) : invoiceQuery.isError ? (
              <p role="alert" className="text-[var(--ds-danger)]">
                تعذّر تحميل تفاصيل الفاتورة.{" "}
                <button type="button" className="font-semibold underline" onClick={() => invoiceQuery.refetch()}>
                  إعادة المحاولة
                </button>
              </p>
            ) : (
              (invoice?.items ?? []).map((item, i) => (
                <div key={i} className="flex gap-3 border-b border-[var(--ds-line)] py-2 last:border-b-0">
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-semibold">{item.name}</div>
                    <span className="num block text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
                      {item.code ? `SKU ${item.code} · ` : ""}
                      {fmtInt(item.qty)} × {fmtMoney(item.price)}
                      {item.returnedQty > 0 ? ` · رجع منها ${fmtInt(item.returnedQty)}` : ""}
                    </span>
                  </div>
                  <b className="num">{fmtMoney(item.total)}</b>
                </div>
              ))
            )}
            {invoice?.exchangeReceiptNumber ? (
              <p className="mt-2 text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
                طرف استبدال مرتبط بمستند المرتجع <bdi className="num">{invoice.exchangeReceiptNumber}</bdi>
              </p>
            ) : null}
          </Section>

          <Section title="الفلوس">
            <Kv label="الإجمالي قبل المرتجعات (بعد الخصم)">{fmtMoney(row.total)}</Kv>
            {invoice && (invoice.taxIncluded > 0 || invoice.taxTotal > 0) ? (
              <Kv label={invoice.taxIncluded > 0 ? "منه ضريبة قيمة مضافة" : "ضريبة قيمة مضافة مضافة"}>
                {fmtMoney(invoice.taxIncluded > 0 ? invoice.taxIncluded : invoice.taxTotal)}
              </Kv>
            ) : null}
            {(invoice?.payments ?? row.payments ?? []).map((pay, i) => (
              <Kv key={i} label={`الدفع — ${pay.label}${pay.referenceLast4 ? ` ••${pay.referenceLast4}` : ""}`}>
                {fmtMoney(pay.amount)}
              </Kv>
            ))}
            {row.returnedTotal > 0 ? <Kv label="المرتجع">{fmtMoney(row.returnedTotal)}</Kv> : null}
            {row.remaining > 0 ? (
              <Kv label="المتبقي على العميل">
                <b>{fmtMoney(row.remaining)}</b>
              </Kv>
            ) : null}
            <Kv label="الصافي بعد المرتجعات" total>
              {fmtMoney(cancelled ? 0 : row.netTotal)}
            </Kv>
          </Section>

          <Section title="الإيصال الإلكتروني (مصلحة الضرائب)">
            <Kv label="الحالة">{eta || "لا إيصال إلكتروني مسجل لهذه الفاتورة"}</Kv>
            {cancelled ? (
              <p className="text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
                الإلغاء لا يمسح إيصالًا أُرسل للمصلحة؛ النظام يصدر إيصال مرتجع مرتبطًا بالأصلي تلقائيًا ويتابعه حتى الاعتماد.
              </p>
            ) : null}
          </Section>

          <Section title="سجل الفاتورة">
            <div className="flex flex-col">
              {timeline.map((ev, i) => (
                <div key={i} className="flex gap-3 border-b border-[var(--ds-line)] py-2 last:border-b-0">
                  <span className="num whitespace-nowrap text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">
                    {fmtDateTime(ev.when)}
                  </span>
                  <div className="min-w-0 flex-1">
                    {ev.what}
                    {ev.who ? <div className="text-[12px] leading-[18px] text-[var(--ds-ink-muted)]">{ev.who}</div> : null}
                  </div>
                </div>
              ))}
            </div>
          </Section>
        </div>

        <div className="flex flex-wrap gap-2 border-t border-[var(--ds-line)] px-5 py-3">
          <button type="button" className={BTN_PRIMARY} onClick={() => onPrint(row)}>
            طباعة الإيصال
          </button>
          <button type="button" className={BTN} onClick={() => setDialog("gift")}>
            إيصال هدية بلا سعر
          </button>
          <button type="button" className={BTN} onClick={() => setDialog("whatsapp")}>
            إرسال واتساب
          </button>
          <button type="button" className={BTN} onClick={() => setDialog("email")}>
            إرسال بريد
          </button>
          {!cancelled && row.remaining > 0 ? (
            <button type="button" className={BTN} onClick={() => setDialog("collect")}>
              تحصيل المتبقي {fmtMoney(row.remaining)}
            </button>
          ) : null}
          {!cancelled ? (
            <>
              <button type="button" className={BTN} onClick={() => onReturn(row)}>
                مرتجع / استبدال
              </button>
              <button type="button" className={BTN} onClick={() => setDialog("adjust")}>
                تعديل سعر / رد جزئي
              </button>
              <button
                type="button"
                className={BTN_DANGER}
                disabled={row.returnedQty > 0 || Boolean(voidUnavailableReason)}
                title={row.returnedQty > 0 ? "جزء من الفاتورة رجع قبل كده — كمّلها مرتجع مش إلغاء" : voidUnavailableReason ?? undefined}
                onClick={() => onVoid(row)}
              >
                إلغاء الفاتورة
              </button>
            </>
          ) : null}
        </div>

        {dialog ? (
          <DrawerDialog
            kind={dialog}
            row={row}
            invoice={invoice}
            onClose={() => setDialog(null)}
            onGift={onGift}
            onWhatsApp={onWhatsApp}
            onEmail={onEmail}
            onCollect={onCollect}
            onAdjust={onAdjust}
          />
        ) : null}
      </aside>
    </div>
  );
}

const FIELD =
  "mt-1 h-9 w-full rounded-lg border border-[var(--ds-line-strong)] bg-white px-3 text-[14px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ds-focus)]";
const LABEL = "block text-[12px] font-semibold leading-[18px] text-[var(--ds-ink-muted)]";

function DrawerDialog({ kind, row, invoice, onClose, onGift, onWhatsApp, onEmail, onCollect, onAdjust }) {
  const [amount, setAmount] = useState(kind === "collect" ? String(row.remaining) : "");
  const [method, setMethod] = useState("cash");
  const [reason, setReason] = useState("عيب مصنعي والعميل احتفظ بالقطعة");
  const [phone, setPhone] = useState(row.customerPhone ?? "");
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState(
    `أهلًا بيك، فاتورتك ${row.number} بصافي ${row.netTotal} ج.م. الإيصال مرفق، والاستبدال خلال 14 يومًا بالإيصال.`,
  );
  const [busy, setBusy] = useState(false);

  async function run(fn) {
    setBusy(true);
    try {
      await fn();
      onClose();
    } finally {
      setBusy(false);
    }
  }

  const titles = {
    gift: `إيصال هدية — ${row.number}`,
    whatsapp: "إرسال الإيصال واتساب",
    email: "إرسال الإيصال بالبريد",
    collect: `تحصيل المتبقي — ${row.number}`,
    adjust: "تعديل سعر / رد جزئي بلا مرتجع بضاعة",
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ds-overlay)]" role="dialog" aria-modal="true" aria-label={titles[kind]}>
      <div className="flex max-h-[90vh] w-[min(520px,94vw)] flex-col gap-3 overflow-y-auto rounded-xl bg-white p-5 text-[14px] leading-[22px] shadow-[0_0_40px_rgba(20,35,40,0.18)]">
        <h2 className="text-[16px] font-semibold leading-6">{titles[kind]}</h2>

        {kind === "gift" ? (
          <>
            <p className="text-[var(--ds-ink-muted)]">
              إثبات شراء بلا أي سعر، عليه رقم الفاتورة عشان المهدى إليه يقدر يستبدل المقاس من غير ما يشوف التمن.
            </p>
            <div className="rounded-lg border border-[var(--ds-line)] p-4 text-[12px] leading-[18px]">
              <div className="text-center font-semibold">إيصال هدية</div>
              {(invoice?.items ?? []).map((item, i) => (
                <Kv key={i} label={item.name}>
                  {fmtInt(item.qty)} قطعة
                </Kv>
              ))}
              <Kv label="الفاتورة الأصلية">{row.number}</Kv>
              <div className="num text-center">||||| {row.number} |||||</div>
              <div className="text-center">الاستبدال خلال 14 يومًا بالإيصال ده</div>
            </div>
          </>
        ) : null}

        {kind === "whatsapp" ? (
          <>
            <p className="text-[var(--ds-ink-muted)]">
              معاينة قبل الإرسال — <b>مفيش إرسال تلقائي أبدًا</b>. هيتفتح واتساب بالرسالة دي وانت اللي تبعت.
            </p>
            <label className={LABEL}>
              رقم الموبايل
              <input className={`${FIELD} num`} value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="01xxxxxxxxx" />
            </label>
            <label className={LABEL}>
              نص الرسالة
              <textarea className={`${FIELD} h-auto py-2`} rows={4} value={message} onChange={(e) => setMessage(e.target.value)} />
            </label>
          </>
        ) : null}

        {kind === "email" ? (
          <label className={LABEL}>
            البريد الإلكتروني
            <input className={FIELD} type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@example.com" />
          </label>
        ) : null}

        {kind === "collect" ? (
          <>
            <p className="text-[var(--ds-ink-muted)]">
              المتبقي على العميل {fmtMoney(row.remaining)}. التحصيل يدخل درج الوردية المفتوحة وينقص حساب العميل في نفس الحركة.
            </p>
            <label className={LABEL}>
              المبلغ المحصّل (ج.م)
              <input
                className={`${FIELD} num`}
                type="number"
                min="0"
                max={row.remaining}
                step="0.01"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
              />
            </label>
            <label className={LABEL}>
              طريقة الدفع
              <select className={FIELD} value={method} onChange={(e) => setMethod(e.target.value)}>
                <option value="cash">نقدي</option>
                <option value="card">بطاقة</option>
                <option value="wallet">محفظة</option>
                <option value="bank_transfer">تحويل / إنستاباي</option>
              </select>
            </label>
          </>
        ) : null}

        {kind === "adjust" ? (
          <>
            <p className="text-[var(--ds-ink-muted)]">
              لعيب في القطعة أو سعر اتسجل غلط والعميل هيحتفظ بالبضاعة. الرد يروح لطريقة الدفع الأصلية ويحتاج موافقة مدير، والمخزون لا يتحرك.
            </p>
            <label className={LABEL}>
              مبلغ الرد (ج.م)
              <input className={`${FIELD} num`} type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </label>
            <label className={LABEL}>
              السبب
              <select className={FIELD} value={reason} onChange={(e) => setReason(e.target.value)}>
                <option>عيب مصنعي والعميل احتفظ بالقطعة</option>
                <option>سعر اتسجل غلط</option>
                <option>خصم متفق عليه لم يُطبق</option>
              </select>
            </label>
          </>
        ) : null}

        <div className="mt-2 flex justify-end gap-2">
          <button type="button" className={BTN} onClick={onClose} disabled={busy}>
            إلغاء
          </button>
          {kind === "gift" ? (
            <button type="button" className={BTN_PRIMARY} disabled={busy} onClick={() => run(() => onGift(row, invoice))}>
              طباعة إيصال الهدية
            </button>
          ) : null}
          {kind === "whatsapp" ? (
            <button
              type="button"
              className={BTN_PRIMARY}
              disabled={busy || !phone.trim()}
              onClick={() => run(() => onWhatsApp(row, { phone: phone.trim(), message }))}
            >
              فتح واتساب للإرسال
            </button>
          ) : null}
          {kind === "email" ? (
            <button type="button" className={BTN_PRIMARY} disabled={busy || !email.trim()} onClick={() => run(() => onEmail(row, email.trim()))}>
              إرسال
            </button>
          ) : null}
          {kind === "collect" ? (
            <button
              type="button"
              className={BTN_PRIMARY}
              disabled={busy || !(Number(amount) > 0) || Number(amount) > row.remaining}
              onClick={() => run(() => onCollect(row, { amount: Number(amount), method }))}
            >
              تسجيل التحصيل
            </button>
          ) : null}
          {kind === "adjust" ? (
            <button
              type="button"
              className={BTN_PRIMARY}
              disabled={busy || !(Number(amount) > 0)}
              onClick={() => run(() => onAdjust(row, { amount: Number(amount), reason }))}
            >
              تسجيل الرد
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
