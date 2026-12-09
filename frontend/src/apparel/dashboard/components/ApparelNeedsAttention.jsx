import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowRight, CheckCircle2, MessageSquare, PackageX, AlertTriangle, ShieldCheck } from "lucide-react";
import { SectionCard, Skeleton } from "@/components/dashboard/ui";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import useSalesStats from "@/hooks/useSalesStats";
import useApprovals from "@/hooks/useApprovals";

const ICONS = {
  approval: ShieldCheck,
  inbox: MessageSquare,
  outOfStock: PackageX,
  lowStock: AlertTriangle,
};

export default function ApparelNeedsAttention() {
  const { lang } = useI18n();
  const isRtl = lang !== "en";
  const live = useSalesStats();
  const approvals = useApprovals();

  const items = [];
  const pending = approvals?.error ? null : approvals?.items?.length ?? null;
  if (pending > 0) {
    items.push({
      id: "ap1",
      type: "approval",
      tone: "primary",
      title: isRtl ? `${pending} موافقة بانتظار مراجعتك` : `${pending} approvals waiting`,
      detail: isRtl ? "إجراءات معلقة محتاجة قرارك قبل ما تتنفذ" : "Pending actions need your decision before they run",
      action: isRtl ? "مراجعة الموافقات" : "Review approvals",
      to: "/settings/agents#approvals",
    });
  }

  const unread = live?.unread ?? 0;
  if (unread > 0) {
    items.push({
      id: "ap2",
      type: "inbox",
      tone: "primary",
      title: isRtl ? `${unread} رسائل غير مقروءة` : `${unread} unread messages`,
      detail: isRtl ? "افتح المحادثات عشان تقرا وترد" : "Open the inbox to read and reply",
      action: isRtl ? "فتح صندوق المحادثات" : "Open inbox",
      to: "/inbox",
    });
  }

  const out = live?.outOfStock ?? 0;
  if (out > 0) {
    items.push({
      id: "ap3",
      type: "outOfStock",
      tone: "destructive",
      title: isRtl ? `${out} مقاسات نفدت` : `${out} variants out of stock`,
      detail: isRtl ? "المقاسات دي مش هتتباع لحد ما تتخزن تاني" : "These variants cannot be sold until restocked",
      action: isRtl ? "إدارة نواقص المقاسات" : "Manage size shortages",
      to: "/cashier/inventory?status=out",
    });
  }

  const low = live?.lowStock ?? 0;
  if (low > 0) {
    items.push({
      id: "ap4",
      type: "lowStock",
      tone: "warning",
      title: isRtl ? `${low} مقاسات قربت تخلص` : `${low} variants running low`,
      detail: isRtl ? "المخزون المتبقي أقل من حد إعادة الطلب" : "Stock is below the reorder level",
      action: isRtl ? "فحص مصفوفة المقاسات" : "Check size matrix",
      to: "/cashier/inventory?status=low",
    });
  }

  const toneRing = {
    warning: "bg-warning/15 text-warning",
    primary: "bg-blue-500/10 text-blue-600 dark:text-blue-400",
    destructive: "bg-destructive/10 text-destructive",
  };

  const loadError = live?.dashboardError || approvals?.error;
  const retryUnavailable = () => {
    if (live?.dashboardError) live.retryDashboard();
    if (approvals?.error) approvals.retry();
  };

  return (
    <SectionCard
      title={isRtl ? "ما يحتاج انتباه في متجر الملابس" : "Apparel Store Action Items"}
      testid="apparel-needs-attention"
    >
      {items.length === 0 && !loadError && (!live || approvals == null) ? (
        <div className="space-y-[3px] py-2">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex items-center gap-[3px]">
              <Skeleton className="h-9 w-9 rounded-lg" />
              <div className="space-y-[3px] flex-1">
                <Skeleton className="h-4 w-1/3" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            </div>
          ))}
        </div>
      ) : loadError && items.length === 0 ? (
        <div role="alert" className="grid min-h-16 place-items-center gap-[3px] py-4 text-center text-xs text-muted-foreground">
          <span>{isRtl ? "تعذر تحميل بعض عناصر الانتباه." : "Some attention items could not be loaded."}</span>
          <button type="button" onClick={retryUnavailable} className="text-primary hover:underline">
            {isRtl ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="flex items-center gap-[3px] py-3 text-xs text-muted-foreground">
          <CheckCircle2 className="h-4 w-4 text-emerald-500 shrink-0" />
          <span>
            {isRtl
              ? "مخزون المقاسات وطلبات الملابس ومحادثات الزبائن جميعها في حالة ممتازة."
              : "Apparel sizes, client inquiries, and store orders are all up to date."}
          </span>
        </div>
      ) : (
        <div className="divide-y divide-border/40 -my-1">
          {items.map((item) => {
            const Icon = ICONS[item.type] || ShieldCheck;
            return (
              <div key={item.id} className="py-2.5 flex items-center justify-between gap-[3px] text-xs">
                <div className="flex items-center gap-[3px] min-w-0">
                  <div className={cn("w-8 h-8 rounded-lg flex items-center justify-center shrink-0", toneRing[item.tone])}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <p className="font-semibold text-foreground leading-snug">{item.title}</p>
                    <p className="text-[11px] text-muted-foreground leading-snug">{item.detail}</p>
                  </div>
                </div>
                <Link
                  to={item.to}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 hover:underline shrink-0"
                >
                  <span>{item.action}</span>
                  {isRtl ? <ArrowLeft className="w-3 h-3" /> : <ArrowRight className="w-3 h-3" />}
                </Link>
              </div>
            );
          })}
          {loadError && (
            <div role="status" className="py-2.5 flex items-center justify-between gap-[3px] text-xs text-muted-foreground">
              <span>{isRtl ? "بعض العناصر تعذر تحميلها." : "Some items could not be loaded."}</span>
              <button type="button" onClick={retryUnavailable} className="text-primary hover:underline shrink-0">
                {isRtl ? "إعادة المحاولة" : "Retry"}
              </button>
            </div>
          )}
        </div>
      )}
    </SectionCard>
  );
}
