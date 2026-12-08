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
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { api } from "@/lib/api";
import { useOptionalAuth } from "@/lib/AuthContext";
import { activeTenantId } from "@/lib/activeTenant";
import { brandNameOf } from "@/lib/accountDisplay";
import { formatPercent } from "@/lib/regional";
import {
  PAYMENT_METHODS,
  effectivePaymentMethods,
  formatReceiptMoney,
  receiptTax,
  useBulkSettings,
} from "./redesignSettings";
import { V2Layout } from "./V2Sections";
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
  "pos.take_payments",
  "pos.reference_required_methods",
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
  "pos.take_payments": true,
  "pos.reference_required_methods": [],
};

/** The receipt example the preview prints: two lines, 450 + 250 = 700. */
const EXAMPLE_LINES = [
  { name: "فستان سهرة — مقاس M", price: 450 },
  { name: "بلوزة قطن — مقاس L", price: 250 },
];

const PAPER_WIDTH_CLASS = {
  "58mm": "max-w-[240px]",
  "80mm": "max-w-[300px]",
  a4: "max-w-[300px]",
};
const PAPER_LABEL = { "58mm": "58 مم", "80mm": "80 مم", a4: "A4" };

/**
 * The live preview. EVERY control on the page is reflected here — header and
 * footer lines, logo, copies, invoice prefix, paper width, tax rate /
 * inclusive / show-detail, payment methods, sale on account — because a
 * preview that updates for some controls and not others teaches the owner
 * not to trust it (the header line used to be silently ignored). The
 * enumeration test in ReceiptSettings.test.jsx pins each control.
 */
