import React from "react";
import { bm, useBmLang } from "../i18n";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import {
  DataState, EmptyLine, grantAr, Page, Pill, Section, ShadowNote, ar,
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
const FLAG_EN = {
  workspace_mode: "Marketing workspace mode",
  publish_gate: "Publishing gate",
  media_readiness: "Image readiness measurement",
  catalog_events_enabled: "Catalog events",
  activation: "Activation",
};
const FLAG_VALUE_EN = {
  shadow: "Trial", on: "On", off: "Closed", true: "On", false: "Closed",
};
const MERCHANT_ONLY_EN = {
  approve: "Approval", publish: "Publishing", schedule: "Scheduling",
  upgrade_autonomy: "Upgrade autonomy", link_account: "Link an account",
};

/**
 * إعدادات التسويق — D settings read model + the existing merchant-screen
 * writes (grants, autonomy). Autonomy is inert until separately
 * activated: in shadow its controls are honestly disabled, and the
 * assistant/chat can never change grants, autonomy, or linking.
 */
export default function SettingsPage({ workspace, enabled }) {
  const lang = useBmLang();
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
      setError(errorAr(e, undefined, lang));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Page title={bm(lang, "إعدادات التسويق", "Marketing settings")} subtitle={bm(lang, "صلاحيات المساعد والاستقلالية وحالة التفعيل.", "Assistant permissions, autonomy and activation status.")}>
      <ShadowNote mode={mode} />
      {error ? <p className="text-sm text-destructive" role="alert">{error}</p> : null}
      <DataState state={settings.state} error={settings.error} onRetry={settings.reload}
        emptyText={bm(lang, "لا توجد إعدادات بعد.", "No settings yet.")}>
        {data ? (
          <>
            <Section title={bm(lang, "صلاحيات المساعد", "Assistant permissions")}>
              <div className={cardCls}>
                <p className="text-sm text-muted-foreground">
{bm(lang, "اسحب أي صلاحية وسيُرفض المساعد فورًا ويُسجَّل الرفض. الموافقة والنشر والجدولة وترقية الاستقلالية غير قابلة للمنح أصلًا.", "Revoke any permission and the assistant is refused immediately, with the refusal recorded. Approval, publishing, scheduling and autonomy upgrades cannot be granted at all.")}
</p>
                {(data.grants || []).length === 0 ? (
                  <EmptyLine>{bm(lang, "لا توجد صلاحيات مساعد مسجلة بعد.", "No assistant permissions recorded yet.")}</EmptyLine>
                ) : null}
                {(data.grants || []).map(({ capability, granted }) => (
                  <div key={capability} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border p-3 text-sm">
                    <span className="text-foreground">{grantAr(capability, lang) || bm(lang, "صلاحية مسجلة", "Recorded permission")}</span>
                    <button type="button" className={granted ? btnGhost : btnPrimary}
                      disabled={busy} aria-pressed={granted}
                      onClick={() => act(() => api(
                        "/marketing/workspace/accounts/assistant-grants",
                        { method: "POST", body: { capability, granted: !granted } }))}>
                      {granted ? bm(lang, "مسموحة — سحبها", "Allowed — revoke it") : bm(lang, "مسحوبة — إعادتها", "Revoked — restore it")}
                    </button>
                  </div>
                ))}
              </div>
            </Section>

            <Section title={bm(lang, "الاستقلالية", "Autonomy")}>
              <div className={cardCls}>
                <h3 className="font-semibold text-foreground">
{bm(lang, "المستوى الحالي:", "Current level:")} {autonomy.label_ar || ar(autonomy.code, lang)}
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
                  aria-label={bm(lang, "مستوى الاستقلالية", "Autonomy level")}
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
                        {current ? bm(lang, " (الحالي)", " (current)") : ""}
                      </button>
                    );
                  })}
                </div>
                ) : null}
                {autonomyLocked ? (
                  <p className="text-sm text-muted-foreground" role="note">
{bm(lang, "تغيير الاستقلالية مغلق الآن — المستوى محفوظ كتفضيل ولم يُنفَّذ فعليًا بعد، وكل منشور يمر على موافقتك.", "Changing autonomy is closed now — the level is saved as a preference and not actually applied yet, and every post passes your approval.")}
</p>
                ) : stepUp !== null ? (
                  <div className="flex flex-wrap items-center gap-2 rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm" role="alert">
                    <p>{bm(lang, "تأكيد ترقية الاستقلالية إلى المستوى التالي؟ هذه خطوة واحدة وتُسجَّل باسمك.", "Confirm upgrading autonomy to the next level? This is one step and is recorded in your name.")}</p>
                    <button type="button" className={btnPrimary} disabled={busy}
                      onClick={() => {
                        const level = stepUp;
                        setStepUp(null);
                        act(() => api("/marketing/workspace/accounts/autonomy",
                          { method: "POST", body: { level, step_up_confirmed: true } }));
                      }}>
{bm(lang, "أكّد الترقية", "Confirm the upgrade")}
</button>
                    <button type="button" className={btnGhost} onClick={() => setStepUp(null)}>{bm(lang, "إلغاء", "Cancel")}</button>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {autonomy.level < 3 ? (
                      <button type="button" className={btnPrimary} disabled={busy}
                        onClick={() => setStepUp(autonomy.level + 1)}>
{bm(lang, "ترقية الاستقلالية خطوة", "Upgrade autonomy one step")}
</button>
                    ) : null}
                    {autonomy.level > 0 ? (
                      <button type="button" className={btnGhost} disabled={busy}
                        onClick={() => act(() => api("/marketing/workspace/accounts/autonomy",
                          { method: "POST", body: { level: autonomy.level - 1, step_up_confirmed: false } }))}>
{bm(lang, "خفض الاستقلالية فورًا", "Lower autonomy immediately")}
</button>
                    ) : null}
                  </div>
                )}
              </div>
            </Section>

            <Section title={bm(lang, "القنوات والربط", "Channels and linking")}>
              <div className={cardCls}>
                {(data.channels || []).length === 0 ? (
                  <EmptyLine>{bm(lang, "لا توجد قنوات مسجلة بعد.", "No channels registered yet.")}</EmptyLine>
                ) : null}
                {(data.channels || []).map((c) => (
                  <p key={c.platform} className="flex flex-wrap items-center gap-2 text-sm">
                    <span className="font-medium text-foreground">{channelAr(c.platform, lang)}</span>
                    <Pill tone={c.connected ? "ok" : "muted"}>{c.connected ? bm(lang, "مرتبط", "Connected") : bm(lang, "غير مرتبط", "Not connected")}</Pill>
                    {c.display_name ? <span dir="auto" className="text-muted-foreground">{c.display_name}</span> : null}
                    <span className="text-muted-foreground">
                      {c.can_publish_now ? bm(lang, "يمكنه النشر الآن", "Can publish now") : bm(lang, "النشر غير متاح الآن", "Publishing is not available now")}
                    </span>
                  </p>
                ))}
                <p className="text-sm text-muted-foreground">
                  {data.linking?.note_ar || bm(lang, "ربط الحسابات من إعدادات القنوات العامة فقط.", "Accounts are linked only from the general channel settings.")}
                </p>
                <Link className={btnGhost} to={data.linking?.route || "/settings/channels"}>
{bm(lang, "إعدادات القنوات", "Channel settings")}
</Link>
              </div>
            </Section>

            <Section title={bm(lang, "حالة التفعيل", "Activation status")}>
              {Object.entries(data.flags || {}).filter(([key]) => FLAG_AR[key]).length === 0 ? (
                <EmptyLine>{bm(lang, "لا توجد حالة تفعيل مسجلة بعد.", "No activation status recorded yet.")}</EmptyLine>
              ) : (
                <ul className="space-y-1 text-sm text-foreground">
                  {Object.entries(data.flags || {})
                    .filter(([key]) => FLAG_AR[key])
                    .map(([key, value]) => (
                      <li key={key} className="flex flex-wrap items-center gap-2">
                        <span>{(lang === "en" ? FLAG_EN : FLAG_AR)[key]}</span>
                        <Pill>{(lang === "en" ? FLAG_VALUE_EN : FLAG_VALUE_AR)[String(value)] || bm(lang, "حالة مسجلة", "Recorded status")}</Pill>
                      </li>
                    ))}
                </ul>
              )}
              {(data.merchant_screen_only || []).length > 0 ? (
                <p className="text-sm text-muted-foreground">
{bm(lang, "من شاشة التاجر فقط:", "From the merchant screen only:")}{" "}
                  {data.merchant_screen_only.map((a) => (lang === "en" ? MERCHANT_ONLY_EN : MERCHANT_ONLY_AR)[a] || bm(lang, "إجراء", "Action")).join(bm(lang, "، ", ", "))}{bm(lang, ". لا يستطيع المساعد والمحادثة تنفيذها.", ". The assistant and the chat cannot do these.")}
</p>
              ) : null}
            </Section>
          </>
        ) : null}
      </DataState>
    </Page>
  );
}
