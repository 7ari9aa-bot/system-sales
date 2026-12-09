/**
 * WeekHoursEditor — 7 structured days (open/closed + from–to), the
 * Shopify/Square pattern, shared by shop hours and branch hours.
 * "انسخ مواعيد أول يوم مفتوح لكل الأيام" is the copy-to-all convenience.
 */
import React from "react";
import { WEEK_DAYS } from "./workingHours";
import { useOptionalT } from "@/lib/i18n";

export function WeekHoursEditor({ week, onChange, idPrefix }) {
  const t = useOptionalT();
  const dayName = (d) => t(`rd.day.${d.key}`, d.ar);
  const setDay = (key, change) =>
    onChange({ ...week, [key]: { ...week[key], ...change } });

  const [undoWeek, setUndoWeek] = React.useState(null);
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
    <div className="grid lg:grid-cols-2">
      {WEEK_DAYS.map((d) => (
        <div
          key={d.key}
          className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5 text-[13px] last:border-b-0"
        >
          <span className="w-[5.75rem] shrink-0 font-medium">{dayName(d)}</span>
          <label className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
            <span className="rs-switch">
              <input
                type="checkbox"
                role="switch"
                id={`${idPrefix}-${d.key}-open`}
                checked={!week[d.key].closed}
                onChange={(e) => setDay(d.key, { closed: !e.target.checked })}
              />
            </span>
            {week[d.key].closed ? t("rd.common.closed", "مغلق") : t("rd.common.open", "مفتوح")}
          </label>
          {!week[d.key].closed && (
            <>
              <input
                type="time"
                dir="ltr"
                aria-label={t("rd.common.dayOpen", { _fallback: "{day} — وقت الفتح", day: dayName(d) })}
                value={week[d.key].open}
                onChange={(e) => setDay(d.key, { open: e.target.value })}
                className="h-[34px] rounded-md border border-border bg-background px-1.5 text-[12.5px]"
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
                className="h-[34px] rounded-md border border-border bg-background px-1.5 text-[12.5px]"
              />
            </>
          )}
        </div>
      ))}
      {firstOpen ? (
        <div className="px-4 py-2 lg:col-span-2">
          <button
            type="button"
            onClick={copyToAll}
            className="text-[12.5px] font-semibold text-primary underline"
          >
            {t("rd.common.copyHours", { _fallback: "انسخ مواعيد {day} لكل الأيام المفتوحة", day: dayName(firstOpen) })}
          </button>
          {undoWeek ? (
            <button type="button" className="ms-3 text-[12.5px] font-semibold text-primary underline"
              onClick={() => { onChange(undoWeek); setUndoWeek(null); }}>
              {t("rd.common.undo", "تراجع")}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default WeekHoursEditor;
