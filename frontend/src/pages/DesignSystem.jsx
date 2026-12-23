import React from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "@/lib/AuthContext";
import { Search, Settings } from "lucide-react";
import {
  Card, DataTable, DsButton, DsField, DsInput, DsSelect, FilterBar,
  IconButton, MoneyBar, Notice, PageHeader, PageState, Pagination,
  ProductDialog, SaveState, SearchInput, SmartCard, StatusBadge, Tabs,
} from "@/components/ds";
import "@/components/ds/ds.css";

/**
 * Design-system gallery (elevation phase 1): every shared component in
 * its states, on clearly-labelled sample data. This is the screenshot
 * surface for light/dark/mobile acceptance — platform admins only
 * (P1 declutter, 2026-12-16: an internal gallery with sample copy must
 * not be reachable by every signed-in merchant), no nav entry, nothing
 * here reads or writes shop data.
 */
const ROWS = [
  { id: 1, product: "قميص قطن — أبيض", size: "L", stock: 24, sold: 9, state: "success", stateLabel: "متوفر" },
  { id: 2, product: "بنطلون جينز — أزرق", size: "34", stock: 3, sold: 14, state: "warning", stateLabel: "قارب ينفد" },
  { id: 3, product: "فستان صيفي — وردي", size: "M", stock: 0, sold: 21, state: "danger", stateLabel: "نافد" },
];

