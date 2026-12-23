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
import { useI18n, useT } from "@/lib/i18n";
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
import SettingsSubNav, { guardUnsavedNavigation, useLegacyHashRedirect } from "@/components/settings/redesign/SettingsSubNav";
import { SettingsButton } from "@/components/settings/ui";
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
  { nameKey: "rd.receipt.exampleDress", price: 450 },
  { nameKey: "rd.receipt.exampleBlouse", price: 250 },
];

const PAPER_WIDTH_CLASS = {
  "58mm": "max-w-[240px]",
  "80mm": "max-w-[300px]",
  a4: "max-w-[322px]",
};
const PAPER_LABEL_KEY = { "58mm": "rd.receipt.paper58", "80mm": "rd.receipt.paper80", a4: null };

/**
 * The live preview. EVERY control on the page is reflected here — header and
 * footer lines, logo, copies, invoice prefix, paper width, tax rate /
 * inclusive / show-detail, payment methods, sale on account — because a
 * preview that updates for some controls and not others teaches the owner
 * not to trust it (the header line used to be silently ignored). The
 * enumeration test in ReceiptSettings.test.jsx pins each control.
 */
function ReceiptPreview({ values, currency, shopName }) {
  const t = useT();
  const { lang } = useI18n();
  const rate = Number(values["catalog.default_tax_rate"]) || 0;
  const inclusive = Boolean(values["einvoice.prices_include_vat"]);
  const showTax = Boolean(values["print.show_tax_detail"]);
  const tax = receiptTax({ total: 700, rate, inclusive });
  const methods = effectivePaymentMethods(values["pos.payment_methods"]);
  const methodLabels = methods
    .map((m) => { const p = PAYMENT_METHODS.find((x) => x.value === m); return p ? t(p.labelKey, p.label) : m; })
    .join(" / ");
  const header = String(values["print.header_text"] || "").trim();
  const footer = String(values["print.footer_text"] || "").trim();
  const prefix = String(values["print.invoice_prefix"] || "").trim() || "POS";
  const paper = PAPER_WIDTH_CLASS[values["print.paper_width"]] ? values["print.paper_width"] : "80mm";
  const copies = Math.min(5, Math.max(1, Number(values["print.copies"]) || 1));
  return (
    <div>
      <div
        data-testid="receipt-preview"
        className={`rs-receipt-paper ${PAPER_WIDTH_CLASS[paper]}`}
      >
        {/* No logo placeholder: there is no logo upload backend, so the
            preview must not fake one (audit §E). The note under the
            preview says so when the toggle is on. */}
        <p className="text-center text-[16px] font-bold"><bdi>{shopName}</bdi></p>
        {values["business.phone"] ? (
          <p className="text-center text-[12px] tabular-nums opacity-60" dir="ltr">
            <bdi>{values["business.phone"]}</bdi>
          </p>
        ) : null}
        {header ? <p className="mt-1 text-center text-[12.5px] opacity-70"><bdi>{header}</bdi></p> : null}
        <p className="mt-1 text-center text-[11.5px] tabular-nums opacity-50">
          {t("rd.receipt.previewInvoiceNo", { number: `${prefix}-0001` })}
        </p>
        <div className="my-2 border-t border-dashed border-[color-mix(in_srgb,currentColor_25%,transparent)]" />
        <table className="w-full">
          <tbody>
            {EXAMPLE_LINES.map((l) => (
              <tr key={l.nameKey}>
                <td>{t(l.nameKey)}</td>
                <td className="whitespace-nowrap text-end tabular-nums">
                  <bdi>{formatReceiptMoney(l.price, currency, lang)}</bdi>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="my-2 border-t border-dashed border-[color-mix(in_srgb,currentColor_25%,transparent)]" />
        <table className="w-full">
          <tbody>
            <tr className="text-[14.5px] font-bold">
              <td>{t("rd.receipt.previewTotal")}</td>
              <td className="whitespace-nowrap text-end tabular-nums">
                <bdi>{formatReceiptMoney(tax.total, currency, lang)}</bdi>
              </td>
            </tr>
            {showTax ? (
              <tr className="text-[12px] tabular-nums opacity-70">
                <td colSpan={2}>
                  {rate === 0
                    ? t("rd.receipt.previewNoTax")
                    : inclusive
                      ? t("rd.receipt.previewTaxInclusive", { rate: formatPercent(rate), amount: formatReceiptMoney(tax.tax, currency, lang) })
                      : t("rd.receipt.previewTax", { rate: formatPercent(rate), amount: formatReceiptMoney(tax.tax, currency, lang) })}
                </td>
              </tr>
            ) : null}
            <tr className="text-[12px] tabular-nums opacity-70">
              <td colSpan={2}>
                {values["pos.take_payments"] === false
                  ? t("rd.receipt.previewRecordOnly")
                   : t("rd.receipt.previewPayment", { methods: methodLabels })}
              </td>
            </tr>
            {Array.isArray(values["pos.reference_required_methods"]) &&
            values["pos.reference_required_methods"].length ? (
              <tr className="text-[12px] tabular-nums opacity-70">
                <td colSpan={2}>
                  {t("rd.receipt.previewReference", {
                    methods: values["pos.reference_required_methods"]
                      .map((m) => { const p = PAYMENT_METHODS.find((x) => x.value === m); return p ? t(p.labelKey, p.label) : m; })
                      .join(" / "),
                  })}
                </td>
              </tr>
            ) : null}
            {values["pos.allow_sale_on_account"] ? (
              <tr className="text-[12px] tabular-nums opacity-70">
                <td colSpan={2}>{t("rd.receipt.previewOnAccount")}</td>
              </tr>
            ) : null}
          </tbody>
        </table>
        <div className="my-2 border-t border-dashed border-[color-mix(in_srgb,currentColor_25%,transparent)]" />
        {footer ? <p className="text-center text-[12px] opacity-70"><bdi>{footer}</bdi></p> : null}
      </div>
      <p className="mt-2 text-center text-[12px] text-muted-foreground">
        {t("rd.receipt.previewPaper", { paper: PAPER_LABEL_KEY[paper] ? t(PAPER_LABEL_KEY[paper]) : "A4", copies: copies === 2 ? t("rd.receipt.previewTwoCopies") : copies === 1 ? t("rd.receipt.previewOneCopy") : t("rd.receipt.previewCopies", { n: copies }) })}
      </p>
    </div>
  );
}

export const RECEIPT_PAGES = [
  { page: "content", to: "/settings/receipt", labelKey: "rd.receipt.content" },
  { page: "tax", to: "/settings/receipt/tax", labelKey: "rd.receipt.tax" },
  { page: "payments", to: "/settings/receipt/payments", labelKey: "rd.receipt.payments" },
];

const RECEIPT_LEGACY_HASHES = {
  "#receipt-tax-section": "/settings/receipt/tax",
  "#receipt-payments": "/settings/receipt/payments",
};

export function ReceiptSettings({ page = "content" }) {
  useLegacyHashRedirect(page === "content" ? RECEIPT_LEGACY_HASHES : null);
  const t = useT();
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
    const loadingPage = RECEIPT_PAGES.find((item) => item.page === page) || RECEIPT_PAGES[0];
    return (
      <RedesignPage
        title={loadingPage.page === "content" ? t("rd.receipt.title") : t(loadingPage.labelKey)}
        sub={t("rd.receipt.desc")}
      >
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  // The shop's name on the receipt: the trade name when set, otherwise the
  // brand name the owner registered with — never «—» while a name exists.
  const shopName =
    String(s.values["business.trade_name"] || "").trim() || brandNameOf(user) || t("rd.receipt.shopNameFallback");
  // Empty list = unconfigured: the till takes cash (see
  // effectivePaymentMethods), so the toggles start from that reality.
  const methods = effectivePaymentMethods(s.values["pos.payment_methods"]);
  const toggleMethod = (value) => {
    const next = methods.includes(value) ? methods.filter((m) => m !== value) : [...methods, value];
    if (next.length === 0) {
      setPayNotice(t("rd.receipt.payMethodRequired"));
      return;
    }
    setPayNotice("");
    s.setValue("pos.payment_methods", next);
  };

  const changed = {};
  for (const key of RECEIPT_KEYS) {
    if (JSON.stringify(s.values[key]) !== JSON.stringify(s.original[key])) changed[key] = s.values[key];
  }
  const dirtyCount = Object.keys(changed).length;

  async function save() {
    if (dirtyCount === 0 || saving || !s.loaded) return;
    // Preview falls back to POS for an empty prefix; save that same value
    // instead of storing empty while showing POS.
    if ("print.invoice_prefix" in changed && !String(changed["print.invoice_prefix"] || "").trim()) {
      changed["print.invoice_prefix"] = "POS";
    }
    setSaving(true);
    const ok = await s.saveKeys(changed);
    setSaving(false);
    if (ok) {
      // saveKeys already reports "✓ تم الحفظ" through s.saved.
    }
  }

  const current = RECEIPT_PAGES.find((item) => item.page === page) || RECEIPT_PAGES[0];
  return (
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title={current.page === "content" ? t("rd.receipt.title") : t(current.labelKey)}
      sub={t(
        {
          content: "rd.receipt.contentDesc",
          tax: "rd.receipt.taxDesc",
          payments: "rd.receipt.paymentsDesc",
        }[current.page],
      )}
    >
      <SettingsSubNav
        current={current.to}
        onNavigate={(event) => guardUnsavedNavigation(event, dirtyCount > 0, t)}
        items={RECEIPT_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
      />
      <SavedLine saved={s.saved} error={s.error} />

      <div data-testid="receipt-page-grid" className="rs-receipt-grid">
        <div className="rs-receipt-groups">
          {current.page === "content" && (
          <DenseGroup title={t("rd.receipt.contentTitle")} desc={t("rd.receipt.contentDesc")} id="receipt-content-section">
            <DrillRow
              label={t("rd.receipt.shopNameLabel")}
              helper={t("rd.receipt.editOnShopPage")}
              value={shopName}
              to="/settings/shop"
            />
            <DrillRow
              label={t("rd.receipt.phoneLabel")}
              helper={t("rd.receipt.editOnShopPage")}
              value={s.values["business.phone"] || t("rd.receipt.notWrittenYet")}
              to="/settings/shop"
            />
            <RowText
              label={t("rd.receipt.headerLabel")}
              controlId="receipt-header"
              value={s.values["print.header_text"]}
              onChange={(v) => s.setValue("print.header_text", v)}
            />
            <RowText
              label={t("rd.receipt.footerLabel")}
              controlId="receipt-footer"
              value={s.values["print.footer_text"]}
              onChange={(v) => s.setValue("print.footer_text", v)}
            />
            <RowSelect
              label={t("rd.receipt.copiesLabel", "عدد النسخ")}
              helper={t("rd.receipt.twoCopiesHint")}
              controlId="receipt-copies"
              value={String(Math.min(5, Math.max(1, Number(s.values["print.copies"]) || 1)))}
              onChange={(v) => s.setValue("print.copies", Number(v))}
              options={[1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: String(n) }))}
            />
            <RowText
              label={t("rd.receipt.prefixLabel")}
              controlId="receipt-prefix"
              dir="ltr"
              value={s.values["print.invoice_prefix"]}
              onChange={(v) => s.setValue("print.invoice_prefix", v)}
            />
            <RowSelect
              label={t("rd.receipt.paperLabel")}
              controlId="receipt-paper"
              value={s.values["print.paper_width"]}
              onChange={(v) => s.setValue("print.paper_width", v)}
              options={[
                { value: "58mm", label: t("rd.receipt.paper58") },
                { value: "80mm", label: t("rd.receipt.paper80") },
                { value: "a4", label: "A4" },
              ]}
            />
          </DenseGroup>
          )}

          {current.page === "tax" && (
          <DenseGroup title={t("rd.receipt.taxTitle")} desc={t("rd.receipt.taxDesc")} id="receipt-tax-section">
            <RowToggle
              label={t("rd.receipt.inclusiveLabel")}
              helper={t("rd.receipt.inclusiveHint")}
              controlId="receipt-tax-inclusive"
              checked={Boolean(s.values["einvoice.prices_include_vat"])}
              onChange={(v) => s.setValue("einvoice.prices_include_vat", v)}
            />
            <RowSelect
              label={t("rd.receipt.rateLabel")}
              helper={t("rd.receipt.rateHint", { eg: formatPercent(14), sa: formatPercent(15) })}
              controlId="receipt-tax-rate"
              value={String(Number(s.values["catalog.default_tax_rate"]) || 0)}
              onChange={(v) => s.setValue("catalog.default_tax_rate", Number(v))}
              options={[
                { value: "14", label: t("rd.receipt.rateEgypt") },
                { value: "15", label: t("rd.receipt.rateSaudi") },
                { value: "0", label: t("rd.receipt.rateNone") },
                // A custom stored rate (e.g. 5%) stays visible/selectable
                // instead of coercing to blank/first option.
                ...([14, 15, 0].includes(Number(s.values["catalog.default_tax_rate"]) || 0)
                  ? []
                  : [{ value: String(Number(s.values["catalog.default_tax_rate"])), label: `${Number(s.values["catalog.default_tax_rate"])}%` }]),
              ]}
            />
            <RowToggle
              label={t("rd.receipt.showTaxLabel")}
              controlId="receipt-show-tax"
              checked={Boolean(s.values["print.show_tax_detail"])}
              onChange={(v) => s.setValue("print.show_tax_detail", v)}
            />
          </DenseGroup>
          )}

          {current.page === "payments" && (
          <DenseGroup title={t("rd.receipt.paymentsTitle")} desc={t("rd.receipt.paymentsDesc")} id="receipt-payments">
            {PAYMENT_METHODS.map((m) => (
              <RowToggle
                key={m.value}
                label={t(m.labelKey, m.label)}
                helper={
                  m.value === "wallet" ? t("rd.receipt.walletHint") : undefined
                }
                controlId={`receipt-pay-${m.value}`}
                checked={methods.includes(m.value)}
                onChange={() => toggleMethod(m.value)}
              />
            ))}
            <p className="px-4 py-2 text-[12.5px] text-muted-foreground">
              {t("rd.receipt.paymentsNote")}
            </p>
            {payNotice ? (
              <p role="alert" className="px-4 pb-2 text-[12.5px] font-semibold text-destructive">
                {payNotice}
              </p>
            ) : null}
            <RowToggle
              label={t("rd.receipt.takePayments")}
              helper={t("rd.receipt.takePaymentsHint")}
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
                  label={t(m.value === "card" ? "rd.receipt.referenceCard" : "rd.receipt.referenceWallet")}
                  helper={t("rd.receipt.referenceHint")}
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
              label={t("rd.receipt.saleOnAccount")}
              helper={t("rd.receipt.saleOnAccountHint")}
              controlId="receipt-sale-on-account"
              checked={Boolean(s.values["pos.allow_sale_on_account"])}
              onChange={(v) => s.setValue("pos.allow_sale_on_account", v)}
            />
          </DenseGroup>
          )}

          {dirtyCount > 0 ? (
            <div className="rs-savebar">
              <span className="rs-savebar-message">{t("rd.receipt.unsaved")}</span>
              <span className="rs-savebar-spacer" />
              <SettingsButton type="button" variant="secondary" onClick={() => s.reset()} className="shrink-0">
                {t("rd.receipt.discard")}
              </SettingsButton>
              <SettingsButton type="button"
                variant="primary"
                onClick={() => void save()}
                disabled={saving}
                aria-busy={saving || undefined}
                className="shrink-0"
              >
                {t("rd.receipt.saveChanges")}
              </SettingsButton>
            </div>
          ) : null}
        </div>

        <div className="rs-preview-sticky">
          <p className="rs-preview-label">{t("rd.receipt.previewTitle")}</p>
          <ReceiptPreview values={s.values} currency={currency} shopName={shopName} />
        </div>
      </div>
    </RedesignPage>
    </div>
  );
}

export default ReceiptSettings;
