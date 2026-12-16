import { Printer } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import PageHero from "@/cashier/components/ui-kit/PageHero";
import { BTN_PRIMARY } from "@/cashier/components/ui-kit/ledgerStyles";
import { fmtInt } from "@/cashier/lib/format";

// شريط عنوان شاشة الملصقات مع زر المعاينة والطباعة.
export default function LabelsHero({ totalLabels, onPreview }) {
  return (
    <PageHero
      title="طباعة الباركود"
      description="اسحب كميات فاتورة التوريد التي دخلت المتجر أو أدخل الأعداد يدوياً، ثم اطبع الملصقات بأسعارها"
    >
      <Button className={BTN_PRIMARY} disabled={!totalLabels} onClick={onPreview}>
        <Printer className="h-4 w-4 shrink-0 !text-white" />
        <span className="!text-white font-semibold">
          {`معاينة وطباعة${totalLabels ? ` ${fmtInt(totalLabels)} ملصق` : ""}`}
        </span>
      </Button>
    </PageHero>
  );
}