import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  DataTable, DsButton, DsField, DsInput, FilterBar, IconButton, MoneyBar,
  Notice, PageHeader, PageState, Pagination, SaveState, SearchInput,
  SmartCard, StatusBadge, Tabs,
} from "./index.jsx";
import DesignSystem from "@/pages/DesignSystem";
import { AuthContext } from "@/lib/AuthContext";
import { MemoryRouter } from "react-router-dom";

const html = (node) => renderToStaticMarkup(node);

describe("shared design components", () => {
  it("smart card carries value, comparison, period, source and action", () => {
    const out = html(<SmartCard title="مبيعات" value="100" period="اليوم" source="من الكاشير"
      comparison={{ direction: "up", label: "+5%" }} action={{ label: "افتح", onClick() {} }} />);
    for (const s of ["مبيعات", "100", "+5%", "اليوم", "من الكاشير", "افتح"]) expect(out).toContain(s);
  });
  it("smart card refuses to invent a number on insufficient data", () => {
    const out = html(<SmartCard title="هامش" value="999" insufficient="بيانات قليلة" />);
    expect(out).toContain("بيانات قليلة");
    expect(out).not.toContain("999");
  });
  it("status badge is icon + text, never colour alone", () => {
    const out = html(<StatusBadge tone="danger">نافد</StatusBadge>);
    expect(out).toContain("نافد");
    expect(out).toContain("<svg");
  });
  it("data table renders honest footer, limit disclosure and totals", () => {
    const out = html(<DataTable ariaLabel="t"
      columns={[{ key: "name", label: "الاسم" }, { key: "qty", label: "الكمية", numeric: true, sortable: true }]}
      rows={[{ id: 1, name: "قميص", qty: 3 }]} rowKey={(r) => r.id}
      sort={{ key: "qty", dir: "desc" }} onSort={() => {}}
      totals={["الإجمالي", 3]}
      footer={{ range: "عرض 1–1 من 40", limitNote: "محمّل أول 40 بس" }} />);
    for (const s of ["عرض 1–1 من 40", "محمّل أول 40 بس", "الإجمالي", "aria-sort"]) expect(out).toContain(s);
  });
  it("page states cover loading, empties and error with actions", () => {
    expect(html(<PageState kind="loading" title="بيتحمل" />)).toContain("ds-skeleton");
    expect(html(<PageState kind="empty-filtered" title="فاضي" action={{ label: "امسح", onClick() {} }} />)).toContain("امسح");
    expect(html(<PageState kind="error" title="خطأ" />)).toContain('role="alert"');
  });
  it("notice, save state, money bar and disabled reason announce themselves", () => {
    expect(html(<Notice tone="danger" title="فشل">جرب تاني</Notice>)).toContain('role="alert"');
    expect(html(<SaveState state="saving" labels={{ saving: "بيتحفظ" }} />)).toContain("aria-live");
    const bar = html(<MoneyBar label="الفرق" value="50" difference="العميل يدفع زيادة"
      confirmLabel="اعتمد" onConfirm={() => {}} note="تقدير" />);
    for (const s of ["الفرق", "50", "العميل يدفع زيادة", "اعتمد", "تقدير"]) expect(bar).toContain(s);
    const btn = html(<DsButton disabledReason="اختار منتج">اطبع</DsButton>);
    expect(btn).toContain("disabled");
    expect(btn).toContain("اختار منتج");
  });
  it("button loading state is busy, disabled and labelled", () => {
    const out = html(<DsButton loading>اعتمد</DsButton>);
    expect(out).toContain("disabled");
    expect(out).toContain('aria-busy="true"');
    expect(out).toContain("اعتمد");
    expect(html(<DsButton size="lg">كبير</DsButton>)).toContain("ds-btn--lg");
  });
  it("icon button carries its accessible name", () => {
    const out = html(<IconButton label="الإعدادات"><span /></IconButton>);
    expect(out).toContain('aria-label="الإعدادات"');
    expect(out).toContain('title="الإعدادات"');
  });
  it("field wires hint and error to the control for screen readers", () => {
    const hinted = html(<DsField label="الاسم" htmlFor="n" hint="كما سيراه العميل"><DsInput id="n" /></DsField>);
    expect(hinted).toContain("aria-describedby=");
    expect(hinted).toContain("كما سيراه العميل");
    const errored = html(<DsField label="المقاس" htmlFor="s" error="اختار مقاس"><DsInput id="s" /></DsField>);
    expect(errored).toContain('aria-invalid="true"');
    expect(errored).toContain("aria-describedby=");
  });
  it("scaffold components announce state honestly", () => {
    const head = html(<PageHeader title="الطلبات" description="وصف" actions={<DsButton>جديد</DsButton>} />);
    expect(head).toContain("<h1>الطلبات</h1>");
    const tabs = html(<Tabs ariaLabel="t" value="all" onChange={() => {}}
      items={[{ value: "needs", label: "يحتاج إجراء", count: 3 }, { value: "all", label: "الكل" }]} />);
    expect(tabs).toContain('aria-current="true"');
    expect(tabs).toContain("3");
    const first = html(<Pagination page={1} pageCount={5} onPage={() => {}}
      rangeLabel="عرض 1–20 من 96" prevLabel="السابق" nextLabel="التالي" />);
    expect(first).toContain("عرض 1–20 من 96");
    expect(first).toContain("disabled");
    const search = html(<SearchInput label="ابحث" clearLabel="امسح" value="قميص"
      onChange={() => {}} onClear={() => {}} />);
    expect(search).toContain('aria-label="امسح"');
    expect(html(<FilterBar ariaLabel="أدوات"><span>فلتر</span></FilterBar>)).toContain('role="toolbar"');
  });
  it("gallery renders every component family on sample data", () => {
    const out = html(<MemoryRouter><AuthContext.Provider value={{ user: { is_platform_admin: true }, authChecked: true }}><DesignSystem /></AuthContext.Provider></MemoryRouter>);
    for (const s of ["نظام تصميم FIHRIST", "كثافة عمل", "كثافة دفتر (كاشير)", "جدول بيانات", "اعتمد الاستبدال", "محفوظ", "يحتاج إجراء", "Page title (EN sample)"]) {
      expect(out).toContain(s);
    }
  });
});
