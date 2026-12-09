import { Ban, Eye, History, MoreHorizontal, Printer, Repeat2 } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { uiDir } from "@/cashier/lib/format";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/cashier/components/ui/dropdown-menu";

// قائمة إجراءات لكل صف في سجل المبيعات.
//
// `voidUnavailableReason`: when set, the void entry is disabled AND says why up front —
// a void refunds from the open drawer, so a reader with no shift open must be told before
// they open the dialog, not after they confirm.
export default function InvoiceRowActions({ invoice, onView, onPrint, onReturn, onLog, onVoid, voidUnavailableReason = null }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="h-10 w-10 rounded-lg text-muted-foreground transition-colors hover:bg-[#F6F0E6] hover:text-muted-foreground focus-visible:outline focus-visible:outline-2 focus-visible:outline-[#F97316] focus-visible:ring-0"
          aria-label={`إجراءات الفاتورة ${invoice.number}`}
        >
          <MoreHorizontal className="h-4 w-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56" dir={uiDir()}>
        <DropdownMenuLabel className="num text-xs text-muted-foreground">{invoice.number}</DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem className="gap-[3px]" onSelect={() => onView(invoice)}>
          <Eye className="h-4 w-4" />
          عرض تفاصيل الفاتورة
        </DropdownMenuItem>
        <DropdownMenuItem className="gap-[3px]" onSelect={() => onPrint(invoice)}>
          <Printer className="h-4 w-4" />
          طباعة / إعادة طباعة
        </DropdownMenuItem>
        <DropdownMenuItem
          className="gap-[3px]"
          disabled={invoice.status === "cancelled"}
          title={invoice.status === "cancelled" ? "فاتورة ملغاة — البيع لم يتم، فلا استرجاع ولا استبدال" : undefined}
          onSelect={() => onReturn(invoice)}
        >
          <Repeat2 className="h-4 w-4" />
          استرجاع أو استبدال
          {invoice.status === "cancelled" ? (
            <span className="text-[11px] font-normal text-muted-foreground">ملغاة</span>
          ) : null}
        </DropdownMenuItem>
        <DropdownMenuItem className="gap-[3px]" onSelect={() => onLog(invoice)}>
          <History className="h-4 w-4" />
          سجل العمليات
        </DropdownMenuItem>
        {onVoid ? (
          <>
            <DropdownMenuSeparator />
            {/* إلغاء فاتورة معتمدة: مستند عكسي، مش مرتجع. ممنوع لو الفاتورة ملغية أو رجع منها حاجة. */}
            <DropdownMenuItem
              className="gap-[3px] text-destructive focus:text-destructive"
              disabled={invoice.status === "cancelled" || Number(invoice.returnedQty ?? 0) > 0 || Boolean(voidUnavailableReason)}
              title={voidUnavailableReason ?? undefined}
              onSelect={() => onVoid(invoice)}
            >
              <Ban className="h-4 w-4" />
              <span className="flex flex-col items-start gap-0.5">
                <span>إلغاء الفاتورة (Void)</span>
                {voidUnavailableReason ? (
                  <span className="text-[11px] font-normal text-muted-foreground">{voidUnavailableReason}</span>
                ) : null}
              </span>
            </DropdownMenuItem>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}