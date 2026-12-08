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
      title: isRtl ? `${pending} موافقة معلقة على خصومات أو تصفيات` : `${pending} pending seasonal discounts`,
      detail: isRtl ? "مراجعة وتأكيد أسعار التخفيضات وموافقات الكاشير" : "Review cashier discount overrides and markdown requests",
      action: isRtl ? "مراجعة الموافقات" : "Review approvals",
      to: "/settings/agents",
    });
  }

  const unread = live?.unread ?? 0;
  if (unread > 0) {
    items.push({
      id: "ap2",
      type: "inbox",
      tone: "primary",
      title: isRtl ? `${unread} محادثات واستفسارات مقاسات غير مقروءة` : `${unread} unread customer fashion inquiries`,
      detail: isRtl ? "زبائن يستفسرون عن توفر مقاسات وألوان في الفروع" : "Customers asking about size/color availability in branches",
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
      title: isRtl ? `${out} تركيبة (لون × مقاس) نفدت بالكامل من المخزون` : `${out} combinations (colour x size) completely out of stock`,
      detail: isRtl ? "يُنصح بإصدار أمر توريد للمصنع أو ورش التفصيل" : "Recommend raising a purchase order to workshops or suppliers",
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
      title: isRtl ? `${low} تركيبة (لون × مقاس) اقتربت من حد الأمان وإعادة الطلب` : `${low} combinations (colour x size) below reorder threshold`,
      detail: isRtl ? "المخزون المتبقي أقل من حد التنبيه لكل فرع" : "Stock level is below branch safety threshold",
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
        <div className="space-y-3 py-2">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex items-center gap-3.5">
              <Skeleton className="h-9 w-9 rounded-lg" />
              <div className="space-y-1.5 flex-1">
                <Skeleton className="h-4 w-1/3" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            </div>
          ))}
        </div>
      ) : loadError ? (
        <div role="alert" className="grid min-h-16 place-items-center gap-2 py-4 text-center text-xs text-muted-foreground">
          <span>{live?.dashboardError || approvals?.error}</span>
          <button type="button" onClick={retryUnavailable} className="text-primary hover:underline">
            {isRtl ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="flex items-center gap-2.5 py-3 text-xs text-muted-foreground">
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
              <div key={item.id} className="py-2.5 flex items-center justify-between gap-3 text-xs">
                <div className="flex items-center gap-3 min-w-0">
                  <div className={cn("w-8 h-8 rounded-lg flex items-center justify-center shrink-0", toneRing[item.tone])}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <p className="font-semibold text-foreground truncate">{item.title}</p>
                    <p className="text-[11px] text-muted-foreground truncate">{item.detail}</p>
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
        </div>
      )}
    </SectionCard>
  );
}
