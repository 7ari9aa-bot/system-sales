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
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell from "@/components/settings/SettingsShell";
import { SettingsNotice } from "@/components/settings/ui";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { SectionRail, SettingsEmptyState } from "@/components/settings/redesign/SettingsPrimitives";

/** Read the workspace's settings-change history, newest first. */
export async function loadActivity(apiFn) {
  return apiFn("/settings/history?limit=50");
}

/** A stored value in plain Arabic words — never raw JSON (HAMED live
 * verdict: activity showed raw JSON). Objects read as «المفتاح: القيمة»
 * pairs, lists join with «،», booleans as on/off, null as "—". */
export function humanizeHistoryValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (value === true) return "مفعّل";
  if (value === false) return "متوقف";
  if (Array.isArray(value)) {
    return value.length ? value.map((v) => humanizeHistoryValue(v)).join("، ") : "فاضية";
  }
  if (typeof value === "object") {
    const parts = Object.entries(value)
      .filter(([, v]) => v !== null && v !== undefined && v !== "")
      .map(([k, v]) => `${activityKeyLabel(k)}: ${humanizeHistoryValue(v)}`);
    return parts.length ? parts.join("، ") : "—";
  }
  if (typeof value === "number") return String(Number(value.toFixed(4)));
  return String(value);
}

const KEY_PREFIX_LABELS_AR = [
  ["settings.agents", "إعدادات الوكيل"],
  ["settings.analytics", "إعدادات وكيل التحليلات"],
  ["customer_agent", "وكيل العملاء"],
  ["analytics_agent", "وكيل التحليلات"],
  ["agent", "الوكيل"],
  ["voice", "الصوت"],
  ["notifications", "التنبيهات"],
];

/** Arabic name for a history key with no registry definition — never a
 * raw English code in the owner's log (Luna live review). */
export function activityKeyLabel(key) {
  if (!key) return "—";
  const hit = KEY_PREFIX_LABELS_AR.find(([prefix]) => key === prefix || key.startsWith(`${prefix}.`));
  return hit ? hit[1] : "إعداد في النظام";
}

/** One history row as a plain sentence. `labelAr` is the registry's Arabic
 * label for the key (null when the key has no definition). */
export function activitySentence(entry, labelAr) {
  const label = labelAr || activityKeyLabel(entry?.key);
  const oldValue = humanizeHistoryValue(entry?.old_value);
  const newValue = humanizeHistoryValue(entry?.new_value);
  const actor = entry?.changed_by_name ? `${entry.changed_by_name}: ` : "";
  if (entry?.action === "reset") {
    return `${actor}رجّع «${label}» للقيمة الافتراضية (كانت ${oldValue})`;
  }
  return `${actor}غيّر «${label}» من ${oldValue} إلى ${newValue}`;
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

export function ActivitySettings() {
  const t = useT();
  const { access } = useSettingsAccess();
  const [rows, setRows] = React.useState(null);
  const [labels, setLabels] = React.useState({});
  const [error, setError] = React.useState("");

  const isOwner = access?.roleCode === "owner";

  React.useEffect(() => {
    let alive = true;
    Promise.all([
      loadActivity(api),
      api("/settings/definitions").catch(() => []),
    ])
      .then(([history, defs]) => {
        if (!alive) return;
        setRows(Array.isArray(history) ? history : []);
        const map = {};
        for (const def of Array.isArray(defs) ? defs : []) {
          map[def.key] = def.label_ar || def.label_en || def.key;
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
  }, []);

  return (
    <SettingsShell title={t("rd.activity.title")} subtitle={t("rd.activity.desc")}>
      {!isOwner ? (
        <SectionRail title="سجل النشاط" desc="تغييرات الإعدادات الأخيرة.">
          <SettingsEmptyState title={t("rd.activity.ownerOnly")} />
        </SectionRail>
      ) : (
        <SectionRail title="آخر التغييرات" desc="مين غيّر إيه في الإعدادات، من الأحدث للأقدم.">
        <div data-testid="rd-activity-list">
          {error && <SettingsNotice tone="error" className="mb-3">{error}</SettingsNotice>}
          {rows === null ? (
            <p role="status" className="break-words px-4 py-3 text-[13px] leading-6 text-muted-foreground">{t("settings.data.loading")}</p>
          ) : rows.length === 0 ? (
            <SettingsEmptyState title={t("rd.activity.empty")} desc="أي تغيير في الإعدادات هيظهر هنا." />
          ) : (
            <ul className="divide-y divide-border">
              {rows.map((row) => (
                <li key={row.id || `${row.key}-${row.created_at}`} className="grid items-baseline gap-x-6 gap-y-0.5 px-4 py-2 min-h-[46px] sm:grid-cols-[minmax(0,1fr)_auto] sm:justify-start">
                  <p className="text-[13.5px] leading-6">
                    {activitySentence(row, labels[row.key])}
                  </p>
                  <p className="shrink-0 text-[12px] text-muted-foreground">
                    {dayName(row.created_at, "ar")}
                  </p>
                </li>
              ))}
            </ul>
          )}
          <p className="px-4 py-3 text-[12px] leading-relaxed text-muted-foreground">
            {t("rd.activity.note")}
          </p>
        </div>
        </SectionRail>
      )}
    </SettingsShell>
  );
}

export default ActivitySettings;
