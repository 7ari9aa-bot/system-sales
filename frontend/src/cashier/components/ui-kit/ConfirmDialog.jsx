import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/cashier/components/ui/alert-dialog";
import { cn } from "@/cashier/lib/utils";
import { useOptionalLang, useOptionalT } from "@/lib/i18n";

// نافذة تأكيد موحّدة للحذف والإلغاء والعمليات الحساسة.
export default function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  cancelLabel,
  tone = "danger",
  onConfirm,
  children,
}) {
  const t = useOptionalT();
  const dir = useOptionalLang() === "ar" ? "rtl" : "ltr";
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent dir={dir} className="max-w-md">
        <AlertDialogHeader>
          <AlertDialogTitle className="font-heading text-base">{title}</AlertDialogTitle>
          {description && <AlertDialogDescription className="leading-relaxed">{description}</AlertDialogDescription>}
        </AlertDialogHeader>
        {children}
        <AlertDialogFooter className="gap-2">
          <AlertDialogCancel className="mt-0">{cancelLabel ?? t("cashier.shared.cancel", "إلغاء")}</AlertDialogCancel>
          <AlertDialogAction
            onClick={onConfirm}
            className={cn(
              tone === "danger" && "bg-destructive text-destructive-foreground hover:bg-destructive/90",
              tone === "primary" && "bg-primary text-primary-foreground hover:bg-primary/90",
            )}
          >
            {confirmLabel ?? t("cashier.shared.confirm", "تأكيد")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}