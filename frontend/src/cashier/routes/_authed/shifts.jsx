import { useState } from "react";
import { Image } from "@/cashier/components/ui/image";
import { Clock, Download, Unlock } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ShiftOpenDialog from "@/cashier/components/shifts/ShiftOpenDialog";
import ShiftCloseDialog from "@/cashier/components/shifts/ShiftCloseDialog";
import ShiftProfile from "@/cashier/components/shifts/ShiftProfile";
import ShiftFilters from "@/cashier/components/shifts/ShiftFilters";
import VaultPanel from "@/cashier/components/shifts/VaultPanel";
import shiftColumns from "@/cashier/components/shifts/shiftColumns";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { canStartAnotherDay } from "@/cashier/api/shiftState";
import { closeSummary, coverageNote, employeeMap, shiftEmployees, shiftsSummary } from "@/cashier/api/shiftAdapter";
import { useClosePreview, useCloseRules, useCloseShift, useDrawerExpected, useHeldCount, useOpenChoice, useOpenShift, useShifts } from "@/cashier/api/useShifts";
import { useAuth } from "@/lib/AuthContext";
import { closeBody, countsDrawer } from "@/cashier/api/closePlan";
import { useTenantUsers } from "@/cashier/api/useTenantUsers";
import { fmtInt, fmtMoney, fmtMoneyOrDash, fmtTime, localDay } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useT } from "@/lib/i18n";


const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/6e1281bb6_generated_image.png";
const HERO_ALT = "منضدة الكاشير عند إغلاق الوردية مع عدّ النقدية";

function messageOf(err) {
  if (!err) return null;
  if (err.status === 403) return "ليست لديك صلاحية لهذه العملية.";
  if (err.status === 409) return "الوردية تغيّرت حالتها. حدّث الصفحة وحاول مرة أخرى.";
  return err.message || "حدث خطأ غير متوقع. حاول مرة أخرى.";
}

