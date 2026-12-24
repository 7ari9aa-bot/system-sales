/**
 * WhatsApp platform: quality/limit/analytics, Calling settings, Groups,
 * Marketing Messages and Direct Send.
 *
 * Shape follows real WhatsApp: Business-tools Statistics is plain list
 * rows (sent/delivered/read/received), quality is a coloured dot with a
 * word, and gated features state Meta's reason in the row itself instead
 * of a dead button. No KPI cards, no invented charts.
 */
import React, { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingsButton, SettingsNotice, Field } from "@/components/settings/ui";

const K = "rd.channels.whatsapp.platform.";
const QUALITY = { GREEN: "#00a884", YELLOW: "#f0b90b", RED: "#ea0038" };

export function qualityDot(rating) {
  return QUALITY[String(rating || "").toUpperCase()] || "#8696a0";
}

function Row({ label, value, dot }) {
  return (
    <div className="flex items-center justify-between gap-4 border-b border-[#e9edef] py-2.5 last:border-0">
      <span className="text-[15px] text-[#111b21]">{label}</span>
      <span className="flex items-center gap-2 text-[14px] text-[#667781]">
        {dot ? <span aria-hidden className="h-2.5 w-2.5 rounded-full" style={{ background: dot }} /> : null}
        {value}
      </span>
    </div>
  );
}

export default function WhatsAppPlatform({ whatsappConnected }) {
  const t = useT();
  const [health, setHealth] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [groups, setGroups] = useState([]);
  const [notice, setNotice] = useState(null);
  const [groupSubject, setGroupSubject] = useState("");
  const [sendTo, setSendTo] = useState("");
  const [templateName, setTemplateName] = useState("");
  const [directText, setDirectText] = useState("");

  const load = useCallback(async () => {
    try {
      const [h, a, g] = await Promise.all([
        api("/whatsapp/platform/health"),
        api("/whatsapp/platform/analytics?days=30"),
        api("/whatsapp/groups"),
      ]);
      setHealth(h);
      setAnalytics(a);
      setGroups(g.data || []);
    } catch (e) {
      setNotice({ tone: "error", text: e?.message || t(`${K}loadError`) });
    }
  }, [t]);

  useEffect(() => {
    if (whatsappConnected) void load();
  }, [whatsappConnected, load]);

  if (!whatsappConnected) return null;
  const gates = health?.eligibility || {};
  const phone = health?.phone || {};
  const limit = health?.account?.whatsapp_business_manager_messaging_limit;
  const stored = analytics?.stored_pricing || [];
  const act = async (fn, okKey) => {
    setNotice(null);
    try {
      await fn();
      setNotice({ tone: "success", text: t(okKey) });
      await load();
    } catch (e) {
      setNotice({ tone: "error", text: e?.message || t(`${K}loadError`) });
    }
  };

  return (
    <div className="mt-4 border-t border-border/60 pt-3" data-testid="rd-wa-platform">
      <h3 className="text-[15px] font-semibold text-[#008069]">{t(`${K}title`)}</h3>
      {notice && <SettingsNotice tone={notice.tone}>{notice.text}</SettingsNotice>}
      <div className="mt-2 rounded-lg bg-white px-4 py-1">
        <Row label={t(`${K}number`)} value={phone.display_phone_number || "—"} />
        <Row
          label={t(`${K}quality`)}
          value={t(`${K}quality.${String(phone.quality_rating || "unknown").toLowerCase()}`)}
          dot={qualityDot(phone.quality_rating)}
        />
        <Row label={t(`${K}limit`)} value={limit == null ? "—" : Number(limit) < 0 ? t(`${K}unlimited`) : String(limit)} />
        {stored.map((row) => (
          <Row
            key={row.category}
            label={`${t(`${K}messages`)} · ${row.category}`}
            value={`${row.messages} (${row.billable} ${t(`${K}billable`)})`}
          />
        ))}
        <Row label={t(`${K}callsInbound`)} value={gates.calls_inbound?.available ? t(`${K}available`) : t(`${K}reason.coexistence`)} />
        <Row label={t(`${K}callsOutbound`)} value={gates.calls_outbound?.available ? t(`${K}available`) : t(`${K}reason.${gates.calls_outbound?.reason || "region"}`)} />
        <Row label={t(`${K}groups`)} value={gates.groups?.available ? t(`${K}available`) : t(`${K}reason.${gates.groups?.reason || "oba_required"}`)} />
        <Row label={t(`${K}marketing`)} value={gates.marketing_messages?.available ? t(`${K}available`) : t(`${K}reason.onboarding_required`)} />
        <Row label={t(`${K}directSend`)} value={gates.direct_send?.available ? t(`${K}available`) : t(`${K}reason.limit_100k_required`)} />
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        <SettingsButton type="button" size="sm" disabled={!gates.calls_inbound?.available}
          onClick={() => act(() => api("/whatsapp/calls/settings", { method: "PUT", body: { status: "ENABLED", callback_permission_status: "ENABLED" } }), `${K}callsOn`)}>
          {t(`${K}enableCalls`)}
        </SettingsButton>
        <SettingsButton type="button" size="sm" variant="secondary"
          onClick={() => act(() => api("/whatsapp/calls/settings", { method: "PUT", body: { status: "DISABLED" } }), `${K}callsOff`)}>
          {t(`${K}disableCalls`)}
        </SettingsButton>
      </div>

      <div className="mt-4 grid gap-3">
        <Field label={t(`${K}groupSubject`)} htmlFor="wa-group-subject">
          <input id="wa-group-subject" value={groupSubject} maxLength={100}
            onChange={(e) => setGroupSubject(e.target.value)} />
        </Field>
        <SettingsButton type="button" size="sm" disabled={!gates.groups?.available || !groupSubject.trim()}
          onClick={() => act(() => api("/whatsapp/groups", { method: "POST", body: { subject: groupSubject } }), `${K}groupCreated`)}>
          {t(`${K}createGroup`)}
        </SettingsButton>
        {groups.map((g) => (
          <Row key={g.id} label={g.subject || g.id} value={`${g.participants_count ?? ""} ${t(`${K}participants`)}`} />
        ))}
        <Field label={t(`${K}sendTo`)} htmlFor="wa-send-to">
          <input id="wa-send-to" value={sendTo} onChange={(e) => setSendTo(e.target.value)} dir="ltr" />
        </Field>
        <Field label={t(`${K}templateName`)} htmlFor="wa-template-name">
          <input id="wa-template-name" value={templateName} onChange={(e) => setTemplateName(e.target.value)} dir="ltr" />
        </Field>
        <SettingsButton type="button" size="sm" disabled={!gates.marketing_messages?.available || !sendTo || !templateName}
          onClick={() => act(() => api("/whatsapp/marketing-messages/send", { method: "POST", body: { to: sendTo, template_name: templateName, language: "ar" } }), `${K}sent`)}>
          {t(`${K}sendMarketing`)}
        </SettingsButton>
        <Field label={t(`${K}directText`)} htmlFor="wa-direct-text">
          <input id="wa-direct-text" value={directText} onChange={(e) => setDirectText(e.target.value)} />
        </Field>
        <SettingsButton type="button" size="sm" disabled={!gates.direct_send?.available || !sendTo || !directText.trim()}
          onClick={() => act(() => api("/whatsapp/direct-send", { method: "POST", body: { to: sendTo, category: "utility", text: directText } }), `${K}sent`)}>
          {t(`${K}sendDirect`)}
        </SettingsButton>
      </div>
    </div>
  );
}
