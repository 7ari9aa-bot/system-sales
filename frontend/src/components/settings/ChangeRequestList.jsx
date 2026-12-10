import React from "react";
import { Check, X, Clock } from "lucide-react";
import { useT } from "@/lib/i18n";
import { SettingsButton } from "@/components/settings/ui";
import { Badge } from "@/components/dashboard/ui";

/**
 * Lists pending and resolved change requests for APPROVAL_REQUIRED settings.
 * A second admin can approve or reject pending requests inline.
 * Shows the status (pending_approval / approved / rejected) and the
 * submitted-by and reason metadata.
 */
export const STATUS_META = {
  pending_approval: { labelAr: "بانتظار الموافقة", labelEn: "Pending", tone: "warning", Icon: Clock },
  approved: { labelAr: "تمت الموافقة", labelEn: "Approved", tone: "success", Icon: Check },
  rejected: { labelAr: "مرفوض", labelEn: "Rejected", tone: "error", Icon: X },
  // The backend walks a request through applying -> applied/failed after approval, and
  // parks it as stale when a key moved while it waited. A request in one of those states
  // used to render as "pending", which is the one thing it is not.
  applying: { labelAr: "جارٍ التطبيق", labelEn: "Applying", tone: "warning", Icon: Clock },
  applied: { labelAr: "طُبّق", labelEn: "Applied", tone: "success", Icon: Check },
  failed: { labelAr: "فشل التطبيق", labelEn: "Failed", tone: "error", Icon: X },
  stale: { labelAr: "تغيّرت القيمة أثناء الانتظار", labelEn: "Stale", tone: "error", Icon: X },
  cancelled: { labelAr: "ملغي", labelEn: "Cancelled", tone: "error", Icon: X },
  expired: { labelAr: "منتهي", labelEn: "Expired", tone: "error", Icon: X },
};

export default function ChangeRequestList({
  changeRequests = [],
  onApprove,
  onReject,
  isAr,
}) {
  const t = useT();
  if (changeRequests.length === 0) return null;

  return (
    <div className="rounded-lg border border-border rounded-2xl border border-border bg-card shadow-card p-3 space-y-2">
      <div className="text-[13px] font-semibold">
        {t("settings.changeRequests.title")}
        <span className="ml-2 text-[11px] font-normal text-muted-foreground">
          ({changeRequests.length})
        </span>
      </div>
      {changeRequests.map((req) => {
        const meta = STATUS_META[req.status] || STATUS_META.pending_approval;
        const Icon = meta.Icon;
        const isPending = req.status === "pending_approval";

        return (
          <div
            key={req.id}
            className="rounded-md border border-border/50 px-2.5 py-2 space-y-1.5"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap gap-1.5 text-[11.5px] text-muted-foreground">
                  {Object.entries(req.changes || {}).map(([key, val]) => (
                    <code key={key} className="text-foreground">
                      {key} → {String(val)}
                    </code>
                  ))}
                </div>
                {req.reason && (
                  <div className="mt-0.5 text-[11px] text-muted-foreground italic">
                    {req.reason}
                  </div>
                )}
              </div>
              <Badge tone={meta.tone} className="shrink-0">
                <Icon className="mr-1 h-3 w-3" />
                {isAr ? meta.labelAr : meta.labelEn}
              </Badge>
            </div>
            {isPending && (
              <div className="flex items-center gap-2 pt-1">
                <SettingsButton
                  size="sm"
                  variant="secondary"
                  className="h-7 text-[11.5px]"
                  onClick={() => onApprove(req.id)}
                >
                  <Check className="h-3 w-3" />
                  {t("settings.changeRequests.approve")}
                </SettingsButton>
                <SettingsButton
                  size="sm"
                  variant="secondary"
                  className="h-7 text-[11.5px]"
                  onClick={() => onReject(req.id)}
                >
                  <X className="h-3 w-3" />
                  {t("settings.changeRequests.reject")}
                </SettingsButton>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
