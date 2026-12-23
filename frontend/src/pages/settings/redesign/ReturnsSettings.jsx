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
 * Loyalty points have no backend yet (open owner decision) and no section
 * here: a page offering nothing new is removed, not parked as coming-soon.
 * A return-approval amount is not here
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
import { RegistryRows } from "./V2Sections";
import SettingsSubNav, { guardUnsavedNavigation, useLegacyHashRedirect } from "@/components/settings/redesign/SettingsSubNav";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import { EmptyState, SettingsButton } from "@/components/settings/ui";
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
      .catch(() => alive && setError(t("rd.common.policyLoadError", "تعذّر تحميل النص الحالي — الحفظ مغلق حتى لا نمسح الموجود.")));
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
        <SettingsButton type="button"
          variant="primary"
          size="sm"
          onClick={() => void save()}
          disabled={saving || !loaded || draft === original}
          aria-busy={saving || undefined}
          className="h-9"
        >
          {saveLabel}
        </SettingsButton>
        {notice ? (
          <span role="status" className="text-[13px] font-semibold text-success">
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

export const RETURNS_PAGES = [
  { page: "returns", to: "/settings/returns", labelKey: "rd.returns.returns" },
  { page: "discounts", to: "/settings/returns/discounts", labelKey: "rd.returns.discounts" },
  { page: "pricing", to: "/settings/returns/pricing", labelKey: "rd.returns.pricing" },
  { page: "deposit", to: "/settings/returns/deposit", labelKey: "rd.returns.deposit" },
];

const RETURNS_LEGACY_HASHES = {
  "#discount-list": "/settings/returns/discounts",
  "#returns-pricing": "/settings/returns/pricing",
  "#returns-deposit": "/settings/returns/deposit",
  // The loyalty coming-soon section is gone; its old anchor lands on the
  // discounts page, the offers tool that replaced it.
  "#loyalty": "/settings/returns/discounts",
};

export function ReturnsSettings({ page = "returns" }) {
  useLegacyHashRedirect(page === "returns" ? RETURNS_LEGACY_HASHES : null);
  const t = useT();
  const { lang } = useI18n();
  const s = useBulkSettings(RETURNS_KEYS, RETURNS_DEFAULTS);

  const [rules, setRules] = React.useState([]);
  const [rulesLoading, setRulesLoading] = React.useState(true);
  const [rulesError, setRulesError] = React.useState("");
  const [ruleName, setRuleName] = React.useState("");
  const [rulePct, setRulePct] = React.useState("");
  const [ruleEnds, setRuleEnds] = React.useState("");
  const [ruleCode, setRuleCode] = React.useState("");
  const [ruleUsageLimit, setRuleUsageLimit] = React.useState("");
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

  // Discount rules belong to the discounts page alone.
  React.useEffect(() => {
    if (page === "discounts") void loadRules();
  }, [loadRules, page]);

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
      setRulesError(t("rd.returns.discountPctRange", "يجب أن تكون نسبة الخصم من 1 إلى 90%."));
      return;
    }
    if (ruleEnds && ruleEnds < new Date().toISOString().slice(0, 10)) {
      setRulesError(t("rd.returns.discountPastEnd", "تاريخ انتهاء الخصم في الماضي. اختر تاريخًا قادمًا."));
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
          // A code makes it a coupon the customer presents; without one the
          // offer applies by itself. The limit caps total redemptions.
          ...(ruleCode.trim()
            ? { code: ruleCode.trim().toUpperCase(), requires_code: true }
            : {}),
          ...(Number(ruleUsageLimit) > 0 ? { usage_limit: Number(ruleUsageLimit) } : {}),
        },
      });
      const addedName = ruleName.trim();
      setRuleName("");
      setRulePct("");
      setRuleEnds("");
      setRuleCode("");
      setRuleUsageLimit("");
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
    // «بقى يعمل» line used to survive disabling the discount and contradict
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
    const loadingPage = RETURNS_PAGES.find((item) => item.page === page) || RETURNS_PAGES[0];
    return (
      <RedesignPage
        title={loadingPage.page === "returns" ? t("rd.returns.title") : t(loadingPage.labelKey)}
        sub={t("rd.returns.desc")}
      >
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  const returnDays = Number(s.values["pos.return_max_days"]) || 0;
  const exchangeDays = Number(s.values["pos.exchange_max_days"]) || 0;
  const effectiveExchange = exchangeDays === 0 ? returnDays : exchangeDays;

  const current = RETURNS_PAGES.find((item) => item.page === page) || RETURNS_PAGES[0];
  return (
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title={current.page === "returns" ? t("rd.returns.title") : t(current.labelKey)}
      sub={t(
        {
          returns: "rd.returns.returnsDesc",
          discounts: "rd.returns.discountsDesc",
          pricing: "rd.returns.pricingSub",
          deposit: "rd.returns.depositSub",
        }[current.page],
      )}
    >
      <SettingsSubNav
        current={current.to}
        onNavigate={(event) =>
          guardUnsavedNavigation(
            event,
            Boolean(ruleName.trim() || rulePct || ruleEnds || ruleCode.trim() || ruleUsageLimit || newReason.trim()),
            t,
          )
        }
        items={RETURNS_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
      />
      <SavedLine saved={s.saved} error={s.error} />

      {current.page === "returns" && (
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
                  <bdi>{returnReasonLabel(r, lang)}</bdi>
                  <SettingsButton type="button"
                    variant="quiet"
                    size="sm"
                    aria-label={t("rd.returns.reasonDelete", { reason: returnReasonLabel(r, lang) })}
                    onClick={() => void removeReason(r)}
                    className="h-6 w-6 px-0 text-destructive max-sm:h-9 max-sm:w-9"
                  >
                    ×
                  </SettingsButton>
                </li>
              ))}
            </ul>
          ) : null}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              value={newReason}
              onChange={(e) => setNewReason(e.target.value)}
              aria-label={t("rd.returns.reasonPlaceholder")}
              placeholder={t("rd.returns.reasonPlaceholder")}
              className="h-[38px] w-[min(340px,100%)] min-w-[140px] rounded-lg border border-border bg-background px-3 text-[14px]"
            />
            <SettingsButton type="button" variant="primary" onClick={() => void addReason()} disabled={!newReason.trim()}>
              {t("rd.returns.reasonAdd")}
            </SettingsButton>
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
      )}

      {current.page === "discounts" && (
      <DenseGroup title={t("rd.returns.discounts")} desc={t("rd.returns.discountsDesc")} id="discount-list">
        {rulesLoading ? (
          <p role="status" className="px-4 py-2 text-[13px] text-muted-foreground">{t("rd.returns.discountsLoading")}</p>
        ) : rules.length === 0 ? (
          <EmptyState desc={t("rd.returns.discountsEmpty")} />
        ) : (
          rules.map((r) => (
            <div
              key={r.id}
              className="rs-row"
            >
              <div className="min-w-0 w-[min(420px,100%)]">
                <p className="truncate text-[14px] font-medium leading-5"><bdi>{r.name}</bdi></p>
                <p className="mt-0.5 text-[12.5px] tabular-nums text-muted-foreground">
                  {r.kind === "percent" ? t("rd.returns.discountPct", { pct: formatPercent(Number(r.value)) }) : ""}
                  {r.status === "active" ? t("rd.returns.discountActive") : t("rd.returns.discountStopped")}
                  {r.ends_on ? t("rd.returns.discountUntil", { date: formatArabicDate(r.ends_on, lang) }) : ""}
                  {r.code ? t("rd.returns.discountCodeIs", { code: r.code }) : ""}
                  {r.usage_limit ? t("rd.returns.discountUsageLimitIs", { limit: r.usage_limit }) : ""}
                </p>
              </div>
              {r.status === "active" ? (
                <SettingsButton type="button"
                  variant="secondary"
                  size="sm"
                  aria-label={t("rd.returns.discountStopLabel", { name: r.name })}
                  disabled={Boolean(statusBusy)}
                  aria-busy={statusBusy === r.id || undefined}
                  onClick={() => void setRuleStatus(r, "archived")}
                  className="h-9 shrink-0 text-destructive"
                >
                  {t("rd.returns.discountStop")}
                </SettingsButton>
              ) : (
                <SettingsButton type="button"
                  variant="secondary"
                  size="sm"
                  aria-label={t("rd.returns.discountStartLabel", { name: r.name })}
                  disabled={Boolean(statusBusy)}
                  aria-busy={statusBusy === r.id || undefined}
                  onClick={() => void setRuleStatus(r, "active")}
                  className="h-9 shrink-0"
                >
                  {t("rd.returns.discountStart")}
                </SettingsButton>
              )}
            </div>
          ))
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2">
          <input
            value={ruleName}
            onChange={(e) => setRuleName(e.target.value)}
            aria-label={t("rd.returns.discountNamePlaceholder")}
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
          <input
            aria-label={t("rd.returns.discountCodeLabel")}
            value={ruleCode}
            onChange={(e) => setRuleCode(e.target.value.toUpperCase().slice(0, 31))}
            placeholder={t("rd.returns.discountCodePlaceholder")}
            dir="ltr"
            autoComplete="off"
            spellCheck={false}
            className="h-[38px] w-[min(200px,100%)] min-w-[120px] rounded-lg border border-border bg-background px-3 text-start text-[14px] uppercase"
          />
          <input
            aria-label={t("rd.returns.discountUsageLimitLabel")}
            type="number"
            min={1}
            inputMode="numeric"
            value={ruleUsageLimit}
            onChange={(e) => setRuleUsageLimit(e.target.value.replace(/\D/g, "").slice(0, 6))}
            placeholder={t("rd.returns.discountUsageLimitPlaceholder")}
            className="h-[38px] w-[min(200px,100%)] min-w-[120px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <SettingsButton type="button"
            variant="primary"
            id="discount-add"
            onClick={() => void addRule()}
            disabled={ruleBusy || !ruleName.trim() || !Number(rulePct) || Number(rulePct) > 90}
            aria-busy={ruleBusy || undefined}
          >
            {t("rd.returns.discountAdd")}
          </SettingsButton>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.returns.discountNote")}
        </p>
        {ruleNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-success">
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
      )}

      {current.page === "pricing" && (
      <SectionRail id="returns-pricing" title={t("rd.returns.pricing")} desc={t("rd.returns.pricingSub")}>
        <RegistryRows fields={PRICING_POLICY} store={s} />
      </SectionRail>
      )}

      {current.page === "deposit" && (
      <SectionRail id="returns-deposit" title={t("rd.returns.deposit")} desc={t("rd.returns.depositSub")}>
        <DepositPolicySettings plain />
      </SectionRail>
      )}


    </RedesignPage>
    </div>
  );
}

export default ReturnsSettings;
