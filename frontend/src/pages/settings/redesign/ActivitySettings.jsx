/**
 * Advanced — activity (سجل النشاط).
 *
 * The ONE allowed standalone read-only page (owner-only): a plain-language
 * log of settings changes — «غيّرتِ الضريبة إلى 14% — الثلاثاء» — from GET
 * /settings/history, which merges the tenant trail the redesign pages
 * actually write (POST /settings/bulk) with the workspace trail. It used
 * to read /settings/workspace/history alone and so showed nothing after
 * real changes. Labels come from /settings/definitions so a
 * key reads as its Arabic label, never as a bare code; an unknown key falls
 * back to the key itself rather than rendering blank.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell from "@/components/settings/SettingsShell";
import { SettingsNotice } from "@/components/settings/ui";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { SectionRail, SettingsEmptyState } from "@/components/settings/redesign/SettingsPrimitives";
import { ListFillerRows } from "@/lib/tableDensity";

/** Read the workspace's settings-change history, newest first. */
export async function loadActivity(apiFn, limit = 50) {
  return apiFn(`/settings/history?limit=${limit}`);
}

/** A stored value in plain Arabic words — never raw JSON (HAMED live
 * verdict: activity showed raw JSON). Objects read as «المفتاح: القيمة»
 * pairs, lists join with «،», booleans as on/off, null as "—". */
export function humanizeHistoryValue(value, lang = "ar") {
  if (value === null || value === undefined || value === "") return "—";
  if (value === true) return lang === "en" ? "On" : "مفعّل";
  if (value === false) return lang === "en" ? "Off" : "متوقف";
  if (Array.isArray(value)) {
    return value.length
      ? value.map((v) => humanizeHistoryValue(v, lang)).join(lang === "en" ? ", " : "، ")
      : lang === "en" ? "Empty" : "فاضية";
  }
  if (typeof value === "object") {
    const parts = Object.entries(value)
      .filter(([, v]) => v !== null && v !== undefined && v !== "")
      .map(([k, v]) => `${activityKeyLabel(k, lang)}: ${humanizeHistoryValue(v, lang)}`);
    return parts.length ? parts.join(lang === "en" ? ", " : "، ") : "—";
  }
  if (typeof value === "number") return String(Number(value.toFixed(4)));
  return String(value);
}

const KEY_PREFIX_LABELS = [
  ["settings.agents", "إعدادات الوكيل", "Agent settings"],
  ["settings.analytics", "إعدادات وكيل التحليلات", "Analytics agent settings"],
  ["customer_agent", "وكيل العملاء", "Customer agent"],
  ["analytics_agent", "وكيل التحليلات", "Analytics agent"],
  ["agent", "الوكيل", "Agent"],
  ["voice", "الصوت", "Voice"],
  ["notifications", "التنبيهات", "Notifications"],
];

/** Arabic name for a history key with no registry definition — never a
 * raw English code in the owner's log (Luna live review). */
export function activityKeyLabel(key, lang = "ar") {
  if (!key) return "—";
  const hit = KEY_PREFIX_LABELS.find(([prefix]) => key === prefix || key.startsWith(`${prefix}.`));
  if (hit) return lang === "en" ? hit[2] : hit[1];
  return lang === "en" ? "A system setting" : "إعداد في النظام";
}

/** One history row as a plain sentence. `labelAr` is the registry's Arabic
 * label for the key (null when the key has no definition). */
export function activitySentence(entry, labelAr, lang = "ar") {
  const label = labelAr || activityKeyLabel(entry?.key, lang);
  const oldValue = humanizeHistoryValue(entry?.old_value, lang);
  const newValue = humanizeHistoryValue(entry?.new_value, lang);
  const actor = entry?.changed_by_name ? `${entry.changed_by_name}: ` : "";
  if (entry?.action === "reset") {
    return lang === "en"
      ? `${actor}Reset “${label}” to the default (was ${oldValue})`
      : `${actor}رجّع «${label}» للقيمة الافتراضية (كانت ${oldValue})`;
  }
  return lang === "en"
    ? `${actor}Changed “${label}” from ${oldValue} to ${newValue}`
    : `${actor}غيّر «${label}» من ${oldValue} إلى ${newValue}`;
}

