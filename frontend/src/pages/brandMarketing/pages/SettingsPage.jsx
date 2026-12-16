import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import {
  DataState, EmptyLine, GRANT_AR, Page, Pill, Section, ShadowNote, ar,
  btnGhost, btnPrimary, cardCls, channelAr, errorAr, useMarketingData,
} from "../shared";

const FLAG_AR = {
  workspace_mode: "وضع مساحة التسويق",
  publish_gate: "بوابة النشر",
  media_readiness: "قياس جاهزية الصور",
  catalog_events_enabled: "أحداث الكتالوج",
  activation: "التفعيل",
};
const FLAG_VALUE_AR = {
  shadow: "تجريبي", on: "يعمل", off: "مغلق", true: "يعمل", false: "مغلق",
};
const MERCHANT_ONLY_AR = {
  approve: "الموافقة", publish: "النشر", schedule: "الجدولة",
  upgrade_autonomy: "ترقية الاستقلالية", link_account: "ربط حساب",
};

/**
 * إعدادات التسويق — D settings read model + the existing merchant-screen
 * writes (grants, autonomy). Autonomy is inert until separately
 * activated: in shadow its controls are honestly disabled, and the
 * assistant/chat can never change grants, autonomy, or linking.
 */
export default function SettingsPage({ workspace, enabled }) {
  const settings = useMarketingData("/marketing/workspace/settings", { enabled });
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [stepUp, setStepUp] = React.useState(null);
  const data = settings.data;
  const mode = data?.mode || workspace?.mode;
  const autonomy = data?.autonomy || {};
  const autonomyLocked = mode !== "on" || autonomy.effective === false;

  const act = async (fn) => {
    if (!enabled || busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      await settings.reload();
    } catch (e) {
      setError(errorAr(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page title="إعدادات التسويق" subtitle="صلاحيات المساعد والاستقلالية وحالة التفعيل.">
      <ShadowNote mode={mode} />
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      <DataState state={settings.state} error={settings.error} onRetry={settings.reload}
        emptyText="لا توجد إعدادات بعد.">
        {data ? (
          <>
            <Section title="صلاحيات المساعد">
              <div className={cardCls}>
                <p className="text-sm text-muted-foreground">
                  اسحب أي صلاحية وسيُرفض المساعد فورًا ويُسجَّل الرفض. الموافقة
                  والنشر والجدولة وترقية الاستقلالية غير قابلة للمنح أصلًا.
                </p>
                {(data.grants || []).length === 0 ? (
                  <EmptyLine>لا توجد صلاحيات مساعد مسجلة بعد.</EmptyLine>
                ) : null}
                {(data.grants || []).map(({ capability, granted }) => (
                  <div key={capability} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border p-3 text-sm">
                    <span className="text-foreground">{GRANT_AR[capability] || "صلاحية مسجلة"}</span>
                    <button type="button" className={granted ? btnGhost : btnPrimary}
                      disabled={busy} aria-pressed={granted}
                      onClick={() => act(() => api(
                        "/marketing/workspace/accounts/assistant-grants",
                        { method: "POST", body: { capability, granted: !granted } }))}>
                      {granted ? "مسموحة — سحبها" : "مسحوبة — إعادتها"}
                    </button>
                  </div>
                ))}
              </div>
            </Section>

            <Section title="الاستقلالية">
              <div className={cardCls}>
                <h3 className="font-semibold text-foreground">
                  المستوى الحالي: {autonomy.label_ar || ar(autonomy.code)}
                </h3>
                {/* When locked, the locked note below already says
                    this verbatim; showing both was a repeated
                    warning under the page's ShadowNote. */}
                {!autonomyLocked && autonomy.inert_reason_ar ? (
                  <p className="text-sm text-muted-foreground">{autonomy.inert_reason_ar}</p>
                ) : null}
                {autonomy.upgrade_rule ? (
                  <p className="text-sm text-muted-foreground">{autonomy.upgrade_rule}</p>
                ) : null}
                {(autonomy.levels || []).length > 0 ? (
                <div
                  className="flex flex-wrap gap-2"
                  role="radiogroup"
                  aria-label="مستوى الاستقلالية"
                >
                  {(autonomy.levels || []).map((l) => {
                    const current = l.level === autonomy.level;
                    return (
                      <button
                        key={l.level}
                        type="button"
                        role="radio"
                        aria-checked={current}
                        disabled
                        className={`min-h-11 rounded-xl border px-3 py-2 text-start text-sm ${
                          current
                            ? "border-foreground/50 bg-surface font-semibold text-foreground"
                            : "border-border text-muted-foreground opacity-70"
                        }`}
                      >
                        {l.label_ar}
                        {current ? " (الحالي)" : ""}
                      </button>
                    );
                  })}
                </div>
                ) : null}
                {autonomyLocked ? (
                  <p className="text-sm text-muted-foreground" role="note">
                    تغيير الاستقلالية مغلق الآن — المستوى محفوظ كتفضيل ولم
                    يُنفَّذ فعليًا بعد، وكل منشور يمر على موافقتك.
                  </p>
                ) : stepUp !== null ? (
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-sm" role="alert">
                    <p>تأكيد ترقية الاستقلالية إلى المستوى التالي؟ هذه خطوة واحدة وتُسجَّل باسمك.</p>
                    <button type="button" className={btnPrimary} disabled={busy}
                      onClick={() => {
                        const level = stepUp;
                        setStepUp(null);
                        act(() => api("/marketing/workspace/accounts/autonomy",
                          { method: "POST", body: { level, step_up_confirmed: true } }));
                      }}>
                      أكّد الترقية
                    </button>
                    <button type="button" className={btnGhost} onClick={() => setStepUp(null)}>إلغاء</button>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {autonomy.level < 3 ? (
                      <button type="button" className={btnPrimary} disabled={busy}
                        onClick={() => setStepUp(autonomy.level + 1)}>
                        ترقية الاستقلالية خطوة
                      </button>
                    ) : null}
                    {autonomy.level > 0 ? (
                      <button type="button" className={btnGhost} disabled={busy}
                        onClick={() => act(() => api("/marketing/workspace/accounts/autonomy",
                          { method: "POST", body: { level: autonomy.level - 1, step_up_confirmed: false } }))}>
                        خفض الاستقلالية فورًا
                      </button>
                    ) : null}
                  </div>
                )}
              </div>
            </Section>

            <Section title="القنوات والربط">
              <div className={cardCls}>
                {(data.channels || []).length === 0 ? (
                  <EmptyLine>لا توجد قنوات مسجلة بعد.</EmptyLine>
                ) : null}
                {(data.channels || []).map((c) => (
                  <p key={c.platform} className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-medium text-foreground">{channelAr(c.platform)}</span>
                    <Pill tone={c.connected ? "ok" : "muted"}>{c.connected ? "مرتبط" : "غير مرتبط"}</Pill>
                    {c.display_name ? <span dir="auto" className="text-muted-foreground">{c.display_name}</span> : null}
                    <span className="text-muted-foreground">
                      {c.can_publish_now ? "يمكنه النشر الآن" : "النشر غير متاح الآن"}
                    </span>
                  </p>
                ))}
                <p className="text-sm text-muted-foreground">
                  {data.linking?.note_ar || "ربط الحسابات من إعدادات القنوات العامة فقط."}
                </p>
                <Link className={btnGhost} to={data.linking?.route || "/settings/channels"}>
                  إعدادات القنوات
                </Link>
              </div>
            </Section>

            <Section title="حالة التفعيل">
              {Object.entries(data.flags || {}).filter(([key]) => FLAG_AR[key]).length === 0 ? (
                <EmptyLine>لا توجد حالة تفعيل مسجلة بعد.</EmptyLine>
              ) : (
                <ul className="space-y-1 text-sm text-foreground">
                  {Object.entries(data.flags || {})
                    .filter(([key]) => FLAG_AR[key])
                    .map(([key, value]) => (
                      <li key={key} className="flex flex-wrap items-center gap-2">
                        <span>{FLAG_AR[key]}</span>
                        <Pill>{FLAG_VALUE_AR[String(value)] || "حالة مسجلة"}</Pill>
                      </li>
                    ))}
                </ul>
              )}
              {(data.merchant_screen_only || []).length > 0 ? (
                <p className="text-sm text-muted-foreground">
                  من شاشة التاجر فقط:{" "}
                  {data.merchant_screen_only.map((a) => MERCHANT_ONLY_AR[a] || "إجراء").join("، ")}.
                  لا يستطيع المساعد والمحادثة تنفيذها.
                </p>
              ) : null}
            </Section>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
