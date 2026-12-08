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
import { humanizeValue } from "@/components/settings/ui/humanize";

/** Read the workspace's settings-change history, newest first. */
export async function loadActivity(apiFn) {
  return apiFn("/settings/history?limit=50");
}

/** A stored value in plain words: booleans as on/off, null as "—". */
export function humanizeHistoryValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (value === true) return "مفعّل";
  if (value === false) return "متوقف";
  if (typeof value === "object") return humanizeValue(JSON.stringify(value));
  return String(value);
}

/** One history row as a plain sentence. `labelAr` is the registry's Arabic
 * label for the key (null when the key has no definition). */
export function activitySentence(entry, labelAr) {
  const label = labelAr || entry?.key || "—";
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
        <p className="py-4 text-[13px] text-muted-foreground">{t("rd.activity.ownerOnly")}</p>
      ) : (
        <div data-testid="rd-activity-list">
          {error && <SettingsNotice tone="error" className="mb-3">{error}</SettingsNotice>}
          {rows === null ? (
            <p className="py-4 text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>
          ) : rows.length === 0 ? (
            <p className="py-4 text-[13px] text-muted-foreground">{t("rd.activity.empty")}</p>
          ) : (
            <ul className="divide-y divide-border border-b border-border">
              {rows.map((row) => (
                <li key={row.id || `${row.key}-${row.created_at}`} className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-0.5 py-2">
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
          <p className="mt-3 text-[11.5px] leading-relaxed text-muted-foreground">
            {t("rd.activity.note")}
          </p>
        </div>
      )}
    </SettingsShell>
  );
}

export default ActivitySettings;
