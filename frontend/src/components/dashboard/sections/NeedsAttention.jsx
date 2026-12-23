import React from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Boxes, MessageSquare, ShieldCheck, ShoppingBag } from "lucide-react";
import { DashSection, DashSkeleton, DASH_FOCUS } from "@/components/dashboard/DashCard";
import { Notice, PageState } from "@/components/ds";
import "@/components/ds/ds.css";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import useSalesStats from "@/hooks/useSalesStats";
import useApprovals from "@/hooks/useApprovals";

const ICONS = {
  approval: ShieldCheck,
  inbox: MessageSquare,
  inventory: Boxes,
  orders: ShoppingBag,
};

/** يحتاج انتباه — عناصر مشتقة من أرقام حقيقية فقط، والعنصر بيظهر بس
 *  لما رقمه أعلى من صفر: موافقات معلّقة، محادثات غير مقروءة، منتجات
 *  نفدت، ومنتجات مخزونها منخفض. */
export default function NeedsAttention() {
  const t = useT();
  const live = useSalesStats();
  const approvals = useApprovals();

  const items = [];
  const pending = approvals?.error ? null : approvals?.items?.length ?? null;
  if (pending > 0) {
    items.push({
      id: "ap1", type: "approval", tone: "primary",
      title: t("home.attention.approvals.title", { n: approvals?.truncated ? `${pending}+` : pending }),
      detailKey: t("home.attention.approvals.detail"),
      actionKey: t("home.attention.approvals.action"), to: "/settings/agents/console#approvals",
    });
  }
  const unread = live?.unread ?? 0;
  if (unread > 0) {
    items.push({
      id: "ap2", type: "inbox", tone: "primary",
      title: t("home.attention.inbox.title", { n: unread }),
      detailKey: t("home.attention.inbox.detail"),
      actionKey: t("home.attention.inbox.action"), to: "/inbox",
    });
  }
  const out = live?.outOfStock ?? 0;
  if (out > 0) {
    items.push({
      id: "ap3", type: "inventory", tone: "destructive",
      title: t("home.attention.outOfStock.title", { n: out }),
      detailKey: t("home.attention.outOfStock.detail"),
      actionKey: t("home.attention.outOfStock.action"), to: "/cashier/inventory",
    });
  }
  const low = live?.lowStock ?? 0;
  if (low > 0) {
    items.push({
      id: "ap4", type: "inventory", tone: "warning",
      title: t("home.attention.lowStock.title", { n: low }),
      detailKey: t("home.attention.lowStock.detail"),
      actionKey: t("home.attention.lowStock.action"), to: "/cashier/inventory",
    });
  }

  const toneRing = {
    warning: "bg-[var(--ds-warning-soft)] text-[var(--ds-warning)]",
    primary: "bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]",
    destructive: "bg-[var(--ds-danger-soft)] text-[var(--ds-danger)]",
  };
  const loadError = live?.dashboardError || approvals?.error;
  const retryUnavailable = () => {
    if (live?.dashboardError) live.retryDashboard();
    if (approvals?.error) approvals.retry();
  };

  return (
    <DashSection title={t("home.needsAttention.title")} testid="needs-attention">
      {!live && approvals == null ? (
        <div className="space-y-4 py-2">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex items-center gap-3">
              <DashSkeleton className="h-9 w-9 rounded-lg" />
              <div className="flex-1 space-y-4">
                <DashSkeleton className="h-3.5 w-2/5" />
                <DashSkeleton className="h-3 w-3/5" />
              </div>
            </div>
          ))}
        </div>
      ) : !live || approvals == null ? (
        <div role="status" className="py-3 text-center text-[13px] text-[var(--ds-ink-muted)]">{t("common.loading", "Loading current signals…")}</div>
      ) : items.length === 0 && loadError ? (
        <PageState
          kind="error"
          title={t("home.attention.loadError", "Some attention items could not be loaded.")}
          action={{ label: t("common.retry", "Retry"), onClick: retryUnavailable }}
        />
      ) : items.length === 0 ? (
        <Notice tone="success" title={t("home.allCaughtUp")}>{t("home.allCaughtUpDesc")}</Notice>
      ) : (
        <>
        {loadError && (
          <div className="mb-2">
            <Notice tone="warning" action={{ label: t("common.retry", "Retry"), onClick: retryUnavailable }}>
              {t("home.attention.loadError", "Some attention items could not be loaded.")}
            </Notice>
          </div>
        )}
        <ul className="divide-y divide-[var(--ds-line)]">
          {items.map((item) => {
            const Icon = ICONS[item.type] || MessageSquare;
            return (
              <li key={item.id} data-testid={`attention-${item.type}`}>
                <Link
                  to={item.to}
                  className={`group -mx-1 flex items-center gap-3 rounded-lg px-1 py-3 transition-colors first:pt-1 last:pb-1 hover:bg-[var(--ds-surface-subtle)] ${DASH_FOCUS}`}
                >
                  <span className={cn("h-9 w-9 shrink-0 rounded-lg grid place-items-center", toneRing[item.tone])}>
                    <Icon className="h-[18px] w-[18px]" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[14px] font-medium leading-snug">{item.title}</div>
                    <div className="text-[12px] leading-snug text-[var(--ds-ink-muted)]">{item.detailKey}</div>
                  </div>
                  <span className="ms-auto inline-flex shrink-0 items-center gap-1 text-[12px] font-semibold text-[var(--ds-link)]">
                    {item.actionKey}
                    <ArrowRight className="h-3.5 w-3.5 rtl:-scale-x-100" />
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
        </>
      )}
    </DashSection>
  );
}
