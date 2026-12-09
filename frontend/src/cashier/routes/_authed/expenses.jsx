import { useState } from "react";
import { Download, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import DataTable from "@/cashier/components/ui-kit/DataTable";
import LedgerPage from "@/cashier/components/ui-kit/LedgerPage";
import LedgerStats from "@/cashier/components/ui-kit/LedgerStats";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import ExpenseDialog from "@/cashier/components/expenses/ExpenseDialog";
import VoidExpenseDialog from "@/cashier/components/expenses/VoidExpenseDialog";
import ExpenseFilters from "@/cashier/components/expenses/ExpenseFilters";
import expenseColumns from "@/cashier/components/expenses/expenseColumns";
import { BTN, BTN_PRIMARY, LEDGER, LEDGER_FOOTER, LEDGER_TOOLBAR } from "@/cashier/components/ui-kit/ledgerStyles";
import { PAYMENT_METHODS, fmtDate, fmtInt, fmtMoney } from "@/cashier/lib/format";
import { exportCsv } from "@/cashier/lib/exportCsv";
import { useAuth } from "@/lib/AuthContext";
import { EXPENSE_METHODS, expenseErrorMessage, filterExpenses, summarize } from "@/cashier/api/expensesAdapter";
import { useExpenseCategories, useExpenses, usePostExpense, useVoidExpense } from "@/cashier/api/useExpenses";
import { useWorkingSession } from "@/cashier/api/useShifts";
import { INVENTORY_WRITE, ORDERS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";



const EXPORT_COLUMNS = [
  { header: "رقم المصروف", key: "number" },
  { header: "التاريخ", value: (r) => fmtDate(r.date) },
  { header: "التصنيف", key: "category" },
  { header: "البيان", key: "description" },
  { header: "المبلغ", key: "amount" },
  { header: "طريقة الدفع", value: (r) => PAYMENT_METHODS[r.payment]?.label ?? "—" },
  { header: "الموظف", key: "employee" },
  // A voided expense stays in the file but is marked, or Excel would add it to the total.
  { header: "الحالة", value: (r) => (r.voided ? "ملغي" : "مسجّل") },
];

export default function ExpensesPage() {
  const { user } = useAuth?.() ?? {};
  const users = user?.id ? { [user.id]: user.full_name || user.email } : {};
  const categoriesQ = useExpenseCategories();
  const categories = categoriesQ.data ?? [];
  const { data: rows = [], isLoading, error: loadError, refetch } = useExpenses({ categories, users });
  const post = usePostExpense();
  // The OPEN till, so a cash expense can leave its drawer instead of being a record nobody reconciles.
  const { data: working } = useWorkingSession();
  const sessionId = working?.status === "open" ? (working.session?.id ?? null) : null;
  const expectedCash = working?.status === "open" ? (working.session?.expected_cash ?? null) : null;
  const voidMut = useVoidExpense();

  const [term, setTerm] = useState("");
  const [category, setCategory] = useState("");
  const [payment, setPayment] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [voiding, setVoiding] = useState(null);

  const summary = summarize(rows);
  const filtered = filterExpenses(rows, { term, category, payment });
  const shownTotal = summarize(filtered).total;

  function saveExpense(payload) {
    post.mutate(
      { payload },
      {
        onSuccess: (created) => {
          setDialogOpen(false);
          toast.success(`تم تسجيل المصروف ${created.number} بمبلغ ${fmtMoney(created.amount)}`);
        },
      },
    );
  }

  function voidExpense(reason) {
    voidMut.mutate(
      { id: voiding.id, expenseId: voiding.id, reason },
      {
        onSuccess: () => {
          toast.success(`تم إلغاء المصروف ${voiding.number}`);
          setVoiding(null);
        },
      },
    );
  }

  // تسجيل المصروف وإلغاؤه بيتكتبوا على `orders:write` في الخادم (expenses/router.py)، فالشاشة
  // تقرا نفس الكود: الموظف اللي معاه قراءة بس مايتفتح له حوار ياخد 403 في الآخر.
  const access = usePermissions();
  const canWrite = mayWrite(access, ORDERS_WRITE);
  // الإلغاء على inventory:write في الخادم (VoidCtx)، مش orders:write.
  const canVoid = mayWrite(access, INVENTORY_WRITE);
  const columns = expenseColumns({
    onVoid: (expense) => {
      if (!canVoid) {
        toast.error("اطلب من صاحب المحل يفتح لك صلاحية إلغاء المصروفات.");
        return;
      }
      voidMut.reset();
      setVoiding(expense);
    },
  });

  return (
    <LedgerPage
      hero={
        <PageHero title="المصروفات" description="تسجيل مصروفات المحل حسب التصنيف والتاريخ والمبلغ وطريقة الدفع">
          <Button
            className={BTN}
            onClick={() => {
              exportCsv("المصروفات.csv", EXPORT_COLUMNS, filtered);
              toast.success(`تم تصدير ${filtered.length} مصروفًا`);
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-[#33322E]" />
            <span className="!text-[#33322E] font-medium">تصدير القائمة</span>
          </Button>
          <Button
            className={BTN_PRIMARY}
            disabled={categoriesQ.isLoading || categories.length === 0 || !canWrite}
            title={
              !canWrite
                ? "اطلب من صاحب المحل يفتح لك صلاحية تسجيل المصروفات"
                : categoriesQ.isLoading
                  ? "جارٍ تحميل تصنيفات المصروفات…"
                  : categories.length === 0
                    ? "لا توجد تصنيفات مصروفات بعد — حدّث الصفحة، ولو استمرت اطلب من صاحب المحل مراجعة التصنيفات"
                    : undefined
            }
            data-testid={canWrite ? undefined : "expense-create-readonly"}
            onClick={() => {
              post.reset();
              setDialogOpen(true);
            }}
          >
            <Plus className="h-4 w-4 shrink-0 !text-white" />
            <span className="!text-white font-semibold">تسجيل مصروف</span>
          </Button>
        </PageHero>
      }
    >
      {loadError || categoriesQ.error ? (
        <div role="alert" className="mb-3 flex items-center justify-between rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <span>تعذّر تحميل المصروفات: {expenseErrorMessage(loadError || categoriesQ.error)}</span>
          <Button variant="outline" onClick={() => { categoriesQ.refetch(); refetch(); }}>إعادة المحاولة</Button>
        </div>
      ) : null}

      <ExpenseFilters
        term={term}
        onTerm={setTerm}
        category={category}
        onCategory={(value) => setCategory(value === "all" ? "" : value)}
        payment={payment}
        onPayment={(value) => setPayment(value === "all" ? "" : value)}
        categories={categories}
        methods={EXPENSE_METHODS}
        onReset={() => {
          setTerm("");
          setCategory("");
          setPayment("");
        }}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={filtered}
        pageSize={25}
        loading={isLoading}
        loadingLabel="جارٍ تحميل المصروفات…"
        emptyTitle={rows.length === 0 ? "لا توجد مصروفات بعد" : "لا توجد مصروفات مطابقة"}
        emptyDescription={
          rows.length === 0
            ? "اضغط «تسجيل مصروف» لتسجيل أول مصروف للمحل."
            : "حاول تغيير التصنيف أو طريقة الدفع أو كلمة البحث."
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-[#7A766C]">
            <span>
              {fmtInt(filtered.length)} مصروفًا • الإجمالي {fmtMoney(shownTotal)}
            </span>
          </div>
        }
      />

      <LedgerStats
        stats={[
          { label: "إجمالي المصروفات", value: fmtMoney(summary.total), hint: `${fmtInt(summary.count)} مصروفًا${summary.voidedCount ? ` • ${fmtInt(summary.voidedCount)} ملغي` : ""}`, accent: true },
          { label: "مصروفات اليوم", value: fmtMoney(summary.today), hint: "مسجلة في تاريخ اليوم" },
          { label: "مدفوع نقدًا", value: fmtMoney(summary.cash), hint: sessionId ? "منها ما خرج من درج الوردية المفتوحة" : "مسجّل فقط: لا توجد وردية مفتوحة" },
          { label: "أكبر تصنيف", value: summary.top, hint: `${fmtMoney(summary.topAmount)} من إجمالي المصروفات` },
        ]}
      />

      <ExpenseDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        categories={categories}
        methods={EXPENSE_METHODS}
        onSubmit={saveExpense}
        sessionId={sessionId}
        expectedCash={expectedCash}
        pending={post.isPending}
        error={post.error ? expenseErrorMessage(post.error) : null}
      />
      <VoidExpenseDialog
        expense={voiding}
        onOpenChange={(open) => !open && setVoiding(null)}
        onSubmit={voidExpense}
        pending={voidMut.isPending}
        error={voidMut.error ? expenseErrorMessage(voidMut.error) : null}
      />
    </LedgerPage>
  );
}