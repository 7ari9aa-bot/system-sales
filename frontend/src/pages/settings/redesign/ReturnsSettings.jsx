/**
 * ReturnsSettings — /settings/returns: returns, discounts.
 *
 * Every control writes through an endpoint that already exists:
 * - Return/exchange windows, restock default, cash-only refund, return
 *   reasons: registry keys via POST /settings/bulk (autosave, quiet
 *   "✓ تم الحفظ"). The exchange window's 0 means "same as the return
 *   window" — the registry's own rule, stated in the helper. There is no
 *   money-only / exchange-only switch in the backend, so the prototype's
 *   three-way "فلوس أم تبديل؟" segmented control is NOT rendered; the two
 *   honest steppers plus a derived line stating the effective mode are.
 * - Return/exchange policy texts: PUT /ai/store-policies/{return,exchange}.
 * - Discounts are the real pricing rules: GET /pricing/discount-rules, add
 *   via POST (kind percent, scope order), stop via POST .../status
 *   {archived}. There is no delete endpoint, so the list offers archive,
 *   not delete. pricing.max_order_discount_pct / stacked_discounts /
 *   auto_apply_offers are the offer-engine rules behind the list.
 *
 * Loyalty points have no backend yet (open owner decision), so the page
 * carries an honest coming-soon section with no controls — never a dead
 * section pretending to be settings. A return-approval amount is not here
 * either: no such key — the manager PIN on the staff page is the approval
 * mechanism.
 */
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { returnReasonLabel } from "@/lib/returnReasons";
import { formatPercent } from "@/lib/regional";
import { formatArabicDate, useBulkSettings } from "./redesignSettings";
import DepositPolicySettings from "@/components/settings/DepositPolicySettings";
import { PRICING_POLICY, clusterDefaults, clusterKeys } from "./registryClusters";
import { FoldedSection, RegistryRows, V2Layout } from "./V2Sections";
import {
  DenseGroup,
  RedesignPage,
  RowStepper,
  RowToggle,
  SavedLine,
} from "./RedesignRows";

const RETURNS_KEYS = [
  "pos.return_max_days",
  "pos.exchange_max_days",
  "pos.return_restock_default",
  "pos.refund_cash_only",
  "pos.return_reasons",
  "pricing.max_order_discount_pct",
  "pricing.stacked_discounts",
  "pricing.auto_apply_offers",
  ...clusterKeys(PRICING_POLICY),
];

const RETURNS_DEFAULTS = {
  "pos.return_max_days": 30,
  "pos.exchange_max_days": 0,
  "pos.return_restock_default": true,
  "pos.refund_cash_only": false,
  "pos.return_reasons": [],
  "pricing.max_order_discount_pct": 50,
  "pricing.stacked_discounts": false,
  "pricing.auto_apply_offers": true,
  ...clusterDefaults(PRICING_POLICY),
};

