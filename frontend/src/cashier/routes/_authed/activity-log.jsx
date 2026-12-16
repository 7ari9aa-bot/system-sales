import { useEffect, useMemo, useRef, useState } from "react";
import { Image } from "@/cashier/components/ui/image";
import { Download } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ActivityLogFilters from "@/cashier/components/activity/ActivityLogFilters";
import activityLogColumns from "@/cashier/components/activity/activityLogColumns";
import { BTN, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { employeesIn } from "@/cashier/api/activityAdapter";
import { useActivity, useActivitySummary } from "@/cashier/api/useActivity";
import { useTenantUsers } from "@/cashier/api/useTenantUsers";
import { ACTIVITY_TYPES, fmtDateTime, fmtInt, fmtMoneyOrDash } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useOptionalT } from "@/lib/i18n";
import { localize } from "@/cashier/lib/reportText";

const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/9bf26342a_generated_image.png";
const HERO_ALT = "سجل عمليات المحل";

export default function ActivityLogPage() {
  const t = useOptionalT();
  const L = (k, ar, vars) => localize(t, `cashier.activity.${k}`, ar, vars);
  const [term, setTerm] = useState("");
  const [debouncedTerm, setDebouncedTerm] = useState("");
  const [type, setType] = useState("");
  const [employee, setEmployee] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  // Search reaches the server: debounce so each keystroke is not a query
  // (and the table below no longer remounts per keystroke, E-38).
  useEffect(() => {
    const id = setTimeout(() => setDebouncedTerm(term), 300);
    return () => clearTimeout(id);
  }, [term]);

  const dateError = from && to && to < from;
  const filters = {
    term: debouncedTerm, type, employeeId: employee,
    from: dateError ? "" : from, to: dateError ? "" : to,
  };
  const feed = useActivity(filters);
  const summary = useActivitySummary(filters);
  const members = useTenantUsers();

  const rows = useMemo(() => (feed.data?.pages ?? []).flatMap((p) => p.rows), [feed.data]);

  // Complete employee list from the shop's members, merged with anyone seen
  // in loaded rows (a former member still names their old operations, E-26).
  const seen = useRef(new Map());
  for (const e of employeesIn(rows)) seen.current.set(e.id, e.name);
  const employeesList = useMemo(() => {
    const byId = new Map(seen.current);
    for (const m of members.data ?? []) if (m.id && m.name) byId.set(m.id, m.name);
    return [...byId].map(([id, name]) => ({ id, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [members.data, rows]);

  const counts = summary.data?.counts;
  const total = counts ? Object.values(counts).reduce((a, b) => a + b, 0) : null;
  const anyFilter = Boolean(debouncedTerm || type || employee || from || to);
  const columns = activityLogColumns(t);
  const reset = () => {
    setTerm("");
    setType("");
    setEmployee("");
    setFrom("");
    setTo("");
  };

  const exportColumns = [
    { header: L("exportCol.date", "التاريخ"), value: (r) => fmtDateTime(r.date) },
    {
      header: L("exportCol.type", "نوع العملية"),
      value: (r) => localize(t, `cashier.activity.type.${r.type}`, ACTIVITY_TYPES[r.type]?.label ?? r.type),
    },
    { header: L("exportCol.doc", "المستند"), key: "doc" },
    { header: L("exportCol.details", "التفاصيل"), key: "details" },
    // Money and pieces in separate columns: a quantity never hides an amount.
    { header: L("exportCol.value", "القيمة"), value: (r) => (r.amount == null ? "" : fmtMoneyOrDash(r.amount)) },
    { header: L("exportCol.pieces", "القطع"), value: (r) => (r.quantity == null ? "" : r.quantity) },
    { header: L("exportCol.employee", "الموظف"), key: "employee" },
  ];

  return (
    <LedgerPage
      hero={
        <PageHero image={HERO_IMAGE} imageAlt={HERO_ALT} title={L("pageTitle", "سجل العمليات")}
          description={L("pageDesc", "خط زمني لكل ما يحدث في المحل: البيع والمرتجعات والتوريد ودفعات الموردين والمصروفات وحركات المخزون والورديات")}>
          <Button
            className={BTN}
            disabled={!rows.length}
            onClick={() => {
              exportCsv("سجل-العمليات.csv", exportColumns, rows);
              toast.success(feed.hasNextPage
                ? L("exportedLoadedOnly", "تم تصدير {n} عملية (المحمّلة فقط — حمّل الأقدم لتصدير الكل)", { n: rows.length })
                : L("exported", "تم تصدير {n} عملية", { n: rows.length }));
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">{L("export", "تصدير السجل")}</span>
          </Button>
        </PageHero>
      }
    >
      <ActivityLogFilters
        term={term}
        onTerm={setTerm}
        type={type}
        onType={(value) => setType(value === "all" ? "" : value)}
        employee={employee}
        onEmployee={(value) => setEmployee(value === "all" ? "" : value)}
        employeesList={employeesList}
        from={from}
        onFrom={setFrom}
        to={to}
        onTo={setTo}
        onReset={reset}
      />

      {dateError ? (
        <p role="alert" className="mx-1 text-xs text-[#B3402E]">
          {L("dateError", "تاريخ النهاية قبل تاريخ البداية، فتم تجاهل نطاق التاريخ.")}
        </p>
      ) : null}

      {feed.isError ? (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-[6px] border border-[#E4B9B0] bg-[#FBF1EF] px-3 py-2 text-xs text-[#B3402E]">
          <span>{L("loadFailed", "تعذّر تحميل السجل. تأكد من الاتصال ثم حاول مرة أخرى.")}</span>
          <Button variant="outline" size="sm" onClick={() => feed.refetch()}>
            {L("retry", "إعادة المحاولة")}
          </Button>
        </div>
      ) : null}

      {summary.isError ? (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-[6px] border border-[#E4B9B0] bg-[#FBF1EF] px-3 py-2 text-xs text-[#B3402E]">
          <span>{L("summaryFailed", "تعذّر تحميل ملخص السجل، فالأرقام أسفل الجدول غير متاحة.")}</span>
          <Button variant="outline" size="sm" onClick={() => summary.refetch()}>
            {L("retry", "إعادة المحاولة")}
          </Button>
        </div>
      ) : null}

      <LedgerStats variant="strip"
        stats={[
          {
            label: L("stat.total", "إجمالي العمليات"),
            value: total == null ? "—" : fmtInt(total),
            hint: anyFilter ? L("stat.totalHintFiltered", "مطابقة للفلاتر الحالية") : L("stat.totalHintAll", "كل الحركات المسجلة في النظام"),
            accent: true,
          },
          {
            label: L("stat.today", "عمليات اليوم"),
            value: summary.data ? fmtInt(summary.data.today ?? 0) : "—",
            hint: L("stat.todayHint", "اليوم، مطابقة للفلاتر"),
          },
          {
            label: L("stat.employees", "موظفون ظاهرون"),
            value: summary.data ? fmtInt(summary.data.actors ?? 0) : "—",
            hint: L("stat.employeesHint", "نفّذوا عمليات مطابقة للفلاتر"),
          },
          {
            label: L("stat.last", "آخر عملية"),
            value: summary.data?.last_at ? fmtDateTime(summary.data.last_at) : "—",
            hint: L("stat.lastHint", "أحدث عملية مطابقة للفلاتر"),
          },
        ]}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={rows}
        pageSize={10}
        loading={feed.isLoading}
        loadingLabel={L("loading", "جارٍ تحميل العمليات…")}
        emptyTitle={L("emptyTitle", "لا توجد عمليات مطابقة")}
        emptyDescription={feed.isLoading ? L("emptyLoading", "لحظات ويظهر السجل.") : L("emptyHint", "حاول تغيير نوع العملية أو الموظف أو التاريخ أو كلمة البحث.")}
        emptyAction={
          feed.isLoading ? null : (
            <Button variant="outline" size="sm" onClick={reset}>
              {L("clearFilters", "مسح الفلاتر")}
            </Button>
          )
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {L("shown", "{n} عملية معروضة • مرتبة من الأحدث للأقدم", { n: fmtInt(rows.length) })}
              {feed.hasNextPage ? L("more", " • يوجد المزيد") : ""}
            </span>
            {feed.hasNextPage ? (
              <Button variant="outline" size="sm" disabled={feed.isFetchingNextPage} onClick={() => feed.fetchNextPage()}>
                {feed.isFetchingNextPage ? L("loadingMore", "جارٍ التحميل…") : L("loadOlder", "تحميل عمليات أقدم")}
              </Button>
            ) : null}
          </div>
        }
      />

    </LedgerPage>
  );
}
