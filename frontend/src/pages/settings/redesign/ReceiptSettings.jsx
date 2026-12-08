/**
 * ReceiptSettings — /settings/receipt: what appears on the receipt, and tax.
 *
 * The ONLY explicit-save screen in the shop group (research §4.5): edits are
 * staged locally, the live preview updates as the owner types, and nothing is
 * written until "حفظ التغييرات" — with "تجاهل" restoring the last saved
 * values. One bulk POST carries every changed key.
 *
 * Keys (all real, all read by the receipt builder or the till):
 * - print.header_text / print.footer_text / print.copies / print.show_logo /
 *   print.paper_width / print.invoice_prefix / print.show_tax_detail
 * - einvoice.prices_include_vat (default ON)
 * - catalog.default_tax_rate — the default rate for NEW products; the
 *   receipt's live rate is resolved from the country tax table, so the preview
 *   uses the selected rate for its maths and the accountant caveat is shown.
 * - pos.payment_methods (cash/card/wallet; empty = fall back to the till
 *   profile's methods) and pos.allow_sale_on_account.
 *
 * Shop name/phone are NOT edited here: business.trade_name and business.phone
 * have one home, the shop page — the receipt shows them as read-only
 * drill-in rows. The einvoice divergence strip stays on EtaIdentityPanel
 * (W3's Advanced einvoice page) until the registry↔profile mirror lands.
 */
import React from "react";
import { api } from "@/lib/api";
import { useOptionalAuth } from "@/lib/AuthContext";
import { activeTenantId } from "@/lib/activeTenant";
import {
  PAYMENT_METHODS,
  currencyLabel,
  formatTaxAmount,
  receiptTax,
  useBulkSettings,
} from "./redesignSettings";
import {
  DenseGroup,
  DrillRow,
  RedesignPage,
  RowSelect,
  RowText,
  RowToggle,
  SavedLine,
} from "./RedesignRows";

const RECEIPT_KEYS = [
  "business.trade_name",
  "business.phone",
  "print.header_text",
  "print.footer_text",
  "print.copies",
  "print.show_logo",
  "print.show_tax_detail",
  "print.paper_width",
  "print.invoice_prefix",
  "einvoice.prices_include_vat",
  "catalog.default_tax_rate",
  "pos.payment_methods",
  "pos.allow_sale_on_account",
];

const RECEIPT_DEFAULTS = {
  "business.trade_name": "",
  "business.phone": "",
  "print.header_text": "",
  "print.footer_text": "",
  "print.copies": 1,
  "print.show_logo": false,
  "print.show_tax_detail": true,
  "print.paper_width": "80mm",
  "print.invoice_prefix": "POS",
  "einvoice.prices_include_vat": true,
  "catalog.default_tax_rate": 0,
  "pos.payment_methods": [],
  "pos.allow_sale_on_account": false,
};

/** The receipt example the preview prints: two lines, 450 + 250 = 700. */
const EXAMPLE_LINES = [
  { name: "فستان سهرة — مقاس M", price: 450 },
  { name: "بلوزة قطن — مقاس L", price: 250 },
];

