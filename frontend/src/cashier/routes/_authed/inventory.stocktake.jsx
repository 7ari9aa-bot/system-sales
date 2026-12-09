import { ClipboardList } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/cashier/components/ui/button";
import PageHeader from "@/cashier/components/ui-kit/PageHeader";
import StocktakeTable from "@/cashier/components/inventory/StocktakeTable";
import { stocktakeErrorMessage } from "@/cashier/api/stocktakeAdapter";
import { useOpenStocktake, useOpenStocktakeId, useStocktakeSheet } from "@/cashier/api/useStocktake";

const Notice = ({ children, role }) => (
  <div role={role} className="rounded-2xl border border-[#E3DED4] bg-white p-[3px] text-center text-[13px]">{children}</div>
);

export default function StocktakePage() {
  const openId = useOpenStocktakeId();
  const start = useOpenStocktake();
  const { sheet, known, isLoading, error, refetch: refetchSheet } = useStocktakeSheet(openId.data);

  let body;
  if (openId.isLoading || (openId.data && isLoading)) {
    body = <Notice role="status">جارٍ تحميل الجرد…</Notice>;
  } else if (openId.isError || error) {
    const denied = (openId.error ?? error)?.status === 403;
    body = (
      <Notice role="alert">
        <p>{denied ? "الجرد من صلاحيات المدير أو المالك فقط. يُرجى مراجعة إدارة المتجر لفتح الجرد." : "تعذّر تحميل بيانات الجرد، يُرجى المحاولة مرة أخرى."}</p>
        {!denied && (
          <Button
            variant="outline"
            className="mt-[3px] min-h-10"
            onClick={() => {
              openId.refetch?.();
              refetchSheet?.();
            }}
          >
            إعادة المحاولة
          </Button>
        )}
      </Notice>
    );
  } else if (!openId.data || !sheet) {
    body = (
      <Notice>
        <ClipboardList className="mx-auto mb-[3px] h-8 w-8 text-muted-foreground" />
        <p className="mb-1 font-semibold text-[15px] text-[#2A2622]">لا يوجد جرد مفتوح حالياً</p>
        <p className="mb-[3px] text-xs leading-relaxed text-muted-foreground">
          عند بدء الجرد، يسجل النظام الكميات الحالية كنقطة بداية. يمكنك متابعة البيع كالمعتاد أثناء العد دون أي قلق، ولن تتأثر حركة المبيعات.
        </p>
        <Button
          disabled={start.isPending}
          onClick={() => start.mutate(undefined, { onError: (e) => toast.error(stocktakeErrorMessage(e, "open")) })}
        >
          بدء جرد فعلي جديد
        </Button>
      </Notice>
    );
  } else {
    body = <StocktakeTable key={sheet.id} sheet={sheet} known={known} />;
  }

  return (
    <div className="flex animate-fade-up flex-col gap-[3px]">
      <PageHeader
        title="الجرد الفعلي للمخزون"
        description="قم بعدّ الأصناف المتوفرة في المحل وأدخل الكمية الفعلية. يظهر الفرق فوراً ولا تُعدّل الأرصدة إلا بعد اعتمادك النهائي."
      />
      {body}
    </div>
  );
}