function ReceiptPreview({ values, currency, shopName }) {
  const rate = Number(values["catalog.default_tax_rate"]) || 0;
  const inclusive = Boolean(values["einvoice.prices_include_vat"]);
  const showTax = Boolean(values["print.show_tax_detail"]);
  const tax = receiptTax({ total: 700, rate, inclusive });
  const methods = effectivePaymentMethods(values["pos.payment_methods"]);
  const methodLabels = methods
    .map((m) => PAYMENT_METHODS.find((p) => p.value === m)?.label || m)
    .join(" / ");
  const header = String(values["print.header_text"] || "").trim();
  const footer = String(values["print.footer_text"] || "").trim();
  const prefix = String(values["print.invoice_prefix"] || "").trim() || "POS";
  const paper = PAPER_WIDTH_CLASS[values["print.paper_width"]] ? values["print.paper_width"] : "80mm";
  const copies = Number(values["print.copies"]) >= 2 ? 2 : 1;
  return (
    <div>
      <div
        data-testid="receipt-preview"
        className={`mx-auto ${PAPER_WIDTH_CLASS[paper]} rounded-md border border-border bg-white px-4 py-4 text-[13px] text-neutral-800 shadow-sm`}
      >
        {/* No logo placeholder: there is no logo upload backend, so the
            preview must not fake one (audit §E). The note under the
            preview says so when the toggle is on. */}
        <p className="text-center text-[16px] font-bold">{shopName}</p>
        {values["business.phone"] ? (
          <p className="text-center text-[12px] text-neutral-500" dir="ltr">
            {values["business.phone"]}
          </p>
        ) : null}
        {header ? <p className="mt-1 text-center text-[12.5px] text-neutral-600">{header}</p> : null}
        <p className="mt-1 text-center text-[11.5px] text-neutral-400">
          فاتورة <bdi dir="ltr">{prefix}-0001</bdi>
        </p>
        <div className="my-2 border-t border-dashed border-neutral-300" />
        <table className="w-full">
          <tbody>
            {EXAMPLE_LINES.map((l) => (
              <tr key={l.name}>
                <td>{l.name}</td>
                <td className="whitespace-nowrap text-left tabular-nums">
                  <bdi>{formatReceiptMoney(l.price, currency)}</bdi>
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
                <bdi>{formatReceiptMoney(tax.total, currency)}</bdi>
              </td>
            </tr>
            {showTax ? (
              <tr className="text-[12px] text-neutral-600">
                <td colSpan={2}>
                  {rate === 0
                    ? "غير شامل ضريبة (غير مسجل ضريبياً)"
                    : inclusive
                      ? `شامل ضريبة ${formatPercent(rate)}: ${formatReceiptMoney(tax.tax, currency)}`
                      : `ضريبة ${formatPercent(rate)}: ${formatReceiptMoney(tax.tax, currency)}`}
                </td>
              </tr>
            ) : null}
            <tr className="text-[12px] text-neutral-600">
              <td colSpan={2}>
                {values["pos.take_payments"] === false
                  ? "البيع بيتسجّل من غير تحصيل عند الكاشير"
                  : `الدفع: ${methodLabels}`}
              </td>
            </tr>
            {Array.isArray(values["pos.reference_required_methods"]) &&
            values["pos.reference_required_methods"].length ? (
              <tr className="text-[12px] text-neutral-600">
                <td colSpan={2}>
                  {values["pos.reference_required_methods"]
                    .map((m) => PAYMENT_METHODS.find((p) => p.value === m)?.label || m)
                    .join(" / ")}{" "}
                  — الكاشير هيطلب رقم مرجعي
                </td>
              </tr>
            ) : null}
            {values["pos.allow_sale_on_account"] ? (
              <tr className="text-[12px] text-neutral-600">
                <td colSpan={2}>متاح البيع بالآجل على حساب العميل</td>
              </tr>
            ) : null}
          </tbody>
        </table>
        <div className="my-2 border-t border-dashed border-neutral-300" />
        {footer ? <p className="text-center text-[12px] text-neutral-600">{footer}</p> : null}
      </div>
      <p className="mt-2 text-center text-[12px] text-muted-foreground">
        ورق {PAPER_LABEL[paper]} · {copies === 2 ? "هتتطبع نسختين" : "نسخة واحدة"}
      </p>
      {values["print.show_logo"] ? (
        <p className="mt-1 text-center text-[12px] text-muted-foreground">
          الشعار مش هيظهر في الفاتورة لحد ما رفع الشعار يبقى متاح — المعاينة مش بترسم شعار وهمي.
        </p>
      ) : null}
    </div>
  );
}

export function ReceiptSettings() {
  const s = useBulkSettings(RECEIPT_KEYS, RECEIPT_DEFAULTS);
  const { user } = useOptionalAuth() || {};
  const tenantId = activeTenantId(user);
  const [currency, setCurrency] = React.useState("EGP");
  const [saving, setSaving] = React.useState(false);
  const [payNotice, setPayNotice] = React.useState("");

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
      <RedesignPage title="الفاتورة والضريبة" sub="إيه اللي يظهر في الفاتورة، والضريبة بتتحسب إزاي. جرّب التغيير وشوف المعاينة — وبعدين احفظ.">
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  // The shop's name on the receipt: the trade name when set, otherwise the
  // brand name the owner registered with — never «—» while a name exists.
  const shopName =
    String(s.values["business.trade_name"] || "").trim() || brandNameOf(user) || "اسم المحل";
  // Empty list = unconfigured: the till takes cash (see
  // effectivePaymentMethods), so the toggles start from that reality.
  const methods = effectivePaymentMethods(s.values["pos.payment_methods"]);
  const toggleMethod = (value) => {
    const next = methods.includes(value) ? methods.filter((m) => m !== value) : [...methods, value];
    if (next.length === 0) {
      setPayNotice("لازم طريقة دفع واحدة على الأقل تبقى شغالة عند الكاشير.");
      return;
    }
    setPayNotice("");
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
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title="الفاتورة والضريبة"
      sub="إيه اللي يظهر في الفاتورة، والضريبة بتتحسب إزاي. جرّب التغيير وشوف المعاينة — وبعدين احفظ."
    >
      <V2Layout sections={[
        { id: "receipt-content-section", label: "محتوى الفاتورة" },
        { id: "receipt-tax-section", label: "الضريبة" },
        { id: "receipt-payments", label: "طرق الدفع" },
      ]}>
      <SavedLine saved={s.saved} error={s.error} />

      <div data-testid="receipt-page-grid" className="grid items-start gap-5 pb-24 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="rs-receipt-groups">
          <DenseGroup title="ماذا يظهر في الفاتورة؟" desc="البيانات والنصوص اللي بتطبع على الفاتورة." id="receipt-content-section">
            <DrillRow
              label="اسم المحل في الفاتورة"
              helper="بيتعدّل من صفحة المحل."
              value={shopName}
              to="/settings/shop"
            />
            <DrillRow
              label="رقم التليفون في الفاتورة"
              helper="بيتعدّل من صفحة المحل."
              value={s.values["business.phone"] || "لسه ما اتكتبش"}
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
              helper="رفع الشعار لسه مش متاح — أول ما يبقى متاح هيظهر في المعاينة وفي الفاتورة."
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

          <DenseGroup title="الضريبة في الفاتورة" desc="إظهار الضريبة ونسبتها في الفاتورة." id="receipt-tax-section">
            <RowToggle
              label="السعر المعروض شامل الضريبة؟"
              helper="الأفضل «نعم» — السعر اللي العميل شايفه هو اللي هيدفعه، وهنظهر مبلغ الضريبة في الفاتورة تلقائياً."
              controlId="receipt-tax-inclusive"
              checked={Boolean(s.values["einvoice.prices_include_vat"])}
              onChange={(v) => s.setValue("einvoice.prices_include_vat", v)}
            />
            <RowSelect
              label="نسبة الضريبة"
              helper={`مصر ${formatPercent(14)} والسعودية ${formatPercent(15)} (حتى أكتوبر 2026). تأكد من النسبة مع محاسبك — دي مش استشارة ضريبية.`}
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

          <DenseGroup title="طرق الدفع اللي بتقبلها" desc="وسائل الدفع المتاحة عند الكاشير." id="receipt-payments">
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
              الكاش شغال افتراضياً. القائمة اللي تعلّم عليها هنا هي اللي الكاشير هيمشي عليها.
            </p>
            {payNotice ? (
              <p role="alert" className="px-4 pb-2 text-[12.5px] font-semibold text-destructive">
                {payNotice}
              </p>
            ) : null}
            <RowToggle
              label="تسجيل وسائل الدفع عند البيع"
              helper="لو مقفولة، البيع بيتسجّل من غير ما الكاشير يسأل العميل دفع إزاي."
              controlId="receipt-take-payments"
              checked={s.values["pos.take_payments"] !== false}
              onChange={(v) => s.setValue("pos.take_payments", v)}
            />
            {PAYMENT_METHODS.filter((m) => m.value !== "cash").map((m) => {
              const required = Array.isArray(s.values["pos.reference_required_methods"])
                ? s.values["pos.reference_required_methods"]
                : [];
              return (
                <RowToggle
                  key={`ref-${m.value}`}
                  label={`${m.value === "card" ? "الكارت" : "المحفظة"} يحتاج رقماً مرجعياً`}
                  helper="الكاشير بيكتب رقم العملية قبل ما يقفل الفاتورة."
                  controlId={`receipt-ref-${m.value}`}
                  checked={required.includes(m.value)}
                  onChange={(v) =>
                    s.setValue(
                      "pos.reference_required_methods",
                      v ? [...required, m.value] : required.filter((x) => x !== m.value),
                    )
                  }
                />
              );
            })}
            <RowToggle
              label="البيع بالآجل على حساب العميل"
              helper="يحتاج تحديد العميل صراحةً."
              controlId="receipt-sale-on-account"
              checked={Boolean(s.values["pos.allow_sale_on_account"])}
              onChange={(v) => s.setValue("pos.allow_sale_on_account", v)}
            />
          </DenseGroup>

          {dirtyCount > 0 ? (
            <div className="sticky bottom-3 flex flex-wrap items-center gap-2 rounded-xl bg-neutral-900 px-4 py-2.5 text-white shadow-lg">
              <span className="text-[13.5px] font-semibold">عندك تغييرات في الفاتورة والضريبة لم تُحفظ.</span>
              <span className="flex-1" />
              <button
                type="button"
                onClick={() => s.reset()}
                className="h-9 shrink-0 whitespace-nowrap rounded-lg border border-white/40 px-3 text-[13px] font-semibold"
              >
                تجاهل
              </button>
              <button
                type="button"
                onClick={() => void save()}
                disabled={saving}
                className="h-9 shrink-0 whitespace-nowrap rounded-lg bg-emerald-600 px-4 text-[13px] font-semibold text-white disabled:opacity-40"
              >
                حفظ التغييرات
              </button>
            </div>
          ) : null}
        </div>

        <div className="min-w-0 xl:sticky xl:top-6">
          <p className="mb-2 text-[13px] font-semibold text-muted-foreground">معاينة حية — الفاتورة هتتطبع كده</p>
          <ReceiptPreview values={s.values} currency={currency} shopName={shopName} />
        </div>
      </div>
      </V2Layout>
    </RedesignPage>
    </div>
  );
}

export default ReceiptSettings;
