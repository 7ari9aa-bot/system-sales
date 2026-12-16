import { FileSpreadsheet, Printer } from "lucide-react";
import { Link } from "react-router-dom";
import { HERO, HERO_BAR, HERO_BTN } from "@/cashier/components/products/formStyles";

// رأس الشاشة كامل العرض بلون ثابت: عنوان الشاشة ووصفها وشريط الأزرار.
// لا صورة مولّدة ولا تدرّج (P5).
export default function ProductEditorHero({ title, subtitle, sku, canPrint, onPrintLabels }) {
  return (
    <div className={HERO}>
      <div className="relative z-[2]">
        <div className="flex flex-wrap items-center gap-3">
          <h1 title={title} className="font-heading line-clamp-2 max-w-full text-[24px] font-extrabold leading-[1.2] tracking-[-.03em] sm:text-[30px] text-foreground">{title}</h1>
          {sku && <span className="num rounded-lg border px-2.5 py-1 text-xs font-semibold border-border bg-card text-muted-foreground">{sku}</span>}
        </div>
        <p className="mt-1.5 max-w-[760px] text-[14px] text-muted-foreground">{subtitle}</p>
        <div className={HERO_BAR}>
          <button type="button" className={HERO_BTN} disabled={!canPrint} onClick={onPrintLabels}>
            <Printer className="h-[18px] w-[18px]" />
            طباعة الباركودات
          </button>
          {!sku && (
            <Link
              to="/cashier/inventory/import"
              className={HERO_BTN}
              title="إدخال واستيراد كميات وموديلات متعددة دفعة واحدة من ملف Excel أو لصق مباشر"
            >
              <FileSpreadsheet className="h-[18px] w-[18px]" />
              استيراد من ملف Excel
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}
