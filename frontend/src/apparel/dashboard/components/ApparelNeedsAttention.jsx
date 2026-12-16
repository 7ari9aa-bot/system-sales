import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowRight, CheckCircle2, MessageSquare, ShieldCheck } from "lucide-react";
import { SectionCard, Skeleton } from "@/components/dashboard/ui";
import { useI18n } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import useSalesStats from "@/hooks/useSalesStats";
import useApprovals from "@/hooks/useApprovals";

const ICONS = {
  approval: ShieldCheck,
  inbox: MessageSquare,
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
      detail: isRtl ? "إجراءات معلّقة تحتاج إلى قرارك قبل تنفيذها" : "Pending actions need your decision before they run",
      action: isRtl ? "مراجعة الموافقات" : "Review approvals",
      to: "/settings/agents/console#approvals",
    });
  }

  const unread = live?.unread ?? 0;
  if (unread > 0) {
    items.push({
      id: "ap2",
      type: "inbox",
      tone: "primary",
      title: isRtl ? `${unread} رسائل غير مقروءة` : `${unread} unread messages`,
      detail: isRtl ? "افتح المحادثات للقراءة والرد" : "Open the inbox to read and reply",
      action: isRtl ? "فتح صندوق المحادثات" : "Open inbox",
      to: "/inbox",
    });
  }

  const toneRing = {
    primary: "bg-blue-500/10 text-blue-600 dark:text-blue-400",
  };

  // Stock shortages are NOT repeated here: the inventory card directly
  // below and the sidebar badge already carry them. But the card must
  // not VANISH when decisions/messages clear (live 2026-12-11: unread
  // corrected to 0 and the whole strip disappeared, jumping the page
  // and reading as broken). It stays with a scoped all-clear that
  // claims nothing about stock.
  const loadError = live?.dashboardError || approvals?.error;
  const retryUnavailable = () => {
    if (live?.dashboardError) live.retryDashboard();
    if (approvals?.error) approvals.retry();
  };

  // P1 2026-12-16: all-clear is one line, not a full card saying nothing —
  // but it stays present (live21: a vanishing strip jumped the page).
  if (items.length === 0 && !loadError && live && approvals != null) {
    return (
      <p
        role="status"
        data-testid="apparel-needs-attention"
        className="flex items-center gap-2 rounded-2xl border border-border bg-card px-4 py-2.5 text-[13px] text-muted-foreground"
      >
        <CheckCircle2 className="h-4 w-4 shrink-0 text-success" />
        {isRtl ? "لا موافقات أو رسائل تحتاج قرارك الآن." : "No approvals or messages need your decision."}
      </p>
    );
  }

  return (
    <SectionCard
      title={isRtl ? "ما يحتاج انتباه في متجر الملابس" : "Apparel Store Action Items"}
      testid="apparel-needs-attention"
    >
      {items.length === 0 && !loadError && (!live || approvals == null) ? (
        <div className="space-y-4 py-2">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex items-center gap-3">
              <Skeleton className="h-9 w-9 rounded-lg" />
              <div className="space-y-4 flex-1">
                <Skeleton className="h-4 w-1/3" />
                <Skeleton className="h-3 w-2/3" />
              </div>
            </div>
          ))}
        </div>
      ) : items.length === 0 && !loadError ? (
        <div role="status" className="flex min-h-12 items-center gap-3 rounded-xl bg-success/5 px-3 py-2.5">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-success" />
          <div className="min-w-0">
            <p className="text-[13px] font-semibold">{isRtl ? "لا توجد موافقات أو رسائل تحتاج إلى قرارك" : "No approvals or messages need your decision"}</p>
            <p className="text-[12px] text-muted-foreground">{isRtl ? "أي موافقة معلقة أو رسالة غير مقروءة هتظهر هنا." : "Pending approvals and unread messages will appear here."}</p>
          </div>
        </div>
      ) : loadError && items.length === 0 ? (
        <div role="alert" className="grid min-h-16 place-items-center gap-3 py-4 text-center text-xs text-muted-foreground">
          <span>{isRtl ? "تعذر تحميل بعض عناصر الانتباه." : "Some attention items could not be loaded."}</span>
          <button type="button" onClick={retryUnavailable} className="text-primary hover:underline">
            {isRtl ? "إعادة المحاولة" : "Retry"}
          </button>
        </div>
      ) : (
        <div className="divide-y divide-border/40 -my-1">
          {items.map((item) => {
            const Icon = ICONS[item.type] || ShieldCheck;
            return (
              <Link key={item.id} to={item.to} className="group py-2.5 flex items-center gap-3 text-xs">
                <div className="flex items-center gap-3 min-w-0">
                  <div className={cn("w-8 h-8 rounded-lg flex items-center justify-center shrink-0", toneRing[item.tone])}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <p className="font-semibold text-foreground leading-snug">{item.title}</p>
                    <p className="text-[11px] text-muted-foreground leading-snug">{item.detail}</p>
                  </div>
                </div>
                <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-600 dark:text-blue-400 group-hover:underline shrink-0">
                  <span>{item.action}</span>
                  {isRtl ? <ArrowLeft className="w-3 h-3" /> : <ArrowRight className="w-3 h-3" />}
                </span>
              </Link>
            );
          })}
          {loadError && (
            <div role="status" className="py-2.5 flex items-center justify-between gap-3 text-xs text-muted-foreground">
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