function PolicyText({ policyKey, label, helper, saveLabel }) {
  const t = useT();
  const [draft, setDraft] = React.useState("");
  const [loaded, setLoaded] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const [error, setError] = React.useState("");
  const [original, setOriginal] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    api("/ai/store-policies")
      .then((res) => {
        if (!alive) return;
        const row = (Array.isArray(res?.items) ? res.items : []).find((p) => p.key === policyKey);
        setDraft(row?.content || "");
        setOriginal(row?.content || "");
        setLoaded(true);
      })
      // NOT loaded on failure: an empty box + Save would wipe the real policy.
      .catch(() => alive && setError(t("rd.common.policyLoadError", "تعذّر تحميل النص الحالي — الحفظ مقفول عشان ما نمسحش اللي موجود.")));
    return () => {
      alive = false;
    };
  }, [policyKey]);

  async function save() {
    setSaving(true);
    setNotice("");
    setError("");
    try {
      await api(`/ai/store-policies/${policyKey}`, { method: "PUT", body: { content: draft } });
      setOriginal(draft);
      setNotice(t("rd.shop.savedCheck"));
    } catch (e) {
      setError(e?.message || t("rd.returns.saveError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="px-4 py-2">
      <label htmlFor={`policy-${policyKey}`} className="block text-[14px] font-medium leading-5">
        {label}
      </label>
      {helper ? <p className="mt-0.5 text-[12.5px] text-muted-foreground">{helper}</p> : null}
      <textarea
        id={`policy-${policyKey}`}
        value={draft}
        disabled={!loaded}
        onChange={(e) => setDraft(e.target.value)}
        rows={2}
        className="mt-2 w-full max-w-[700px] rounded-lg border border-border bg-background px-3 py-2 text-[14px]"
      />
      <div className="mt-2 flex items-center gap-3">
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || !loaded || draft === original}
          className="h-9 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
        >
          {saveLabel}
        </button>
        {notice ? (
          <span role="status" className="text-[13px] font-semibold text-emerald-700">
            {notice}
          </span>
        ) : null}
        {error ? (
          <span role="alert" className="text-[13px] text-destructive">
            {error}
          </span>
        ) : null}
      </div>
    </div>
  );
}

export function ReturnsSettings() {
  const t = useT();
  const { lang } = useI18n();
  const s = useBulkSettings(RETURNS_KEYS, RETURNS_DEFAULTS);

  const [rules, setRules] = React.useState([]);
  const [rulesLoading, setRulesLoading] = React.useState(true);
  const [rulesError, setRulesError] = React.useState("");
  const [ruleName, setRuleName] = React.useState("");
  const [rulePct, setRulePct] = React.useState("");
  const [ruleEnds, setRuleEnds] = React.useState("");
  const [ruleBusy, setRuleBusy] = React.useState(false);
  const [ruleNotice, setRuleNotice] = React.useState("");

  const [newReason, setNewReason] = React.useState("");

  const loadRules = React.useCallback(async () => {
    setRulesLoading(true);
    try {
      const rows = await api("/pricing/discount-rules");
      setRules(Array.isArray(rows) ? rows : []);
      setRulesError("");
    } catch (e) {
      setRulesError(e?.message || t("rd.returns.discountsLoadError"));
    } finally {
      setRulesLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadRules();
  }, [loadRules]);

  const reasons = Array.isArray(s.values["pos.return_reasons"]) ? s.values["pos.return_reasons"] : [];

  async function addReason() {
    const reason = newReason.trim();
    if (!reason) return;
    // «المقاس» typed by hand is the built-in "size" already in the list —
    // adding it again would show the cashier the same reason twice.
    if (reasons.some((r) => r === reason || returnReasonLabel(r) === reason || returnReasonLabel(r, "en") === reason)) {
      setNewReason("");
      return;
    }
    const next = [...reasons, reason];
    const ok = await s.saveKey("pos.return_reasons", next);
    if (ok) setNewReason(""); // failure keeps the typed text
  }

  async function removeReason(reason) {
    await s.saveKey(
      "pos.return_reasons",
      reasons.filter((r) => r !== reason),
    );
  }

  async function addRule() {
    const pct = Number(rulePct);
    if (ruleBusy || !ruleName.trim()) return;
    if (!pct || pct < 1 || pct > 90) {
      setRulesError(t("rd.returns.discountPctRange", "نسبة الخصم لازم تكون من 1 إلى 90%."));
      return;
    }
    if (ruleEnds && ruleEnds < new Date().toISOString().slice(0, 10)) {
      setRulesError(t("rd.returns.discountPastEnd", "تاريخ انتهاء الخصم في الماضي — اختار تاريخ جاي."));
      return;
    }
    setRuleBusy(true);
    setRuleNotice("");
    setRulesError("");
    try {
      await api("/pricing/discount-rules", {
        method: "POST",
        body: {
          name: ruleName.trim(),
          kind: "percent",
          value: String(pct),
          scope: "order",
          ...(ruleEnds ? { ends_on: ruleEnds } : {}),
        },
      });
      const addedName = ruleName.trim();
      setRuleName("");
      setRulePct("");
      setRuleEnds("");
      await loadRules();
      setRuleNotice(t("rd.returns.discountLive", { name: addedName }));
    } catch (e) {
      setRulesError(e?.message || t("rd.returns.discountAddError"));
    } finally {
      setRuleBusy(false);
    }
  }

  const [statusBusy, setStatusBusy] = React.useState("");
  async function setRuleStatus(rule, status) {
    if (statusBusy) return;
    setStatusBusy(rule.id);
    // The status message must describe the state AFTER this action: the old
    // «بقى شغال» line used to survive disabling the discount and contradict
    // the list right above it.
    setRuleNotice("");
    setRulesError("");
    try {
      await api(`/pricing/discount-rules/${rule.id}/status`, { method: "POST", body: { status } });
      await loadRules();
      setRuleNotice(
        status === "active"
          ? t("rd.returns.discountLive", { name: rule.name })
          : t("rd.returns.discountStoppedNotice", { name: rule.name }),
      );
    } catch (e) {
      setRulesError(e?.message || t("rd.returns.discountStatusError"));
    } finally {
      setStatusBusy("");
    }
  }

  if (s.loading) {
    return (
      <RedesignPage title={t("rd.returns.title")} sub={t("rd.returns.desc")}>
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  const returnDays = Number(s.values["pos.return_max_days"]) || 0;
  const exchangeDays = Number(s.values["pos.exchange_max_days"]) || 0;
  const effectiveExchange = exchangeDays === 0 ? returnDays : exchangeDays;

  return (
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title={t("rd.returns.title")}
      sub={t("rd.returns.desc")}
    >
      <V2Layout sections={[
        { id: "returns-section", label: t("rd.returns.returns") },
        { id: "discount-list", label: t("rd.returns.discounts") },
        { id: "returns-pricing", label: t("rd.returns.pricing") },
        { id: "returns-deposit", label: t("rd.returns.deposit") },
        { id: "loyalty", label: t("rd.returns.loyalty") },
      ]}>
      <SavedLine saved={s.saved} error={s.error} />

      <DenseGroup title={t("rd.returns.returns")} desc={t("rd.returns.returnsDesc")} id="returns-section">
        <RowStepper
          label={t("rd.returns.returnDays")}
          helper={t("rd.returns.returnDaysHint")}
          controlId="return-days"
          value={returnDays}
          unit={t("rd.common.unitDays")}
          min={0}
          max={365}
          onChange={(v) => void s.saveKey("pos.return_max_days", v)}
        />
        <RowStepper
          label={t("rd.returns.exchangeDays")}
          helper={t("rd.returns.exchangeDaysHint")}
          controlId="exchange-days"
          value={exchangeDays}
          unit={t("rd.common.unitDays")}
          min={0}
          max={365}
          onChange={(v) => void s.saveKey("pos.exchange_max_days", v)}
        />
        <p className="border-b border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.returns.moneyOrExchange", { days: effectiveExchange })}
        </p>
        <RowToggle
          label={t("rd.returns.restockDefault")}
          controlId="return-restock"
          checked={Boolean(s.values["pos.return_restock_default"])}
          onChange={(v) => void s.saveKey("pos.return_restock_default", v)}
        />
        <RowToggle
          label={t("rd.returns.refundCashOnly")}
          helper={t("rd.returns.refundCashOnlyHint")}
          controlId="return-refund-cash"
          checked={Boolean(s.values["pos.refund_cash_only"])}
          onChange={(v) => void s.saveKey("pos.refund_cash_only", v)}
        />
        <div className="px-4 py-3" id="return-reasons">
          <p className="text-[14px] font-medium leading-5">{t("rd.returns.reasons")}</p>
          <p className="mt-0.5 text-[12.5px] text-muted-foreground">
            {t("rd.returns.reasonsHint")}
          </p>
          {reasons.length > 0 ? (
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {reasons.map((r) => (
                <li
                  key={r}
                  className="inline-flex items-center gap-1 rounded-md bg-muted/60 px-2 py-1 text-[12px]"
                >
                  {returnReasonLabel(r, lang)}
                  <button
                    type="button"
                    aria-label={t("rd.returns.reasonDelete", { reason: returnReasonLabel(r, lang) })}
                    onClick={() => void removeReason(r)}
                    className="text-destructive"
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              value={newReason}
              onChange={(e) => setNewReason(e.target.value)}
              placeholder={t("rd.returns.reasonPlaceholder")}
              className="h-[38px] w-[min(340px,100%)] min-w-[140px] rounded-lg border border-border bg-background px-3 text-[14px]"
            />
            <button
              type="button"
              onClick={() => void addReason()}
              disabled={!newReason.trim()}
              className="rs-btn rs-btn-primary disabled:opacity-40"
            >
              {t("rd.returns.reasonAdd")}
            </button>
          </div>
        </div>
        <PolicyText
          policyKey="return"
          label={t("rd.returns.policyReturn")}
          helper={t("rd.returns.policyReturnHint")}
          saveLabel={t("rd.returns.policyReturnSave")}
        />
        <PolicyText
          policyKey="exchange"
          label={t("rd.returns.policyExchange")}
          helper={t("rd.returns.policyExchangeHint")}
          saveLabel={t("rd.returns.policyExchangeSave")}
        />
      </DenseGroup>

      <DenseGroup title={t("rd.returns.discounts")} desc={t("rd.returns.discountsDesc")} id="discount-list">
        {rulesLoading ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">{t("rd.returns.discountsLoading")}</p>
        ) : rules.length === 0 ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">{t("rd.returns.discountsEmpty")}</p>
        ) : (
          rules.map((r) => (
            <div
              key={r.id}
              className="rs-row"
            >
              <div className="min-w-0 w-[min(420px,100%)]">
                <p className="text-[14px] font-medium leading-5">{r.name}</p>
                <p className="mt-0.5 text-[12.5px] text-muted-foreground">
                  {r.kind === "percent" ? t("rd.returns.discountPct", { pct: formatPercent(Number(r.value)) }) : ""}
                  {r.status === "active" ? t("rd.returns.discountActive") : t("rd.returns.discountStopped")}
                  {r.ends_on ? t("rd.returns.discountUntil", { date: formatArabicDate(r.ends_on, lang) }) : ""}
                </p>
              </div>
              {r.status === "active" ? (
                <button
                  type="button"
                  aria-label={t("rd.returns.discountStopLabel", { name: r.name })}
                  disabled={Boolean(statusBusy)}
                  onClick={() => void setRuleStatus(r, "archived")}
                  className="h-9 shrink-0 rounded-lg border border-border px-3 text-[13px] font-semibold text-destructive"
                >
                  {t("rd.returns.discountStop")}
                </button>
              ) : (
                <button
                  type="button"
                  aria-label={t("rd.returns.discountStartLabel", { name: r.name })}
                  disabled={Boolean(statusBusy)}
                  onClick={() => void setRuleStatus(r, "active")}
                  className="h-9 shrink-0 rounded-lg border border-border px-3 text-[13px] font-semibold"
                >
                  {t("rd.returns.discountStart")}
                </button>
              )}
            </div>
          ))
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2">
          <input
            value={ruleName}
            onChange={(e) => setRuleName(e.target.value)}
            placeholder={t("rd.returns.discountNamePlaceholder")}
            className="h-[38px] w-[min(340px,100%)] min-w-[140px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <label className="flex h-[38px] items-center overflow-hidden rounded-lg border border-border bg-background text-[13px]" dir="ltr">
            <input
              aria-label={t("rd.returns.discountPctLabel")}
              type="number"
              min={1}
              max={90}
              inputMode="numeric"
              value={rulePct}
              onChange={(e) => setRulePct(e.target.value.replace(/\D/g, "").slice(0, 3))}
              className="h-full w-[56px] bg-transparent px-2 text-center text-[14px] outline-none"
            />
            <span aria-hidden="true" className="pe-2 text-muted-foreground">%</span>
          </label>
          <label className="flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[13px]">
            {t("rd.returns.until")}
            <input
              aria-label={t("rd.returns.discountEndsLabel")}
              type="date" lang={lang === "ar" ? "ar-EG" : "en-GB"} dir="ltr"
              value={ruleEnds}
              min={new Date().toISOString().slice(0, 10)}
              onChange={(e) => setRuleEnds(e.target.value)}
              className="rs-inline-input"
            />
          </label>
          {ruleEnds ? (
            <span className="text-[12.5px] text-muted-foreground">
              {t("rd.returns.discountEnds", { date: formatArabicDate(ruleEnds, lang) })}
            </span>
          ) : null}
          <button
            type="button"
            id="discount-add"
            onClick={() => void addRule()}
            disabled={ruleBusy || !ruleName.trim() || !Number(rulePct) || Number(rulePct) > 90}
            className="rs-btn rs-btn-primary disabled:opacity-40"
          >
            {t("rd.returns.discountAdd")}
          </button>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.returns.discountNote")}
        </p>
        {ruleNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-emerald-700">
            {ruleNotice}
          </p>
        ) : null}
        {rulesError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {rulesError}
          </p>
        ) : null}
        <RowStepper
          label={t("rd.returns.maxOrderDiscount")}
          helper={t("rd.returns.maxOrderDiscountHint")}
          controlId="discount-max-order"
          value={Number(s.values["pricing.max_order_discount_pct"]) || 0}
          unit="%"
          min={0}
          max={100}
          onChange={(v) => void s.saveKey("pricing.max_order_discount_pct", v)}
        />
        <RowToggle
          label={t("rd.returns.stacked")}
          helper={t("rd.returns.stackedHint")}
          controlId="discount-stacked"
          checked={Boolean(s.values["pricing.stacked_discounts"])}
          onChange={(v) => void s.saveKey("pricing.stacked_discounts", v)}
        />
        <RowToggle
          label={t("rd.returns.autoApply")}
          helper={t("rd.returns.autoApplyHint")}
          controlId="discount-auto-apply"
          checked={Boolean(s.values["pricing.auto_apply_offers"])}
          onChange={(v) => void s.saveKey("pricing.auto_apply_offers", v)}
        />
      </DenseGroup>

      <FoldedSection id="returns-pricing" title={t("rd.returns.pricing")} sub={t("rd.returns.pricingSub")}>
        <RegistryRows fields={PRICING_POLICY} store={s} />
      </FoldedSection>

      {/* Deposit policy home (audit A2): the real editor, embedded — its
          legacy card is flattened by shopV2.css (no card-in-card). */}
      <FoldedSection id="returns-deposit" title={t("rd.returns.deposit")} sub={t("rd.returns.depositSub")} lazy>
        <DepositPolicySettings plain />
      </FoldedSection>

      <DenseGroup title={t("rd.returns.loyalty")} desc={t("rd.returns.loyaltyDesc")} id="loyalty">
        <div className="flex items-start gap-3 px-4 py-3">
          <div className="min-w-0 w-[min(420px,100%)]">
            <p className="text-[14px] font-medium leading-5">
              {t("rd.returns.loyaltyTitle")}
            </p>
            <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">
              {t("rd.returns.loyaltyBody")}
            </p>
          </div>
          <span className="shrink-0 rounded-full bg-muted px-2.5 py-1 text-[12px] font-semibold text-muted-foreground">
            {t("rd.returns.comingSoon")}
          </span>
        </div>
      </DenseGroup>
      </V2Layout>
    </RedesignPage>
    </div>
  );
}

export default ReturnsSettings;