function ReceiptPreview({ values, currency }) {
  const rate = Number(values["catalog.default_tax_rate"]) || 0;
  const inclusive = Boolean(values["einvoice.prices_include_vat"]);
  const showTax = Boolean(values["print.show_tax_detail"]);
  const tax = receiptTax({ total: 700, rate, inclusive });
  const methods = Array.isArray(values["pos.payment_methods"]) ? values["pos.payment_methods"] : [];
  const methodLabels = methods
    .map((m) => PAYMENT_METHODS.find((p) => p.value === m)?.label || m)
    .join(" / ");
  const cur = currencyLabel(currency);
  return (
    <div className="mx-auto max-w-[300px] rounded-md border border-border bg-white px-4 py-4 text-[13px] text-neutral-800 shadow-sm">
      <p className="text-center text-[16px] font-bold">{values["business.trade_name"] || "—"}</p>
      <p className="text-center text-[12px] text-neutral-500" dir="ltr">
        {values["business.phone"] || ""}
      </p>
      <div className="my-2 border-t border-dashed border-neutral-300" />
      <table className="w-full">
        <tbody>
          {EXAMPLE_LINES.map((l) => (
            <tr key={l.name}>
              <td>{l.name}</td>
              <td className="whitespace-nowrap text-left tabular-nums">
                {l.price} {cur}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="my-2 border-t border-dashed border-neutral-300" />
      <table className="w-full">
        <tbody>
          <tr className="text-[14.5px] font-bold">
            <td>الإجمالي</td>
            <td className="whitespace-nowrap text-left tabular-nums">
              {formatTaxAmount(tax.total)} {cur}
            </td>
          </tr>
          {showTax ? (
            <tr className="text-[12px] text-neutral-600">
              <td colSpan={2}>
                {rate === 0
                  ? "غير شامل ضريبة (غير مسجل ضريبياً)"
                  : inclusive
                    ? `شامل ضريبة ${rate}%: ${formatTaxAmount(tax.tax)} ${cur}`
                    : `ضريبة ${rate}%: ${formatTaxAmount(tax.tax)} ${cur}`}
              </td>
            </tr>
          ) : null}
          <tr className="text-[12px] text-neutral-600">
            <td colSpan={2}>الدفع: {methodLabels || "—"}</td>
          </tr>
        </tbody>
      </table>
      <div className="my-2 border-t border-dashed border-neutral-300" />
      <p className="text-center text-[12px] text-neutral-600">{values["print.footer_text"] || ""}</p>
    </div>
  );
}

export function ReceiptSettings() {
  const s = useBulkSettings(RECEIPT_KEYS, RECEIPT_DEFAULTS);
  const { user } = useOptionalAuth() || {};
  const tenantId = activeTenantId(user);
  const [currency, setCurrency] = React.useState("EGP");
  const [saving, setSaving] = React.useState(false);

  // The preview's currency symbol comes from the tenant's stored currency;
  // the shop page owns changing it, so this read is best-effort (EGP stays
  // the fallback when the read fails).
  React.useEffect(() => {
    if (!tenantId) return undefined;
    let alive = true;
    api(`/tenants/${tenantId}/currency`)
      .then((res) => {
        if (alive && res?.currency) setCurrency(res.currency);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [tenantId]);

  if (s.loading) {
    return (
      <RedesignPage title="الفاتورة والضريبة" sub="إيه اللي يظهر في الفاتورة، والضريبة بتتحسب إزاي. جرّب التغيير وهتشوف الفاتورة بتتحدث قدامك — وبعدين احفظ.">
        <p className="py-6 text-[13px] text-muted-foreground">جارٍ التحميل…</p>
      </RedesignPage>
    );
  }

  const methods = Array.isArray(s.values["pos.payment_methods"]) ? s.values["pos.payment_methods"] : [];
  const toggleMethod = (value) => {
    const next = methods.includes(value) ? methods.filter((m) => m !== value) : [...methods, value];
    s.setValue("pos.payment_methods", next);
  };
  const twoCopies = Number(s.values["print.copies"]) >= 2;

  const changed = {};
  for (const key of RECEIPT_KEYS) {
    if (JSON.stringify(s.values[key]) !== JSON.stringify(s.original[key])) changed[key] = s.values[key];
  }
  const dirtyCount = Object.keys(changed).length;

  async function save() {
    if (dirtyCount === 0 || saving) return;
    setSaving(true);
    const ok = await s.saveKeys(changed);
    setSaving(false);
    if (ok) {
      // saveKeys already reports "✓ تم الحفظ" through s.saved.
    }
  }

  return (
    <RedesignPage
      columns={false}
      title="الفاتورة والضريبة"
      sub="إيه اللي يظهر في الفاتورة، والضريبة بتتحسب إزاي. جرّب التغيير وهتشوف الفاتورة بتتحدث قدامك — وبعدين احفظ."
    >
      <SavedLine saved={s.saved} error={s.error} />

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div>
          <div className="rs-receipt-groups">
          <DenseGroup title="ماذا يظهر في الفاتورة؟">
            <DrillRow
              label="اسم المحل في الفاتورة"
              helper="بيتعدّل من صفحة المحل."
              value={s.values["business.trade_name"] || "—"}
              to="/settings/shop"
            />
            <DrillRow
              label="رقم التليفون في الفاتورة"
              helper="بيتعدّل من صفحة المحل."
              value={s.values["business.phone"] || "—"}
              to="/settings/shop"
            />
            <RowText
              label="سطر أعلى الفاتورة"
              controlId="receipt-header"
              value={s.values["print.header_text"]}
              onChange={(v) => s.setValue("print.header_text", v)}
            />
            <RowText
              label="رسالة أسفل الفاتورة"
              controlId="receipt-footer"
              value={s.values["print.footer_text"]}
              onChange={(v) => s.setValue("print.footer_text", v)}
            />
            <RowToggle
              label="إظهار الشعار في الفاتورة"
              controlId="receipt-logo"
              checked={Boolean(s.values["print.show_logo"])}
              onChange={(v) => s.setValue("print.show_logo", v)}
            />
            <RowToggle
              label="طباعة نسختين من كل فاتورة"
              helper="نسخة للعميل ونسخة للمحل."
              controlId="receipt-copies"
              checked={twoCopies}
              onChange={(v) => s.setValue("print.copies", v ? 2 : 1)}
            />
            <RowText
              label="بادئة رقم الفاتورة"
              controlId="receipt-prefix"
              dir="ltr"
              value={s.values["print.invoice_prefix"]}
              onChange={(v) => s.setValue("print.invoice_prefix", v)}
            />
            <RowSelect
              label="عرض الورق"
              controlId="receipt-paper"
              value={s.values["print.paper_width"]}
              onChange={(v) => s.setValue("print.paper_width", v)}
              options={[
                { value: "58mm", label: "58 مم" },
                { value: "80mm", label: "80 مم" },
                { value: "a4", label: "A4" },
              ]}
            />
          </DenseGroup>

          <DenseGroup title="الضريبة في الفاتورة">
            <RowToggle
              label="السعر المعروض شامل الضريبة؟"
              helper="الأفضل «نعم» — السعر اللي العميل شايفه هو اللي هيدفعه، وهنظهر مبلغ الضريبة في الفاتورة تلقائياً."
              controlId="receipt-tax-inclusive"
              checked={Boolean(s.values["einvoice.prices_include_vat"])}
              onChange={(v) => s.setValue("einvoice.prices_include_vat", v)}
            />
            <RowSelect
              label="نسبة الضريبة"
              helper="مصر 14% والسعودية 15% (حتى أكتوبر 2026). تأكد من النسبة مع محاسبك — دي مش استشارة ضريبية."
              controlId="receipt-tax-rate"
              value={String(Number(s.values["catalog.default_tax_rate"]) || 0)}
              onChange={(v) => s.setValue("catalog.default_tax_rate", Number(v))}
              options={[
                { value: "14", label: "14% — مصر" },
                { value: "15", label: "15% — السعودية" },
                { value: "0", label: "0% — غير مسجل ضريبياً" },
              ]}
            />
            <RowToggle
              label="إظهار مبلغ الضريبة في الفاتورة"
              controlId="receipt-show-tax"
              checked={Boolean(s.values["print.show_tax_detail"])}
              onChange={(v) => s.setValue("print.show_tax_detail", v)}
            />
          </DenseGroup>

          <DenseGroup title="طرق الدفع اللي بتقبلها" id="receipt-payments">
            {PAYMENT_METHODS.map((m) => (
              <RowToggle
                key={m.value}
                label={m.label}
                helper={
                  m.value === "wallet" ? "فودافون كاش / أورانج كاش / إنستاباي." : undefined
                }
                controlId={`receipt-pay-${m.value}`}
                checked={methods.includes(m.value)}
                onChange={() => toggleMethod(m.value)}
              />
            ))}
            <p className="px-4 py-2 text-[12.5px] text-muted-foreground">
              لو مفيش ولا طريقة متعلمة، الكاشير بيرجع لوسائل ملف الكاشير نفسه.
            </p>
            <RowToggle
              label="البيع بالآجل على حساب العميل"
              helper="يحتاج تحديد العميل صراحةً."
              controlId="receipt-sale-on-account"
              checked={Boolean(s.values["pos.allow_sale_on_account"])}
              onChange={(v) => s.setValue("pos.allow_sale_on_account", v)}
            />
          </DenseGroup>

          </div>
          {dirtyCount > 0 ? (
            <div className="sticky bottom-3 flex items-center gap-2 rounded-xl bg-neutral-900 px-4 py-2.5 text-white shadow-lg">
              <span className="text-[13.5px] font-semibold">عندك تغييرات في الفاتورة والضريبة لم تُحفظ.</span>
              <span className="flex-1" />
              <button
                type="button"
                onClick={() => s.reset()}
                className="h-9 rounded-lg border border-white/40 px-3 text-[13px] font-semibold"
              >
                تجاهل
              </button>
              <button
                type="button"
                onClick={() => void save()}
                disabled={saving}
                className="h-9 rounded-lg bg-emerald-600 px-4 text-[13px] font-semibold text-white disabled:opacity-40"
              >
                حفظ التغييرات
              </button>
            </div>
          ) : null}
        </div>

        <div className="lg:sticky lg:top-[124px]">
          <p className="mb-2 text-[13px] font-semibold text-muted-foreground">معاينة حية — الفاتورة هتتطبع كده</p>
          <ReceiptPreview values={s.values} currency={currency} />
        </div>
      </div>
    </RedesignPage>
  );
}

export default ReceiptSettings;