export default function DesignSystem() {
  const { user, authChecked } = useAuth();
  const [density, setDensity] = React.useState("record");
  const [dialog, setDialog] = React.useState(false);
  const [save, setSave] = React.useState("saved");
  const [selected, setSelected] = React.useState(new Set());
  const [tab, setTab] = React.useState("needs");
  const [page, setPage] = React.useState(2);
  const [query, setQuery] = React.useState("قميص");
  const [sort, setSort] = React.useState({ key: "sold", dir: "desc" });
  const rows = [...ROWS].sort((a, b) =>
    (sort.dir === "asc" ? 1 : -1) * (a[sort.key] > b[sort.key] ? 1 : -1));

  if (!authChecked) return null;
  if (!user?.is_platform_admin) return <Navigate to="/dashboard" replace />;

  return (
    <main data-density={density} style={{ display: "grid", gap: 24, padding: 24, paddingBottom: 140, maxWidth: 1100, marginInline: "auto" }}>
      <header style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <h1 style={{ margin: 0 }}>نظام تصميم FIHRIST</h1>
          <p>مكوّنات مشتركة ببيانات مثال للمراجعة — فاتح/داكن من إعدادات المظهر.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <DsButton variant={density === "work" ? "primary" : "secondary"} onClick={() => setDensity("work")}>كثافة عمل</DsButton>
          <DsButton variant={density === "record" ? "primary" : "secondary"} onClick={() => setDensity("record")}>كثافة سجل</DsButton>
          <DsButton variant={density === "ledger" ? "primary" : "secondary"} onClick={() => setDensity("ledger")}>كثافة دفتر (كاشير)</DsButton>
        </div>
      </header>

      <Card>
        <PageHeader title="عنوان صفحة (مثال)" description="وصف سطر واحد يشرح الصفحة، والإجراء الأساسي في النهاية."
          actions={<><IconButton label="الإعدادات"><Settings size={18} aria-hidden /></IconButton><DsButton>إجراء أساسي</DsButton></>} />
        <FilterBar ariaLabel="أدوات التصفية"
          actions={<DsButton variant="secondary">تصدير</DsButton>}>
          <SearchInput label="ابحث" clearLabel="امسح البحث" placeholder="ابحث بالاسم أو الكود…"
            value={query} onChange={(e) => setQuery(e.target.value)} onClear={() => setQuery("")} />
          <DsButton variant="ghost"><Search size={16} aria-hidden /> فلاتر</DsButton>
        </FilterBar>
        <Tabs ariaLabel="تبويبات مثال" value={tab} onChange={setTab} items={[
          { value: "needs", label: "يحتاج إجراء", count: 3 },
          { value: "all", label: "الكل", count: 42 },
          { value: "done", label: "منتهية" },
        ]} />
        <Pagination page={page} pageCount={5} onPage={setPage}
          rangeLabel={`عرض ${(page - 1) * 20 + 1}–${page * 20} من 96`}
          prevLabel="الصفحة السابقة" nextLabel="الصفحة التالية" />
      </Card>

      <section aria-label="كروت ذكية" style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))" }}>
        <SmartCard title="مبيعات اليوم (مثال)" value="12,450 ج.م"
          comparison={{ direction: "up", label: "+8% عن أمس" }}
          period="اليوم حتى الآن" source="من فواتير الكاشير" trend={[4, 6, 5, 8, 7, 10, 9]}
          action={{ label: "افتح سجل المبيعات", onClick: () => {} }} />
        <SmartCard title="قطع راكدة (مثال)" value="37 قطعة"
          comparison={{ direction: "down", label: "−5 عن الأسبوع الماضي" }}
          period="آخر 30 يوم" source="من المخزون"
          action={{ label: "اعمل تخفيض", onClick: () => {} }} />
        <SmartCard title="هامش الربح (مثال)"
          insufficient="البيانات قليلة بعد لحساب هامش موثوق — نحتاج إلى مبيعات أكثر بتكلفة مسجلة." />
      </section>

      <section aria-label="جدول بيانات" className="ds-card" style={{ display: "grid", gap: 16 }}>
        <h2 style={{ margin: 0 }}>جدول بيانات</h2>
        <DataTable ariaLabel="منتجات مثال"
          columns={[
            { key: "product", label: "المنتج" },
            { key: "size", label: "المقاس" },
            { key: "stock", label: "المخزون", numeric: true, sortable: true },
            { key: "sold", label: "المباع", numeric: true, sortable: true },
            { key: "state", label: "الحالة", render: (r) => <StatusBadge tone={r.state}>{r.stateLabel}</StatusBadge> },
          ]}
          rows={rows} rowKey={(r) => r.id} sort={sort}
          onSort={(key) => setSort((s) => ({ key, dir: s.key === key && s.dir === "desc" ? "asc" : "desc" }))}
          selection={{ label: "تحديد", selected, rowLabel: (r) => `حدد ${r.product}`,
            onToggle: (id) => setSelected((prev) => { const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n; }) }}
          totals={["", "الإجمالي", "", 27, 44, ""]}
          footer={{ range: "عرض 1–3 من 3", limitNote: "الفرز والتصفح من الخادم في الصفحات الحقيقية" }} />
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <StatusBadge tone="success">مدفوع</StatusBadge>
          <StatusBadge tone="warning">بانتظار التأكيد</StatusBadge>
          <StatusBadge tone="danger">مرفوض</StatusBadge>
          <StatusBadge tone="info">جديد</StatusBadge>
          <StatusBadge tone="neutral">مسودة</StatusBadge>
        </div>
      </section>

      <section aria-label="حالات صفحة" style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit,minmax(280px,1fr))" }}>
        <div className="ds-card"><PageState kind="loading" title="بيتحمل" /></div>
        <div className="ds-card"><PageState kind="empty-first" title="لا توجد منتجات بعد"
          body="أضف أول منتج ليظهر هنا ويُباع من نقطة البيع والقنوات."
          action={{ label: "ضيف منتج", onClick: () => {} }} /></div>
        <div className="ds-card"><PageState kind="empty-filtered" title="لا توجد نتائج لعوامل التصفية هذه"
          body="جرّب توسّع الفترة أو تمسح الفلاتر."
          action={{ label: "امسح الفلاتر", onClick: () => {} }} /></div>
        <div className="ds-card"><PageState kind="error" title="معرفناش نجيب البيانات"
          body="بياناتك سليمة، المشكلة في الاتصال. جرّب مرة أخرى."
          action={{ label: "حاول مرة أخرى", onClick: () => {} }} /></div>
      </section>

      <section aria-label="تنبيهات وحفظ" style={{ display: "grid", gap: 16 }}>
        <Notice tone="info" title="واتساب غير مربوط بعد">اربط رقمك الحالي لتصل الرسائل إلى هنا.</Notice>
        <Notice tone="warning" title="المخزون قارب يخلص في 3 مقاسات">راجع النواقص قبل ما تخلص.</Notice>
        <Notice tone="danger" title="فشل الحفظ">آخر تغيير لم يُحفظ — راجع الاتصال وحاول مرة أخرى.</Notice>
        <Notice tone="success" title="حُفظ">حُدّثت إعدادات المحل.</Notice>
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center" }}>
          {["saved", "saving", "dirty", "error"].map((s) => (
            <SaveState key={s} state={s} labels={{ saved: "محفوظ", saving: "جارٍ الحفظ…", dirty: "توجد تغييرات غير محفوظة", error: "خطأ في الحفظ" }} />
          ))}
          <DsButton variant="secondary" onClick={() => setSave(save === "saved" ? "dirty" : "saved")}>بدّل حالة الحفظ</DsButton>
          <SaveState state={save} labels={{ saved: "محفوظ", saving: "جارٍ الحفظ…", dirty: "توجد تغييرات غير محفوظة", error: "خطأ في الحفظ" }} />
        </div>
      </section>

      <section aria-label="أزرار وحقول" className="ds-card" style={{ display: "grid", gap: 16 }}>
        <h2 style={{ margin: 0 }}>أزرار وحقول</h2>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-start" }}>
          <DsButton>اعتمد</DsButton>
          <DsButton variant="secondary">إلغاء</DsButton>
          <DsButton variant="ghost">تفاصيل</DsButton>
          <DsButton variant="danger" onClick={() => setDialog(true)}>افصل القناة</DsButton>
          <DsButton disabledReason="اختار منتج الأول">اطبع الملصق</DsButton>
          <DsButton loading>جارٍ الاعتماد</DsButton>
          <DsButton size="sm">صغير</DsButton>
          <DsButton size="lg">كبير لمس</DsButton>
          <IconButton label="الإعدادات"><Settings size={18} aria-hidden /></IconButton>
        </div>
        <div style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit,minmax(240px,1fr))" }}>
          <DsField label="اسم المنتج" htmlFor="ds-name" hint="كما سيراه العميل">
            <DsInput id="ds-name" placeholder="قميص قطن" />
          </DsField>
          <DsField label="المقاس" htmlFor="ds-size" error="اختار مقاس">
            <DsSelect id="ds-size" aria-invalid="true" defaultValue="">
              <option value="" disabled>اختار…</option><option>S</option><option>M</option><option>L</option>
            </DsSelect>
          </DsField>
        </div>
      </section>

      <Card lang="en" dir="ltr">
        <PageHeader title="Page title (EN sample)" description="Same components, English, LTR — states and spacing must hold."
          actions={<DsButton>Primary action</DsButton>} />
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
          <DsButton>Approve</DsButton>
          <DsButton variant="secondary">Cancel</DsButton>
          <DsButton variant="danger">Disconnect</DsButton>
          <StatusBadge tone="success">Paid</StatusBadge>
          <StatusBadge tone="warning">Pending</StatusBadge>
        </div>
      </Card>

      <MoneyBar label="الفرق المستحق (مثال)" value="350 ج.م"
        difference="العميل يدفع 350 ج.م زيادة"
        note="تقدير: يُحسب الفرق من سعر القطعة البديلة ناقص قيمة المرتجع، ويُؤكَّد عند الاعتماد."
        confirmLabel="اعتمد الاستبدال" onConfirm={() => {}} />

      <ProductDialog open={dialog} danger
        title="تفصل قناة واتساب؟"
        body="لن تصل الرسائل الجديدة إلى هنا، وستبقى المحادثات القديمة موجودة. يمكنك الربط مرة أخرى في أي وقت."
        confirmLabel="افصل القناة" cancelLabel="خليها مربوطة"
        onConfirm={() => setDialog(false)} onCancel={() => setDialog(false)} />
    </main>
  );
}
