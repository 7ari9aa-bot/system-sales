import React, { useCallback, useEffect, useState } from "react";
import { PageHeader, SectionCard, Badge } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import {
  CustomerPicker,
  CustomerValueNav,
  ErrorNote,
  inputClass,
  merchantCurrency,
  moneyText,
  useAttemptKey,
  useL,
} from "./shared";

const SEGMENT = {
  champions: ["الأبطال", "Champions"],
  loyal: ["الموالون", "Loyal"],
  new: ["الجدد", "New"],
  at_risk: ["المهددون بالانقطاع", "At risk"],
  lost: ["المنقطعون", "Lost"],
  big_spenders: ["كبار المنفقين", "Big spenders"],
  regular: ["المنتظمون", "Regular"],
};

/**
 * «الولاء وتصنيف العملاء» — points programme rules, a customer's points,
 * and the RFM classification computed by the server from real orders.
 * Points convert to store credit only; they never pay a tender directly.
 */
export default function LoyaltyRfm() {
  const L = useL();
  const [program, setProgram] = useState(null);
  const [form, setForm] = useState({
    enabled: false,
    points_per_currency_unit: "1",
    points_per_credit_unit: "100",
    min_redeem_points: "100",
  });
  const [customer, setCustomer] = useState(null);
  const [loyalty, setLoyalty] = useState(null);
  const [redeemPoints, setRedeemPoints] = useState("");
  const [rfm, setRfm] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // The form starts on defaults that are only honest for a shop that
  // never saved a programme. Until the saved rules have actually
  // loaded, the form stays disabled: saving the defaults over real
  // rules would disable the programme and zero its rates.
  const [programState, setProgramState] = useState("loading");
  const [redeemKey, rotateRedeemKey] = useAttemptKey(
    JSON.stringify([customer?.id, redeemPoints])
  );

  const loadProgram = useCallback(async () => {
    setProgramState("loading");
    try {
      const programData = await api(
        "/customer-value/loyalty/program" +
          (merchantCurrency() ? `?currency=${merchantCurrency()}` : "")
      );
      setProgram(programData.program);
      if (programData.program) {
        setForm({
          enabled: programData.program.enabled,
          points_per_currency_unit: programData.program.points_per_currency_unit,
          points_per_credit_unit: String(programData.program.points_per_credit_unit),
          min_redeem_points: String(programData.program.min_redeem_points),
        });
      }
      setProgramState("ready");
    } catch (e) {
      setProgramState("error");
      setError(e?.message || L("تعذّر تحميل قواعد برنامج الولاء.", "Could not load the loyalty programme rules."));
    }
  }, []);

  const load = useCallback(async () => {
    // Programme and RFM load independently: an RFM failure must not
    // leave the rules form sitting on unsaved defaults.
    loadProgram();
    try {
      const currencyQuery = merchantCurrency() ? `&currency=${merchantCurrency()}` : "";
      setRfm(await api(`/customer-value/rfm?days=365${currencyQuery}`));
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل تصنيف RFM.", "Could not load the RFM classification."));
    }
  }, [loadProgram]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!customer) {
      setLoyalty(null);
      return;
    }
    api(`/customer-value/loyalty/customers/${customer.id}`)
      .then(setLoyalty)
      .catch((e) => setError(e?.message || L("تعذّر تحميل نقاط العميل.", "Could not load the customer points.")));
  }, [customer]);

  const saveProgram = async () => {
    if (programState !== "ready") return;
    setBusy(true);
    try {
      const data = await api("/customer-value/loyalty/program", {
        method: "PUT",
        body: JSON.stringify({
          currency: merchantCurrency(),
          enabled: form.enabled,
          points_per_currency_unit: form.points_per_currency_unit,
          points_per_credit_unit: Number(form.points_per_credit_unit),
          min_redeem_points: Number(form.min_redeem_points),
        }),
      });
      setProgram(data.program);
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر حفظ قواعد البرنامج.", "Could not save the programme rules."));
    } finally {
      setBusy(false);
    }
  };

  const redeem = async () => {
    if (!customer || !(Number(redeemPoints) >= 1)) return;
    setBusy(true);
    try {
      await api("/customer-value/loyalty/redeem", {
        method: "POST",
        body: JSON.stringify({
          customer_id: customer.id,
          points: Number(redeemPoints),
          currency: merchantCurrency(),
          idempotency_key: redeemKey,
        }),
      });
      rotateRedeemKey();
      setRedeemPoints("");
      setLoyalty(await api(`/customer-value/loyalty/customers/${customer.id}`));
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحويل النقاط.", "Could not convert the points."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex w-full flex-col gap-3">
      <PageHeader
        title={L("الولاء وتصنيف العملاء", "Loyalty and RFM")}
        subtitle={L(
          "يكسب العميل نقاطًا عن كل طلب مكتمل، ويحوّلها إلى رصيد متجر. ويصنّف تحليل RFM العملاء بحسب حداثة الشراء وتكراره وقيمته من الطلبات الفعلية.",
          "Customers earn points on completed orders and convert them to store credit. RFM classifies customers by recency, frequency and monetary value from real orders."
        )}
      />
      <CustomerValueNav />
      <ErrorNote error={error} />

      <SectionCard title={L("قواعد برنامج الولاء", "Loyalty programme rules")}>
        <div className="flex flex-col gap-3">
          <label className="flex items-center gap-2 text-[13px] font-medium">
            <input
              type="checkbox"
              disabled={programState !== "ready"}
              checked={form.enabled}
              onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
            />
            {L("البرنامج مفعّل", "Programme enabled")}
            {program && !program.enabled && (
              <span className="text-muted-foreground">
                {L("(محفوظ حاليًا على أنه غير مفعّل)", "(currently saved as disabled)")}
              </span>
            )}
          </label>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block text-[12.5px] font-medium">
              {L("النقاط عن كل وحدة عملة في الطلب", "Points per currency unit of an order")}
              <input
                type="number" min="0" step="0.0001"
                disabled={programState !== "ready"}
                value={form.points_per_currency_unit}
                onChange={(e) => setForm({ ...form, points_per_currency_unit: e.target.value })}
                className={`${inputClass} mt-1.5`}
              />
            </label>
            <label className="block text-[12.5px] font-medium">
              {L("النقاط مقابل وحدة رصيد واحدة", "Points per one unit of credit")}
              <input
                type="number" min="1" step="1"
                disabled={programState !== "ready"}
                value={form.points_per_credit_unit}
                onChange={(e) => setForm({ ...form, points_per_credit_unit: e.target.value })}
                className={`${inputClass} mt-1.5`}
              />
            </label>
            <label className="block text-[12.5px] font-medium">
              {L("الحد الأدنى لنقاط التحويل", "Minimum points to convert")}
              <input
                type="number" min="1" step="1"
                disabled={programState !== "ready"}
                value={form.min_redeem_points}
                onChange={(e) => setForm({ ...form, min_redeem_points: e.target.value })}
                className={`${inputClass} mt-1.5`}
              />
            </label>
          </div>
          {programState === "loading" && (
            <p className="text-[12.5px] text-muted-foreground">
              {L("جارٍ تحميل القواعد المحفوظة…", "Loading the saved rules…")}
            </p>
          )}
          {programState === "error" && (
            <div className="flex items-center gap-3">
              <p className="text-[12.5px] text-destructive">
                {L(
                  "لم تُحمّل القواعد المحفوظة، فالحفظ معطّل حتى لا تُكتب القيم الافتراضية فوقها.",
                  "The saved rules did not load, so saving is disabled rather than writing defaults over them."
                )}
              </p>
              <button
                type="button"
                onClick={loadProgram}
                className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary"
              >
                {L("إعادة المحاولة", "Retry")}
              </button>
            </div>
          )}
          <button
            type="button"
            disabled={busy || programState !== "ready"}
            onClick={saveProgram}
            className="self-start rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground disabled:opacity-50"
          >
            {L("حفظ القواعد", "Save rules")}
          </button>
        </div>
      </SectionCard>

      <SectionCard title={L("نقاط عميل وتحويلها إلى رصيد", "Customer points and conversion")}>
        <div className="flex flex-col gap-3">
          <CustomerPicker value={customer} onChange={setCustomer} />
          {loyalty && (
            <p className="text-[13px]">
              {L("رصيد النقاط: ", "Points balance: ")}
              <strong className="tabular-nums">{loyalty.points_balance}</strong>
              <span className="text-muted-foreground">
                {L(
                  ` (اكتسب ${loyalty.lifetime_earned} واستبدل ${loyalty.lifetime_redeemed} منذ البداية)`,
                  ` (earned ${loyalty.lifetime_earned}, redeemed ${loyalty.lifetime_redeemed} lifetime)`
                )}
              </span>
            </p>
          )}
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              type="number" min="1" step="1"
              value={redeemPoints}
              onChange={(e) => setRedeemPoints(e.target.value)}
              placeholder={L("عدد النقاط المراد تحويلها", "Points to convert")}
              aria-label={L("عدد النقاط المراد تحويلها", "Points to convert")}
              className={inputClass}
            />
            <button
              type="button"
              disabled={busy || !customer || !(Number(redeemPoints) >= 1)}
              onClick={redeem}
              className="rounded-xl border border-border bg-card px-4 py-2 text-[13px] font-semibold hover:border-primary disabled:opacity-50"
            >
              {L("تحويل إلى رصيد متجر", "Convert to store credit")}
            </button>
          </div>
        </div>
      </SectionCard>

      <SectionCard title={L("تصنيف RFM لآخر ٣٦٥ يومًا", "RFM classification, last 365 days")}>
        {!rfm || rfm.customers.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {L(
              "لا توجد طلبات مكتملة في هذه المدة بعد، فلا تصنيف يُعرض.",
              "No completed orders in this window yet, so there is no classification to show."
            )}
          </p>
        ) : (
          <>
            <ul className="mb-3 flex flex-wrap gap-2">
              {Object.entries(rfm.segments).map(([segment, count]) => (
                <li key={segment}>
                  <Badge tone="primary">
                    {L(...(SEGMENT[segment] || [segment, segment]))}: {count}
                  </Badge>
                </li>
              ))}
            </ul>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-[13px]">
                <thead>
                  <tr className="border-b border-border text-start text-muted-foreground">
                    <th className="px-2 py-2 text-start font-semibold">{L("العميل", "Customer")}</th>
                    <th className="px-2 py-2 text-start font-semibold">{L("آخر شراء (يوم)", "Recency (days)")}</th>
                    <th className="px-2 py-2 text-start font-semibold">{L("عدد الطلبات", "Orders")}</th>
                    <th className="px-2 py-2 text-start font-semibold">{L("إجمالي الإنفاق", "Total spent")}</th>
                    <th className="px-2 py-2 text-start font-semibold">{L("الدرجات R/F/M", "Scores R/F/M")}</th>
                    <th className="px-2 py-2 text-start font-semibold">{L("الشريحة", "Segment")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rfm.customers.map((row) => (
                    <tr key={row.customer_id} className="border-b border-dashed border-border last:border-0">
                      <td className="px-2 py-2.5">{row.customer_name || row.customer_id}</td>
                      <td className="px-2 py-2.5 tabular-nums">{row.recency_days}</td>
                      <td className="px-2 py-2.5 tabular-nums">{row.frequency}</td>
                      <td className="px-2 py-2.5 tabular-nums">{moneyText(row.monetary, rfm.currency)}</td>
                      <td className="px-2 py-2.5 tabular-nums">
                        {row.recency_score}/{row.frequency_score}/{row.monetary_score}
                      </td>
                      <td className="px-2 py-2.5">{L(...(SEGMENT[row.segment] || [row.segment, row.segment]))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </SectionCard>
    </div>
  );
}