function dayName(iso, lang) {
  try {
    const formatted = new Intl.DateTimeFormat(lang === "ar" ? "ar-EG-u-nu-latn" : "en", {
      weekday: "long",
      day: "numeric",
      month: "long",
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date(iso));
    return lang === "ar" ? `\u2066${formatted}\u2069` : formatted;
  } catch {
    return String(iso || "");
  }
}

export function ActivitySettings({ embedded = false } = {}) {
  const t = useT();
  const { lang } = useI18n();
  const { access, loading: accessLoading } = useSettingsAccess();
  const [rows, setRows] = React.useState(null);
  const [labels, setLabels] = React.useState({});
  const [error, setError] = React.useState("");

  const isOwner = access?.roleCode === "owner";

  const [limit, setLimit] = React.useState(50);
  React.useEffect(() => {
    if (!isOwner) return undefined; // never fetch for a non-owner
    let alive = true;
    Promise.all([
      loadActivity(api, limit),
      api("/settings/definitions").catch(() => []),
    ])
      .then(([history, defs]) => {
        if (!alive) return;
        setRows(Array.isArray(history) ? history : []);
        const map = {};
        for (const def of Array.isArray(defs) ? defs : []) {
          map[def.key] = lang === "en" ? def.label_en || def.label_ar || def.key : def.label_ar || def.label_en || def.key;
        }
        setLabels(map);
      })
      .catch((err) => {
        if (alive) {
          setError(err?.message || "");
          setRows([]);
        }
      });
    return () => {
      alive = false;
    };
  }, [lang, isOwner, limit]);

  const content = (
    <>
      {accessLoading ? (
        <SectionRail title={t("rd.activity.title")} desc={t("rd.adv.activityRecentDesc")}>
          <p role="status" className="px-4 py-3 text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>
        </SectionRail>
      ) : !isOwner ? (
        <SectionRail title={t("rd.activity.title")} desc={t("rd.adv.activityRecentDesc")}>
          <SettingsEmptyState title={t("rd.activity.ownerOnly")} />
        </SectionRail>
      ) : (
        <SectionRail title={t("rd.adv.activityLatest")} desc={t("rd.adv.activityLatestDesc")}>
        <div data-testid="rd-activity-list">
          {error && <SettingsNotice tone="error" className="mb-3">{error}</SettingsNotice>}
          {rows === null ? (
            <p role="status" className="break-words px-2.5 py-1.5 text-[13px] leading-6 text-muted-foreground">{t("settings.data.loading")}</p>
          ) : rows.length === 0 ? (
            <SettingsEmptyState title={t("rd.activity.empty")} desc={t("rd.adv.activityEmptyDesc")} />
          ) : null}
          <ul className="divide-y divide-border overflow-y-auto scroll-slim">
            {(rows ?? []).map((row, index) => (
              <li key={row.id || `${row.key}-${row.created_at}`} className="rs-row">
                <span className="num w-8 shrink-0 text-center text-xs text-muted-foreground">{index + 1}</span>
                <p className="min-w-0 flex-1 text-[13.5px] leading-6">
                  {activitySentence(row, labels[row.key], lang)}
                </p>
                <p className="shrink-0 text-[12px] text-muted-foreground">
                  {dayName(row.created_at, lang)}
                </p>
              </li>
            ))}
            <ListFillerRows rowCount={(rows ?? []).length} asListItem />
          </ul>
          {rows && rows.length >= limit ? (
            <div className="px-4 py-2">
              <button type="button" onClick={() => setLimit((l) => l + 50)} className="text-[13px] font-semibold text-primary underline">
                {t("rd.activity.loadMore", "اعرض أقدم")}
              </button>
            </div>
          ) : null}
          <p className="px-4 py-3 text-[12px] leading-relaxed text-muted-foreground">
            {t("rd.activity.note")}
          </p>
          <p className="px-4 pb-3">
            <Link to="/cashier/activity-log" className="text-[13px] font-semibold text-primary underline">
              {t("cashier.activity.pageTitle", "سجل العمليات")}
            </Link>
          </p>
        </div>
        </SectionRail>
      )}
    </>
  );
  return embedded ? content : (
    <SettingsShell title={t("rd.activity.title")} subtitle={t("rd.activity.desc")}>
      {content}
    </SettingsShell>
  );
}

export default ActivitySettings;
