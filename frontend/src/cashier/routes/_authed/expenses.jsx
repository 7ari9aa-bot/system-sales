import { useState } from "react";
import { Image } from "@/cashier/components/ui/image";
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
import { useOptionalT } from "@/lib/i18n";
import { EXPENSE_METHODS, expenseErrorMessage, filterExpenses, summarize } from "@/cashier/api/expensesAdapter";
import { useCreateExpenseCategory, useExpenseCategories, useExpenseUsers, useExpenses, usePostExpense, useVoidExpense } from "@/cashier/api/useExpenses";
import { useWorkingSession } from "@/cashier/api/useShifts";
import { INVENTORY_WRITE, ORDERS_WRITE, mayWrite, usePermissions } from "@/cashier/lib/usePermissions";
const HERO_IMAGE = "https://media.base44.com/images/public/6ad5982c1b45f350e41ffe73/2115fad41_generated_image.png";
const HERO_ALT = "درج نقدية مفتوح على منضدة المحل مع فواتير";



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
  const t = useOptionalT();
  const { user } = useAuth?.() ?? {};
  const members = useExpenseUsers();
  const users = { ...(user?.id ? { [user.id]: user.full_name || user.email } : {}), ...(members.data ?? {}) };
  const categoriesQ = useExpenseCategories();
  const categories = categoriesQ.data ?? [];
  const { data: rows = [], isLoading, error: loadError, refetch } = useExpenses({
    categories,
    users,
    ready: !categoriesQ.isLoading,
  });
  const createCategory = useCreateExpenseCategory();
  const [newCategory, setNewCategory] = useState("");
  const post = usePostExpense();
  // The OPEN till, so a cash expense can leave its drawer instead of being a record nobody reconciles.
  const { data: working } = useWorkingSession();
  const sessionId = working?.status === "open" ? (working.session?.id ?? null) : null;
  const expectedCash = working?.status === "open" ? (working.session?.expected_cash ?? null) : null;
  const voidMut = useVoidExpense();

  const [term, setTerm] = useState("");
  const [category, setCategory] = useState("");
  const [payment, setPayment] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [voiding, setVoiding] = useState(null);

  const filtered = filterExpenses(rows, { term, category, payment, from, to });
  // Stats describe the filtered set and say so (D-11): «هذا الشهر» is the
  // date range above, not an all-time total wearing a monthly label.
  const summary = summarize(filtered);
  const shownTotal = summary.total;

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
  // Voiding and category creation are inventory:write on the server
  // (expenses/router.py VoidCtx), not orders:write — the screen used to
  // gate the void on the wrong code and hand staff a 403 (D-06/D-16).
  const canVoid = mayWrite(access, INVENTORY_WRITE);
  const columns = expenseColumns({
    t,
    canVoid,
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
        <PageHero image={HERO_IMAGE} imageAlt={HERO_ALT} title="المصروفات" description="تسجيل مصروفات المحل حسب التصنيف والتاريخ والمبلغ وطريقة الدفع">
          <Button
            className={BTN}
            onClick={() => {
              exportCsv("المصروفات.csv", EXPORT_COLUMNS, filtered);
              toast.success(`تم تصدير ${filtered.length} مصروفًا`);
            }}
          >
            <Download className="h-4 w-4 shrink-0 !text-foreground" />
            <span className="!text-foreground font-medium">تصدير القائمة</span>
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
                    ? t("exp.noCategoriesHint", "لا توجد تصنيفات مصروفات بعد — أضف تصنيفًا من الشريط أسفل الصفحة.")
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

      {!categoriesQ.isLoading && !categoriesQ.error && categories.length === 0 ? (
        <div className="mb-3 flex flex-wrap items-center gap-3 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
          <span className="font-semibold">{t("exp.noCategoriesStopped", "لا توجد تصنيفات مصروفات بعد، فتسجيل مصروف متوقف.")}</span>
          {canVoid ? (
            <>
              <input
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value)}
                placeholder={t("exp.categoryNamePlaceholder", "اسم التصنيف (كهرباء، إيجار…)")}
                aria-label={t("exp.newCategoryLabel", "اسم تصنيف المصروف الجديد")}
                maxLength={80}
                className="h-9 min-w-[200px] flex-1 rounded-md border border-amber-300 rounded-2xl border border-border bg-card shadow-card px-3 text-sm text-foreground"
              />
              <Button
                className={BTN_PRIMARY}
                disabled={!newCategory.trim() || createCategory.isPending}
                onClick={() =>
                  createCategory.mutate(newCategory.trim(), {
                    onSuccess: () => {
                      toast.success(t("exp.categoryAdded", { name: newCategory.trim(), _fallback: "تمت إضافة تصنيف «{name}»" }));
                      setNewCategory("");
                    },
                    onError: (e) => toast.error(expenseErrorMessage(e)),
                  })
                }
              >
                {t("exp.addCategory", "إضافة تصنيف")}
              </Button>
            </>
          ) : (
            <span>{t("exp.addCategoryNeedsPermission", "إضافة تصنيف تتطلب صلاحية «inventory:write» من صاحب المحل.")}</span>
          )}
        </div>
      ) : null}

      <ExpenseFilters
        term={term}
        onTerm={setTerm}
        category={category}
        onCategory={(value) => setCategory(value === "all" ? "" : value)}
        payment={payment}
        onPayment={(value) => setPayment(value === "all" ? "" : value)}
        from={from}
        onFrom={setFrom}
        to={to}
        onTo={setTo}
        categories={categories}
        methods={EXPENSE_METHODS}
        onReset={() => {
          setTerm("");
          setCategory("");
          setPayment("");
          setFrom("");
          setTo("");
        }}
      />

      <LedgerStats variant="strip"
        loading={isLoading}
        stats={[
          { label: t("exp.totalShown", "إجمالي المصروفات المعروضة"), value: fmtMoney(summary.total), hint: `${fmtInt(summary.count)} مصروفًا${summary.voidedCount ? ` • ${fmtInt(summary.voidedCount)} ملغي` : ""} — حسب الفلاتر والتاريخ`, accent: true },
          { label: "مصروفات اليوم", value: fmtMoney(summary.today), hint: t("exp.todayHint", "مسجلة في تاريخ اليوم (ضمن المعروض)") },
          { label: t("exp.cashShown", "مدفوع نقدًا (المعروض)"), value: fmtMoney(summary.cash), hint: sessionId ? "منها ما خرج من درج الوردية المفتوحة" : "مسجّل فقط: لا توجد وردية مفتوحة" },
          { label: t("exp.topCategoryShown", "أكبر تصنيف (المعروض)"), value: summary.top, hint: t("exp.topCategoryHint", { amount: fmtMoney(summary.topAmount), _fallback: "{amount} من إجمالي المصروفات المعروضة" }) },
        ]}
      />

      <DataTable
        className={LEDGER}
        toolbarClassName={LEDGER_TOOLBAR}
        footerClassName={LEDGER_FOOTER}
        columns={columns}
        rows={filtered}
        pageSize={10}
        loading={isLoading}
        loadingLabel="جارٍ تحميل المصروفات…"
        emptyTitle={loadError ? t("exp.loadError", "تعذّر تحميل المصروفات") : rows.length === 0 ? t("exp.empty", "لا توجد مصروفات بعد") : "لا توجد مصروفات مطابقة"}
        emptyDescription={loadError ? t("exp.loadErrorBody", "الأرقام غير معروضة لأن التحميل توقف — جرّب إعادة المحاولة أعلاه.") : rows.length === 0 ? t("exp.emptyBody", "سجّل أول مصروف من زر «تسجيل مصروف».") : t("exp.emptyFilteredBody", "حاول تغيير التصنيف أو طريقة الدفع أو نطاق التاريخ أو كلمة البحث.")}
        emptyAction={
          !loadError && rows.length === 0 && canWrite && categories.length > 0 ? (
            <Button className={BTN_PRIMARY} onClick={() => setDialogOpen(true)}>
              <Plus />
              تسجيل مصروف
            </Button>
          ) : null
        }
        toolbar={
          <div className="num flex items-center gap-3 text-[12px] text-muted-foreground">
            <Image src={HERO_IMAGE} alt={HERO_ALT} className="h-[34px] w-[34px] overflow-hidden rounded-[4px] border border-border" />
            <span>
              {fmtInt(filtered.length)} مصروفًا • الإجمالي {fmtMoney(shownTotal)}
            </span>
          </div>
        }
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