export default function ShiftsPage() {
  const t = useT();
  const { user } = useAuth?.() ?? {};
  const startChoice = useOpenChoice(true); // which registers are free right now: gates the Start Day button
  const members = useTenantUsers(); // names for the days other people started; may be hidden from a cashier
  const { data: rows = [], isLoading, error: loadError, refetch } = useShifts({ employees: employeeMap(members.data, user?.id ? { id: user.id, name: user.full_name || user.email } : null) });
  const openShift = useOpenShift();
  const closeShift = useCloseShift();
  const [employeeFilter, setEmployeeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [registerFilter, setRegisterFilter] = useState("");
  const [fromFilter, setFromFilter] = useState("");
  const [toFilter, setToFilter] = useState("");
  const [search, setSearch] = useState("");
  const [openDialog, setOpenDialog] = useState(false);
  const [closing, setClosing] = useState(null);
  const [report, setReport] = useState(null);
  const preview = useClosePreview(closing?.id, Boolean(closing));
  const heldCount = useHeldCount(closing?.id, Boolean(closing));
  // The server says whether this close counts a drawer (close-preview.take_payments); the row itself does not carry it.
  const countsCash = Boolean(closing) && countsDrawer({ take_payments: preview.data?.take_payments });
  const drawer = useDrawerExpected(closing?.id, countsCash);
  const closeRules = useCloseRules(countsCash);

  const summary = shiftsSummary(rows);
  const filtered = rows.filter((r) => {
    if (employeeFilter && r.employeeId !== employeeFilter) return false;
    if (statusFilter && r.status !== statusFilter) return false;
    if (registerFilter && r.registerName !== registerFilter) return false;
    const day = r.date ? localDay(r.date) : "";
    if (fromFilter && day < fromFilter) return false;
    if (toFilter && day > toFilter) return false;
    if (search && !`${r.employee} ${r.registerName ?? ""} ${r.number}`.includes(search.trim())) return false;
    return true;
  });
  const registerNames = [...new Set(rows.map((r) => r.registerName).filter(Boolean))];
  const employeeNames = employeeMap(members.data, user?.id ? { id: user.id, name: user.full_name || user.email } : null);
  // Toolbar money follows the SAME rows as the count beside it: filtering to
  // one employee used to shrink the day count and leave shop totals standing.
  const filteredSummary = shiftsSummary(filtered);
  const statsUnknown = isLoading || Boolean(loadError);

  function submitOpen({ openingCash, registerId, denominations }) {
    openShift.mutate(
      { openingCash, registerId, denominations },
      {
        onSuccess: () => {
          setOpenDialog(false);
          toast.success(`بدأ اليوم برصيد ${fmtMoney(Number(openingCash))}`);
        },
      },
    );
  }

  function submitClose(count) {
    const shift = closing;
    closeShift.mutate(
      {
        sessionId: shift.id,
        body: count
          ? closeBody({
              rules: { take_payments: true },
              ...count,
            })
          : undefined,
      },
      {
        onSuccess: (closed) => {
          setClosing(null);
          const sum = closeSummary(closed, shift);
          toast.success(`تم إغلاق اليوم ${shift.number}${sum.closingBalance == null ? "" : ` — الرصيد الدفتري للنهاية ${fmtMoney(sum.closingBalance)}`}`);
          // The day's report opens right after closing: sales, returns, exchanges and the closing balance.
          setReport({ ...shift, status: "closed", closedAt: sum.closedAt ?? new Date().toISOString(), closingBalance: sum.closingBalance });
        },
      },
    );
  }

  const columns = shiftColumns({ onClose: setClosing, onReport: setReport });

  return (
    <LedgerPage
      hero={
        <PageHero compact image={HERO_IMAGE} imageAlt={HERO_ALT} title="سجل يوم العمل" description="بداية اليوم: الرصيد الذي سجّله أمين الصندوق. الرصيد الدفتري لنهاية اليوم = رصيد البداية + الفواتير (نقدي وبطاقة ومحفظة) − المرتجعات، ولا يشمل المصروفات أو حركات الدرج اليدوية. عدّ الدرج الفعلي يظهر عند إغلاق وردية تأخذ مدفوعات.">
          <Button className={BTN} disabled={!summary.open} title={summary.open ? "" : "لم يبدأ اليوم بعد"} onClick={() => setReport(summary.open)}>
            <Clock className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">اليوم الجاري</span>
          </Button>
          <span className="flex flex-col items-start gap-1">
            <Button className={BTN_PRIMARY} disabled={!canStartAnotherDay(startChoice.data)} title={canStartAnotherDay(startChoice.data) ? "" : "كل أجهزة الكاشير بدأ عليها يوم مفتوح"} onClick={() => setOpenDialog(true)}>
              <Unlock className="h-4 w-4 shrink-0 !text-white" />
              <span className="!text-white font-semibold">ابدأ اليوم</span>
            </Button>
            {!canStartAnotherDay(startChoice.data) ? (
              <span className="text-[11px] font-semibold text-[#F3EFE6]">{t("cashier.shifts.allBusy", "كل الأجهزة عليها يوم مفتوح — أغلق يومًا أولًا لبدء يوم جديد")}</span>
            ) : null}
          </span>
        </PageHero>
      }
    >
      {loadError ? (
        <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>تعذّر تحميل الورديات: {messageOf(loadError)}</span>
          <Button variant="outline" onClick={() => refetch()}>إعادة المحاولة</Button>
        </div>
      ) : null}

      <ShiftFilters
        employees={shiftEmployees(rows)}
        registers={registerNames}
        employee={employeeFilter}
        onEmployee={(value) => setEmployeeFilter(value === "all" ? "" : value)}
        status={statusFilter}
        onStatus={(value) => setStatusFilter(value === "all" ? "" : value)}
        register={registerFilter}
        onRegister={(value) => setRegisterFilter(value === "all" ? "" : value)}
        from={fromFilter}
        onFrom={setFromFilter}
        to={toFilter}
        onTo={setToFilter}
        search={search}
        onSearch={setSearch}
        onReset={() => {
          setEmployeeFilter("");
          setStatusFilter("");
          setRegisterFilter("");
          setFromFilter("");
          setToFilter("");
          setSearch("");
        }}
      />

      <div className="grid shrink-0 grid-cols-2 gap-2 lg:grid-cols-4" data-testid="shifts-summary">
        {[
          {
            label: t("cashier.shifts.openDrawer"),
            value: statsUnknown ? "—" : summary.open ? summary.open.employee : t("cashier.shifts.noOpenDrawer"),
            hint: summary.open
              ? `بدأ ${fmtTime(summary.open.date)} برصيد ${fmtMoney(summary.open.openingCash)}${summary.othersOpen ? ` • و${fmtInt(summary.othersOpen)} درج مفتوح آخر` : ""}`
              : "ابدأ اليوم لبدء البيع",
          },
          {
            label: "الرصيد الدفتري لنهاية اليوم",
            value: statsUnknown ? "—" : fmtMoneyOrDash(summary.open?.closingBalance),
            hint: "البداية + الفواتير − المرتجعات",
          },
          {
            label: t("cashier.shifts.todaySales"),
            value: statsUnknown ? "—" : fmtMoney(filteredSummary.salesTotal),
            hint: [`${fmtInt(filtered.length)} يوم`, coverageNote(filteredSummary)].filter(Boolean).join(" • "),
          },
          {
            label: t("cashier.shifts.todayReturns"),
            value: statsUnknown ? "—" : fmtMoney(filteredSummary.returnsTotal),
            hint: ["فواتير الإرجاع", coverageNote(filteredSummary)].filter(Boolean).join(" • "),
          },
        ].map((card) => (
          <div key={card.label} className="rounded-xl border border-border bg-[hsl(var(--surface))] px-3 py-2">
            <div className="truncate text-[11px] font-semibold text-muted-foreground" title={card.label}>{card.label}</div>
            <div className="num truncate text-base font-bold leading-6">{card.value}</div>
            <div className="truncate text-[11px] text-muted-foreground" title={card.hint}>{card.hint}</div>
          </div>
        ))}
      </div>

      <div className="grid min-h-0 flex-1 items-start gap-3 xl:grid-cols-[minmax(0,1fr)_370px]">
      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={filtered}
        pageSize={10}
        loading={isLoading}
        loadingLabel="جارٍ تحميل الورديات…"
        emptyTitle={rows.length === 0 && !isLoading ? t("cashier.shifts.noneYet", "لم تبدأ أي وردية بعد") : t("cashier.shifts.noneMatch", "لا توجد ورديات مطابقة")}
        emptyDescription={rows.length === 0 && !isLoading ? t("cashier.shifts.noneYetHint", "ابدأ اليوم من الزر أعلاه لبدء البيع وتسجيل أول وردية.") : t("cashier.shifts.noneMatchHint", "حاول تغيير الموظف أو حالة الوردية.")}
        toolbar={
          <div className="num flex flex-wrap items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {statsUnknown ? "—" : `${fmtInt(filtered.length)} يوم`}{coverageNote(filteredSummary) ? ` • ${coverageNote(filteredSummary)}` : ""}
            </span>
            <Button
              variant="outline"
              size="sm"
              className="ms-auto h-7 px-2 text-[11px]"
              disabled={!filtered.length}
              onClick={() =>
                exportCsv("shifts.csv", [
                  { key: "number", header: "الوردية" },
                  { key: "employee", header: "الموظف" },
                  { key: "registerName", header: "الجهاز" },
                  { key: "date", header: "الفتح" },
                  { key: "closedAt", header: "الإغلاق" },
                  { key: "status", header: "الحالة" },
                  { key: "openingCash", header: "رصيد البداية" },
                  { key: "salesTotal", header: "المبيعات" },
                  { key: "returnsTotal", header: "المرتجعات" },
                  { key: "closingBalance", header: "الرصيد الدفتري" },
                  { key: "countedCash", header: "المعدود" },
                  { key: "variance", header: "الفرق" },
                  { key: "nextFloat", header: "عهدة اليوم التالي" },
                  { key: "depositAmount", header: "المُرحَّل" },
                  { key: "depositDestination", header: "وجهة الترحيل" },
                ], filtered)
              }
            >
              <Download className="h-3.5 w-3.5" /> {t("cashier.shifts.exportCsv")}
            </Button>
          </div>
        }
      />


        <VaultPanel employees={employeeNames} openShiftId={summary.open?.id ?? null} />
      </div>

      <ShiftOpenDialog open={openDialog} onOpenChange={(v) => { setOpenDialog(v); if (!v) openShift.reset(); }} onSubmit={submitOpen} pending={openShift.isPending} error={messageOf(openShift.error)} />
      <ShiftCloseDialog open={Boolean(closing)} onOpenChange={(v) => { if (!v) { setClosing(null); closeShift.reset(); } }} shift={closing} heldCount={heldCount.data ?? 0} preview={preview.data} previewLoading={preview.isLoading} onSubmit={submitClose} drawer={drawer.data ?? null} rules={closeRules.data ?? null} pending={closeShift.isPending} error={messageOf(closeShift.error) || (preview.error ? messageOf(preview.error) : null)} />
      <ShiftProfile
        open={Boolean(report)}
        onOpenChange={(open) => !open && setReport(null)}
        shift={report}
        employees={employeeNames}
        onChanged={() => refetch()}
      />
    </LedgerPage>
  );
}