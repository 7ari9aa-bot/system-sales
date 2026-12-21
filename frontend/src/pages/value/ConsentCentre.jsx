import React, { useCallback, useEffect, useState } from "react";
import { PageHeader, SectionCard, Badge } from "@/components/dashboard/ui";
import { api } from "@/lib/api";
import { CustomerPicker, CustomerValueNav, ErrorNote, inputClass, useL } from "./shared";

const PURPOSE = {
  service_messages: ["رسائل الخدمة", "Service messages"],
  marketing: ["التسويق", "Marketing"],
  ai_processing: ["المعالجة بالذكاء الاصطناعي", "AI processing"],
  analytics: ["التحليلات", "Analytics"],
  personalization: ["تخصيص التجربة (المقاس والألوان والمناسبات)", "Personalization (size, colours, occasions)"],
};

/**
 * «مركز الموافقات وملف العميل» — every consent purpose with its latest
 * state, grant/revoke recorded on the ledger, and the apparel profile
 * (size / colours / occasions) that exists only under a granted
 * personalization consent. Revoking that consent erases the profile.
 */
export default function ConsentCentre() {
  const L = useL();
  const [customer, setCustomer] = useState(null);
  const [centre, setCentre] = useState(null);
  const [size, setSize] = useState("");
  const [colors, setColors] = useState("");
  const [occasions, setOccasions] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!customer) {
      setCentre(null);
      return;
    }
    try {
      const data = await api(`/customer-value/consents/customers/${customer.id}`);
      setCentre(data);
      setSize(data.preference?.preferred_size || "");
      setColors((data.preference?.preferred_colors || []).join("، "));
      setOccasions((data.preference?.occasions || []).join("، "));
      setError("");
    } catch (e) {
      setError(e?.message || L("تعذّر تحميل مركز الموافقات.", "Could not load the consent centre."));
    }
  }, [customer]);

  useEffect(() => {
    load();
  }, [load]);

  const personalizationGranted = centre?.purposes.find(
    (p) => p.purpose === "personalization"
  )?.granted;

  const grant = async (purpose) => {
    setBusy(true);
    try {
      await api(`/customer-value/consents/customers/${customer.id}/grant`, {
        method: "POST",
        body: JSON.stringify({ channel: "in_store", purpose, source: "consent_centre" }),
      });
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر تسجيل الموافقة.", "Could not record the consent."));
    } finally {
      setBusy(false);
    }
  };

  const revoke = async (purpose) => {
    setBusy(true);
    try {
      await api(`/customer-value/consents/customers/${customer.id}/revoke`, {
        method: "POST",
        body: JSON.stringify({ purpose }),
      });
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر سحب الموافقة.", "Could not revoke the consent."));
    } finally {
      setBusy(false);
    }
  };

  const saveProfile = async () => {
    setBusy(true);
    try {
      await api(`/customer-value/preferences/customers/${customer.id}`, {
        method: "PUT",
        body: JSON.stringify({
          preferred_size: size.trim() || null,
          preferred_colors: colors.split(/[،,]/).map((c) => c.trim()).filter(Boolean),
          occasions: occasions.split(/[،,]/).map((o) => o.trim()).filter(Boolean),
        }),
      });
      await load();
    } catch (e) {
      setError(e?.message || L("تعذّر حفظ ملف العميل.", "Could not save the customer profile."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex w-full flex-col gap-3">
      <PageHeader
        title={L("مركز الموافقات وملف العميل", "Consent centre and customer profile")}
        subtitle={L(
          "موافقة العميل مسجلة لكل غرض على حدة، وسحبها مسجل أيضًا لا حذف. ولا يُحفظ مقاس العميل وألوانه ومناسباته إلا بموافقة تخصيص سارية، وتُمحى عند سحبها.",
          "Consent is recorded per purpose, and revocation is recorded too, never deleted. Size, colours and occasions are held only under a live personalization consent and erased when it is revoked."
        )}
      />
      <CustomerValueNav />
      <ErrorNote error={error} />

      <SectionCard title={L("اختر العميل", "Choose the customer")}>
        <CustomerPicker value={customer} onChange={setCustomer} />
      </SectionCard>

      {centre && (
        <SectionCard title={L("موافقات العميل", "Customer consents")}>
          <ul className="flex flex-col divide-y divide-dashed divide-border">
            {centre.purposes.map((row) => (
              <li key={row.purpose} className="flex flex-wrap items-center gap-3 py-3 text-[13px]">
                <span className="min-w-0 flex-1 font-medium">
                  {L(...(PURPOSE[row.purpose] || [row.purpose, row.purpose]))}
                </span>
                <Badge tone={row.granted ? "success" : "muted"}>
                  {row.granted ? L("موافقة سارية", "Granted") : L("لا موافقة", "Not granted")}
                </Badge>
                {row.granted ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => revoke(row.purpose)}
                    className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-destructive hover:text-destructive disabled:opacity-50"
                  >
                    {L("سحب الموافقة", "Revoke")}
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => grant(row.purpose)}
                    className="rounded-lg border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:border-primary disabled:opacity-50"
                  >
                    {L("تسجيل موافقة", "Record consent")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </SectionCard>
      )}

      {centre && (
        <SectionCard title={L("ملف العميل: المقاس والألوان والمناسبات", "Customer profile: size, colours, occasions")}>
          {!personalizationGranted ? (
            <p className="text-[13px] text-muted-foreground">
              {L(
                "لا توجد موافقة تخصيص سارية لهذا العميل، فلا يُحفظ له ملف مقاس أو ألوان أو مناسبات. سجّل الموافقة أولًا إن منحها العميل.",
                "This customer has no live personalization consent, so no size, colour or occasion profile is held. Record the consent first if the customer grants it."
              )}
            </p>
          ) : (
            <div className="flex flex-col gap-3">
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="block text-[12.5px] font-medium">
                  {L("المقاس المفضل", "Preferred size")}
                  <input value={size} maxLength={15} onChange={(e) => setSize(e.target.value)} placeholder="M" className={`${inputClass} mt-1.5`} />
                </label>
                <label className="block text-[12.5px] font-medium">
                  {L("الألوان المفضلة (يفصل بينها بفاصلة)", "Preferred colours (comma-separated)")}
                  <input value={colors} onChange={(e) => setColors(e.target.value)} placeholder={L("أسود، بيج", "Black, beige")} className={`${inputClass} mt-1.5`} />
                </label>
                <label className="block text-[12.5px] font-medium">
                  {L("المناسبات (يفصل بينها بفاصلة)", "Occasions (comma-separated)")}
                  <input value={occasions} onChange={(e) => setOccasions(e.target.value)} placeholder={L("عمل، سهرة", "Work, evening")} className={`${inputClass} mt-1.5`} />
                </label>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={saveProfile}
                className="self-start rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground disabled:opacity-50"
              >
                {L("حفظ الملف", "Save profile")}
              </button>
            </div>
          )}
        </SectionCard>
      )}
    </div>
  );
}
