import { useEffect, useMemo, useState } from "react";
import { Download, Printer } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import StatusBadge from "@/cashier/components/ui-kit/StatusBadge";
import ActivityLogFilters from "@/cashier/components/activity/ActivityLogFilters";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ActivityDetailDrawer from "@/cashier/components/activity/ActivityDetailDrawer";
import ActivityExceptionsPanel from "@/cashier/components/activity/ActivityExceptionsPanel";
import { BTN } from "@/cashier/components/ui-kit/ledgerStyles";
import { ACTIVITY_GROUPS, detailText, groupByDay } from "@/cashier/api/activityAdapter";
import {
  downloadActivityCsv, useActivity, useActivityActors, useActivityExceptions, useActivitySummary,
} from "@/cashier/api/useActivity";
import { ACTIVITY_TYPES, fmtDateTime, fmtInt, fmtMoneyOrDash } from "@/cashier/lib/format";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

const VIEWS_KEY = "fihrist.activity.savedViews";
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/62d4eef78_generated_image.png";

function loadViews() {
  try {
    const raw = JSON.parse(localStorage.getItem(VIEWS_KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((v) => v?.name && v?.params) : [];
  } catch {
    return [];
  }
}

// سجل العمليات: سطح رقابة لصاحب المحل والإدارة (activity:read)، مش بند في السايدبار
// الرئيسي — الدخول من التقارير ومن الإعدادات > النشاط. هيدر مضغوط، فلاتر في سطرين،
// ملخص استثناءات، وجدول يملأ الشاشة ويسكرول داخليًا بس لما الصفوف تفيض.
export default function ActivityLogPage() {
  const t = useOptionalT();
  const lang = useOptionalLang();
  const L = (k, ar, vars) => localize(t, `cashier.activity.${k}`, ar, vars);
  const [params, setParams] = useSearchParams();

  const get = (k) => params.get(k) ?? "";
  const term = get("q");
  const group = get("group");
  const type = get("type");
  const employee = get("actor");
  const from = get("from");
  const to = get("to");
  const preset = get("preset");
  const exceptionsOnly = get("exceptions") === "1";
  const amountMin = get("amin");
  const amountMax = get("amax");

  const [debouncedTerm, setDebouncedTerm] = useState(term);
  useEffect(() => {
    const id = setTimeout(() => setDebouncedTerm(term), 300);
    return () => clearTimeout(id);
  }, [term]);

  const set = (patch) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v);
      else next.delete(k);
    }
    setParams(next, { replace: true });
  };

  const dateError = Boolean(from && to && to < from);
  const groupKinds = ACTIVITY_GROUPS.find((g) => g.key === group)?.kinds.join(",") ?? "";
  const filters = {
    term: debouncedTerm,
    kinds: type || groupKinds,
    employeeId: employee,
    from: dateError ? "" : from,
    to: dateError ? "" : to,
    exceptionsOnly,
    amountMin,
    amountMax,
  };
  const feed = useActivity(filters);
  const summary = useActivitySummary(filters);
  const actors = useActivityActors();
  const exceptions = useActivityExceptions({ from: filters.from, to: filters.to });

  const rows = useMemo(() => (feed.data?.pages ?? []).flatMap((p) => p.rows), [feed.data]);
  const dayGroups = useMemo(() => groupByDay(rows), [rows]);
  const [selected, setSelected] = useState(null);
  const [showExceptions, setShowExceptions] = useState(false);
  const [savedViews, setSavedViews] = useState(loadViews);
  const [exporting, setExporting] = useState(false);

  const employeesList = (actors.data ?? []).map((a) => ({
    id: a.actor_id,
    name: a.actor_name || L("unknown", "غير معروف"),
    isMember: a.is_member,
  }));

  const counts = summary.data?.counts;
  const total = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : null;
  const anyFilter = Boolean(term || group || type || employee || from || to || exceptionsOnly || amountMin || amountMax);
  const forbidden = feed.error?.status === 403 || summary.error?.status === 403;

  const reset = () => setParams(new URLSearchParams(), { replace: true });

  const saveView = (name) => {
    const next = [...savedViews.filter((v) => v.name !== name), { name, params: params.toString() }];
    setSavedViews(next);
    try { localStorage.setItem(VIEWS_KEY, JSON.stringify(next)); } catch { /* private mode */ }
    toast.success(L("filter.viewSaved", "تم حفظ العرض"));
  };

  const exportAll = async () => {
    setExporting(true);
    try {
      await downloadActivityCsv(filters, lang);
      toast.success(L("exportedAll", "تم تصدير كل العمليات المطابقة للفلاتر"));
    } catch (e) {
      toast.error(e?.status === 422
        ? L("exportTooBig", "النتيجة أكبر من حد التصدير — ضيّق نطاق التاريخ أو الفلاتر")
        : L("exportFailed", "تعذّر التصدير. حاول مرة أخرى."));
    } finally {
      setExporting(false);
    }
  };

  const stat = (label, value, hint, big = false) => (
    <div className={`rounded-lg border px-3 py-2 ${big ? "border-destructive/30 bg-destructive/5" : "border-border bg-accent-soft"}`}>
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className={`num font-bold text-foreground ${big ? "text-[22px] leading-7 text-destructive" : "text-[16px] leading-6"}`}>{value}</p>
      <p className="text-[10.5px] text-muted-foreground">{hint}</p>
    </div>
  );

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 bg-muted px-3 py-2 text-foreground sm:px-4">
      <style>{`
        @media print {
          body * { visibility: hidden; }
          .activity-print, .activity-print * { visibility: visible; }
          .activity-print { position: absolute; inset: 0; overflow: visible !important; }
          .activity-no-print { display: none !important; }
          @page { size: A4; margin: 12mm; }
        }
      `}</style>

      <div className="activity-no-print">
      <PageHero compact image={HERO_IMAGE} imageAlt={L("pageTitle", "سجل العمليات")}
        title={L("pageTitle", "سجل العمليات")}
        description={L("pageDescShort", "رقابة صاحب المحل: بيع وإلغاء وخصومات ودرج ومخزون وإعدادات — من السجلات الأصلية نفسها")}>
        {feed.isFetching && rows.length ? (
          <span role="status" className="text-[11px] text-muted-foreground">{L("refreshing", "جارٍ التحديث…")}</span>
        ) : null}
        <button type="button" aria-pressed={showExceptions} onClick={() => setShowExceptions(!showExceptions)}
          className={`${BTN} min-h-10`}>
          {L("exc.toggle", "مراجعة الاستثناءات لكل موظف")}
        </button>
        <button type="button" onClick={() => window.print()} className={`${BTN} min-h-10`}>
          <Printer className="h-4 w-4 shrink-0" aria-hidden="true" />
          {L("print", "طباعة")}
        </button>
        <button type="button" disabled={exporting} onClick={exportAll} className={`${BTN} min-h-10`}>
          <Download className="h-4 w-4 shrink-0" aria-hidden="true" />
          {exporting ? L("exporting", "جارٍ التصدير…") : L("export", "تصدير السجل")}
        </button>
      </PageHero>
      </div>

      <div className="activity-no-print">
        <ActivityLogFilters
          term={term} onTerm={(v) => set({ q: v })}
          group={group} onGroup={(v) => set({ group: v, type: "" })}
          type={type} onType={(v) => set({ type: v === "all" ? "" : v, group: "" })}
          employee={employee} onEmployee={(v) => set({ actor: v === "all" ? "" : v })}
          employeesList={employeesList}
          from={from} onFrom={(v) => set({ from: v })}
          to={to} onTo={(v) => set({ to: v })}
          preset={preset} onPreset={(v) => set({ preset: v })}
          exceptionsOnly={exceptionsOnly} onExceptionsOnly={(v) => set({ exceptions: v ? "1" : "" })}
          amountMin={amountMin} onAmountMin={(v) => set({ amin: v })}
          amountMax={amountMax} onAmountMax={(v) => set({ amax: v })}
          onReset={reset}
          savedViews={savedViews}
          onSaveView={saveView}
          onApplyView={(v) => setParams(new URLSearchParams(v.params), { replace: true })}
        />
      </div>

      {dateError ? (
        <p role="alert" className="activity-no-print text-xs text-destructive">
          {L("dateError", "تاريخ النهاية قبل تاريخ البداية، فتم تجاهل نطاق التاريخ.")}
        </p>
      ) : null}

      {forbidden ? (
        <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-3 text-[13px] text-destructive">
          {L("forbidden", "سجل العمليات لصاحب المحل والإدارة فقط. اطلب الصلاحية من صاحب المحل إن كنت تحتاجها.")}
        </div>
      ) : (
        <>
          <div className="activity-no-print grid grid-cols-2 gap-2 lg:grid-cols-[1.4fr_1fr_1fr_1fr_1.2fr]">
            {stat(
              L("stat.exceptionsToday", "استثناءات اليوم"),
              summary.data ? fmtInt(summary.data.exceptions_today ?? 0) : "—",
              L("stat.exceptionsHint", "إلغاء وخصم وتغيير سعر ودرج وإعدادات — مطابقة للفلاتر"),
              true,
            )}
            {stat(L("stat.total", "إجمالي العمليات"), total == null ? "—" : fmtInt(total),
              anyFilter ? L("stat.totalHintFiltered", "مطابقة للفلاتر الحالية") : L("stat.totalHintAll", "كل الحركات المسجلة في النظام"))}
            {stat(L("stat.today", "عمليات اليوم"), summary.data ? fmtInt(summary.data.today ?? 0) : "—",
              L("stat.todayHint", "اليوم، مطابقة للفلاتر"))}
            {stat(L("stat.employees", "موظفون ظاهرون"), summary.data ? fmtInt(summary.data.actors ?? 0) : "—",
              L("stat.employeesHint", "نفّذوا عمليات مطابقة للفلاتر"))}
            {stat(L("stat.last", "آخر عملية"),
              summary.data?.last_at ? fmtDateTime(summary.data.last_at) : "—",
              L("stat.lastHint", "أحدث عملية مطابقة للفلاتر"))}
          </div>

          {summary.isError && !forbidden ? (
            <div role="alert" className="activity-no-print flex items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <span>{L("summaryFailed", "تعذّر تحميل ملخص السجل، فالأرقام غير متاحة.")}</span>
              <Button variant="outline" size="sm" onClick={() => summary.refetch()}>{L("retry", "إعادة المحاولة")}</Button>
            </div>
          ) : null}

          {showExceptions ? (
            <div className="activity-no-print max-h-[42%] shrink-0 overflow-y-auto">
              <ActivityExceptionsPanel
                data={exceptions.data} isLoading={exceptions.isLoading} isError={exceptions.isError}
                onRetry={() => exceptions.refetch()}
                onActor={(id) => set({ actor: id })}
              />
            </div>
          ) : null}

          <section className="activity-print flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border border-border bg-surface-subtle">
            <div className="hidden px-3 py-2 print:block">
              <h2 className="text-[15px] font-bold">{L("pageTitle", "سجل العمليات")}</h2>
              <p className="text-[11px]">
                {L("printFilters", "الفلاتر")}: {from || "…"} ← {to || "…"}
                {exceptionsOnly ? ` • ${L("filter.exceptionsOnly", "الاستثناءات فقط")}` : ""}
                {term ? ` • ${term}` : ""}
              </p>
            </div>
            <div className="activity-no-print flex flex-wrap items-center gap-2 border-b border-border bg-accent-soft px-3 py-1.5 text-[12px] text-muted-foreground">
              <span className="num">
                {L("shown", "{n} عملية معروضة • مرتبة من الأحدث للأقدم", { n: fmtInt(rows.length) })}
                {feed.hasNextPage ? L("more", " • يوجد المزيد") : ""}
              </span>
              {feed.hasNextPage ? (
                <Button variant="outline" size="sm" className="ms-auto" disabled={feed.isFetchingNextPage}
                  onClick={() => feed.fetchNextPage()}>
                  {feed.isFetchingNextPage ? L("loadingMore", "جارٍ التحميل…") : L("loadOlder", "تحميل عمليات أقدم")}
                </Button>
              ) : null}
            </div>

            {feed.isError && !forbidden ? (
              <div role="alert" className="flex items-center justify-between gap-3 px-3 py-3 text-[13px] text-destructive">
                <span>{L("loadFailed", "تعذّر تحميل السجل. تأكد من الاتصال ثم حاول مرة أخرى.")}</span>
                <Button variant="outline" size="sm" onClick={() => feed.refetch()}>{L("retry", "إعادة المحاولة")}</Button>
              </div>
            ) : (
              <div className="scroll-slim min-h-0 flex-1 overflow-auto">
                <table className="w-full min-w-[760px] border-collapse text-[12px]">
                  <thead className="sticky top-0 z-10">
                    <tr className="bg-pill text-pill-foreground">
                      {[
                        L("col.operation", "العملية"), L("col.details", "التفاصيل"),
                        L("col.value", "القيمة"), L("col.employee", "الموظف"),
                        L("detail.approver", "المعتمِد"), L("col.datetime", "التاريخ والوقت"),
                      ].map((h) => (
                        <th key={h} className="px-2.5 py-2 text-start text-[11px] font-semibold">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {feed.isLoading
                      ? Array.from({ length: 8 }).map((_, i) => (
                          <tr key={i} aria-hidden="true" className="border-b border-border">
                            <td colSpan={6} className="px-2.5 py-2">
                              <span className="block h-4 animate-pulse rounded bg-accent-soft" />
                            </td>
                          </tr>
                        ))
                      : dayGroups.flatMap((g) => [
                          <tr key={`day-${g.day}`} className="bg-accent-soft">
                            <td colSpan={6} className="num px-2.5 py-1 text-[11px] font-bold text-foreground">
                              {g.day}
                              {g.exceptions
                                ? ` • ${L("dayExceptions", "{n} استثناء", { n: fmtInt(g.exceptions) })}`
                                : ""}
                            </td>
                          </tr>,
                          ...g.rows.map((r) => (
                            <tr
                              key={r.id}
                              onClick={() => setSelected(r)}
                              className={`cursor-pointer border-b border-border hover:bg-surface-subtle ${
                                r.severity === "exception" ? "font-medium" : ""
                              }`}
                            >
                              <td className="px-2.5 py-[7px]">
                                <span className="flex items-center gap-2">
                                  <StatusBadge kind="activity" value={r.type}
                                    label={localize(t, `cashier.activity.type.${r.type}`, ACTIVITY_TYPES[r.type]?.label ?? r.type)} />
                                  {r.link ? (
                                    <Link to={r.link} onClick={(e) => e.stopPropagation()}
                                      className="num text-[11px] font-semibold text-primary hover:underline">
                                      {r.doc}
                                    </Link>
                                  ) : (
                                    <span className="num text-[11px] text-muted-foreground">{r.doc}</span>
                                  )}
                                </span>
                              </td>
                              <td className="max-w-[420px] px-2.5 py-[7px] text-foreground">
                                <span className="block truncate">{detailText(r, lang)}</span>
                              </td>
                              <td className="num px-2.5 py-[7px] text-foreground">
                                {r.quantity != null && r.amount == null
                                  ? L("pieces", "{n} قطعة", { n: fmtInt(r.quantity) })
                                  : fmtMoneyOrDash(r.amount)}
                              </td>
                              <td className="px-2.5 py-[7px]">
                                {r.employeeId ? (
                                  <button type="button"
                                    className="cursor-pointer font-semibold text-primary hover:underline"
                                    onClick={(e) => { e.stopPropagation(); set({ actor: r.employeeId }); }}>
                                    {r.employee || L("unknown", "غير معروف")}
                                  </button>
                                ) : (
                                  <span className="text-muted-foreground">{L("unknown", "غير معروف")}</span>
                                )}
                              </td>
                              <td className="px-2.5 py-[7px] text-foreground">{r.approver || "—"}</td>
                              <td className="num px-2.5 py-[7px] text-foreground">{fmtDateTime(r.date)}</td>
                            </tr>
                          )),
                        ])}
                  </tbody>
                </table>
                {!feed.isLoading && rows.length === 0 ? (
                  <div className="px-3 py-8 text-center">
                    <p className="text-[13px] font-semibold text-foreground">
                      {anyFilter
                        ? L("emptyTitle", "لا توجد عمليات مطابقة")
                        : L("emptyNoneTitle", "لا توجد عمليات مسجلة بعد")}
                    </p>
                    <p className="mt-1 text-[12px] text-muted-foreground">
                      {anyFilter
                        ? L("emptyHint", "حاول تغيير نوع العملية أو الموظف أو التاريخ أو كلمة البحث.")
                        : L("emptyNoneHint", "أول بيع أو حركة في المحل هتظهر هنا فورًا.")}
                    </p>
                    {anyFilter ? (
                      <Button variant="outline" size="sm" className="mt-3" onClick={reset}>
                        {L("clearFilters", "مسح الفلاتر")}
                      </Button>
                    ) : null}
                  </div>
                ) : null}
              </div>
            )}
          </section>
        </>
      )}

      <ActivityDetailDrawer
        row={selected}
        onClose={() => setSelected(null)}
        onActor={(id) => { setSelected(null); set({ actor: id }); }}
      />
    </div>
  );
}
