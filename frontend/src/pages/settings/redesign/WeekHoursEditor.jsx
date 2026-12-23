/**
 * WeekHoursEditor — 7 structured days (open/closed + from–to), the
 * Shopify/Square pattern, shared by shop hours and branch hours.
 * "انسخ مواعيد أول يوم مفتوح لكل الأيام" is the copy-to-all convenience.
 */
import React from "react";
import { WEEK_DAYS } from "./workingHours";
import { useOptionalT } from "@/lib/i18n";
import { SettingsButton } from "@/components/settings/ui";

export function WeekHoursEditor({ week, onChange, idPrefix }) {
  const t = useOptionalT();
  const dayName = (d) => t(`rd.day.${d.key}`, d.ar);
  const [undoWeek, setUndoWeek] = React.useState(null);
  const setDay = (key, change) => {
    setUndoWeek(null);
    onChange({ ...week, [key]: { ...week[key], ...change } });
  };

  const firstOpen = WEEK_DAYS.find((d) => !week[d.key].closed && week[d.key].open && week[d.key].close);
  const copyToAll = () => {
    if (!firstOpen) return;
    setUndoWeek(week);
    const source = week[firstOpen.key];
    const next = {};
    for (const d of WEEK_DAYS) next[d.key] = week[d.key].closed ? week[d.key] : { ...source };
    onChange(next);
  };

  return (
    <div>
      {WEEK_DAYS.map((d) => (
        <div
          key={d.key}
          className="rs-hours-row"
        >
          <span className="rs-hours-day">{dayName(d)}</span>
          <label className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
            <span className="rs-switch">
              <input
                type="checkbox"
                role="switch"
                aria-label={dayName(d)}
                id={`${idPrefix}-${d.key}-open`}
                checked={!week[d.key].closed}
                onChange={(e) => setDay(d.key, { closed: !e.target.checked })}
              />
            </span>
            <span className={`rs-state-txt ${week[d.key].closed ? "off" : "on"}`}>{week[d.key].closed ? t("rd.common.closed", "مغلق") : t("rd.common.open", "مفتوح")}</span>
          </label>
          {!week[d.key].closed && (
            <span className="rs-hours-times">
              <input
                type="time"
                dir="ltr"
                aria-label={t("rd.common.dayOpen", { _fallback: "{day} — وقت الفتح", day: dayName(d) })}
                value={week[d.key].open}
                onChange={(e) => setDay(d.key, { open: e.target.value })}
                className="rs-inline-input-sm tabular-nums"
              />
              <span className="text-muted-foreground">{t("rd.common.to", "إلى")}</span>
              {week[d.key].close && week[d.key].open && week[d.key].close < week[d.key].open ? (
                <span className="text-[11.5px] text-muted-foreground">{t("rd.common.afterMidnight", "بعد منتصف الليل")}</span>
              ) : null}
              <input
                type="time"
                dir="ltr"
                aria-label={t("rd.common.dayClose", { _fallback: "{day} — وقت الإغلاق", day: dayName(d) })}
                value={week[d.key].close}
                onChange={(e) => setDay(d.key, { close: e.target.value })}
                className="rs-inline-input-sm tabular-nums"
              />
            </span>
          )}
        </div>
      ))}
      {firstOpen ? (
        <div className="rs-add-bar">
          <SettingsButton type="button" variant="quiet" onClick={copyToAll}>
            {t("rd.common.copyHours", { _fallback: "انسخ مواعيد {day} لكل الأيام المفتوحة", day: dayName(firstOpen) })}
          </SettingsButton>
          {undoWeek ? (
            <SettingsButton type="button" variant="quiet" className="ms-3"
              onClick={() => { onChange(undoWeek); setUndoWeek(null); }}>
              {t("rd.common.undo", "تراجع")}
            </SettingsButton>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default WeekHoursEditor;
