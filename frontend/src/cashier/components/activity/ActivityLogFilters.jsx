import { BookmarkPlus, Search } from "lucide-react";
import { useId, useState } from "react";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";
import { Input } from "@/cashier/components/ui/input";
import { Label } from "@/cashier/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/cashier/components/ui/select";
import { FIELD, FIELD_LABEL, FIELD_SELECT } from "@/cashier/components/ui-kit/ledgerStyles";
import { ACTIVITY_GROUPS, presetRange } from "@/cashier/api/activityAdapter";
import { ACTIVITY_TYPES } from "@/cashier/lib/format";

const PRESETS = [
  { key: "today", ar: "اليوم", en: "Today" },
  { key: "yesterday", ar: "أمس", en: "Yesterday" },
  { key: "week", ar: "آخر ٧ أيام", en: "Last 7 days" },
  { key: "month", ar: "الشهر", en: "This month" },
  { key: "custom", ar: "نطاق مخصص", en: "Custom range" },
];

const chip = (active) =>
  `min-h-8 shrink-0 cursor-pointer rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary ${
    active
      ? "border-primary bg-primary text-white"
      : "border-border bg-surface-subtle text-foreground hover:border-primary"
  }`;

// فلاتر سجل العمليات: بحث، مجموعات عمليات، استثناءات فقط، موظف، فترة جاهزة أو مخصصة،
// ونطاق مبلغ لصيد الاستثناءات. كلها تُرسل للسيرفر وتتزامن مع رابط الصفحة.
export default function ActivityLogFilters({
  term, onTerm, group, onGroup, type, onType, employee, onEmployee, employeesList,
  from, onFrom, to, onTo, preset, onPreset, exceptionsOnly, onExceptionsOnly,
  amountMin, onAmountMin, amountMax, onAmountMax, onReset, savedViews, onSaveView, onApplyView,
}) {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const dateLang = lang === "en" ? "en-GB" : "ar-EG";
  const uid = useId();
  const [viewName, setViewName] = useState("");
  const L = (k, ar, vars) => localize(t, `cashier.activity.${k}`, ar, vars);
  const activeCount =
    [group, type, employee, from, to, amountMin, amountMax].filter(Boolean).length +
    (term ? 1 : 0) + (exceptionsOnly ? 1 : 0);

  const applyPreset = (key) => {
    onPreset(key);
    if (key !== "custom") {
      const r = presetRange(key);
      onFrom(r.from);
      onTo(r.to);
    }
  };

  return (
    <section
      aria-label={L("filter.title", "فلاتر سجل العمليات")}
      className="rounded-lg border border-border bg-accent-soft px-3 py-2 shadow-none"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        {PRESETS.map((p) => (
          <button key={p.key} type="button" className={chip(preset === p.key)} onClick={() => applyPreset(p.key)}>
            {lang === "en" ? p.en : p.ar}
          </button>
        ))}
        <span className="mx-1 hidden h-5 w-px bg-border sm:block" aria-hidden="true" />
        <button
          type="button"
          aria-pressed={exceptionsOnly}
          className={chip(exceptionsOnly)}
          onClick={() => onExceptionsOnly(!exceptionsOnly)}
        >
          {L("filter.exceptionsOnly", "الاستثناءات فقط")}
        </button>
        {ACTIVITY_GROUPS.map((g) => (
          <button
            key={g.key}
            type="button"
            aria-pressed={group === g.key}
            className={chip(group === g.key)}
            onClick={() => onGroup(group === g.key ? "" : g.key)}
          >
            {lang === "en" ? g.en : g.ar}
          </button>
        ))}
        {activeCount ? (
          <button type="button" onClick={onReset} className="ms-auto min-h-8 cursor-pointer px-2 text-[11.5px] font-semibold text-primary hover:underline">
            {L("clearFilters", "مسح الفلاتر")} ({activeCount})
          </button>
        ) : null}
      </div>

      <div className="mt-2 grid gap-x-3 gap-y-1 sm:grid-cols-2 lg:grid-cols-6">
        <div className="lg:col-span-2">
          <Label htmlFor={`${uid}-q`} className={FIELD_LABEL}>
            {L("filter.search", "بحث برقم المستند أو العميل أو المورد أو الصنف أو الموظف")}
          </Label>
          <div className="relative">
            <Search className="pointer-events-none absolute start-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              id={`${uid}-q`} value={term} onChange={(e) => onTerm(e.target.value)}
              placeholder={L("filter.searchPlaceholder", "POS-RET، مورد، منى")}
              className={`${FIELD} ps-6`}
            />
          </div>
        </div>
        <div>
          <Label htmlFor={`${uid}-type`} className={FIELD_LABEL}>{L("filter.type", "نوع العملية")}</Label>
          <Select value={type || "all"} onValueChange={onType}>
            <SelectTrigger id={`${uid}-type`} className={FIELD_SELECT}>
              <SelectValue placeholder={L("filter.allTypes", "كل العمليات")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{L("filter.allTypes", "كل العمليات")}</SelectItem>
              {Object.entries(ACTIVITY_TYPES).map(([key, entry]) => (
                <SelectItem key={key} value={key}>
                  {localize(t, `cashier.activity.type.${key}`, entry.label)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div>
          <Label htmlFor={`${uid}-emp`} className={FIELD_LABEL}>{L("filter.employee", "الموظف")}</Label>
          <Select value={employee || "all"} onValueChange={onEmployee}>
            <SelectTrigger id={`${uid}-emp`} className={FIELD_SELECT}>
              <SelectValue placeholder={L("filter.allEmployees", "كل الموظفين")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{L("filter.allEmployees", "كل الموظفين")}</SelectItem>
              {employeesList.map((e) => (
                <SelectItem key={e.id} value={e.id}>
                  {e.name}{e.isMember === false ? ` (${L("filter.former", "سابق")})` : ""}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <Label htmlFor={`${uid}-from`} className={FIELD_LABEL}>{L("filter.from", "من تاريخ")}</Label>
            <Input id={`${uid}-from`} type="date" lang={dateLang} value={from} max={to || undefined}
              onChange={(e) => { onPreset("custom"); onFrom(e.target.value); }} className={FIELD} />
          </div>
          <div>
            <Label htmlFor={`${uid}-to`} className={FIELD_LABEL}>{L("filter.to", "إلى تاريخ")}</Label>
            <Input id={`${uid}-to`} type="date" lang={dateLang} value={to} min={from || undefined}
              onChange={(e) => { onPreset("custom"); onTo(e.target.value); }} className={FIELD} />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <Label htmlFor={`${uid}-amin`} className={FIELD_LABEL}>{L("filter.amountMin", "المبلغ من")}</Label>
            <Input id={`${uid}-amin`} type="number" min="0" inputMode="decimal" value={amountMin}
              onChange={(e) => onAmountMin(e.target.value)} className={`${FIELD} num`} />
          </div>
          <div>
            <Label htmlFor={`${uid}-amax`} className={FIELD_LABEL}>{L("filter.amountMax", "المبلغ إلى")}</Label>
            <Input id={`${uid}-amax`} type="number" min="0" inputMode="decimal" value={amountMax}
              onChange={(e) => onAmountMax(e.target.value)} className={`${FIELD} num`} />
          </div>
        </div>
      </div>

      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] text-muted-foreground">{L("filter.savedViews", "عروض محفوظة")}:</span>
        {savedViews.map((v) => (
          <button key={v.name} type="button" className={chip(false)} onClick={() => onApplyView(v)}>
            {v.name}
          </button>
        ))}
        <Input
          aria-label={L("filter.viewName", "اسم العرض")}
          value={viewName} onChange={(e) => setViewName(e.target.value)}
          placeholder={L("filter.viewNamePlaceholder", "مراجعة الأسبوع")}
          className="h-8 w-36 rounded-md border-border bg-surface-subtle px-2 text-[11.5px]"
        />
        <button
          type="button" disabled={!viewName.trim()}
          className="inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-md border border-border bg-surface-subtle px-2 text-[11.5px] font-medium hover:border-primary disabled:opacity-50"
          onClick={() => { onSaveView(viewName.trim()); setViewName(""); }}
        >
          <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
          {L("filter.saveView", "حفظ العرض الحالي")}
        </button>
      </div>
    </section>
  );
}
