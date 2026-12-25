import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { moneyCents } from "@/lib/money";
import { formatCurrency } from "@/lib/regional";

/**
 * Door-refusal history on the customer profile. A refusal is a full
 * refused shipment or a partial door refusal — wrong address / no
 * answer never count (server definition). Warn-only: no auto-block,
 * no invented deposit; the shop's deposit policy stays the rule.
 */
export default function CustomerRefusals({ refusals }) {
  const t = useT();
  const { lang } = useI18n();
  if (!refusals || refusals.total <= 0) return null;
  const last = refusals.events?.[0];
  return (
    <div className="rounded-xl border border-warning/40 bg-warning/5 p-4 space-y-1">
      <h4 className="text-[14px] font-semibold">{t("customers.refusals.title")}</h4>
      <p className="text-[14px] text-muted-foreground">
        {t("customers.refusals.summary", {
          full: refusals.full,
          partial: refusals.partial,
          recent: refusals.recent_180d,
        })}
      </p>
      {last && (
        <p className="text-[13px] text-muted-foreground">
          {t("customers.refusals.last", {
            date: last.at
              ? new Date(last.at).toLocaleDateString(lang === "ar" ? "ar-EG-u-nu-latn" : "en-US", {
                  day: "numeric",
                  month: "short",
                  year: "numeric",
                })
              : "—",
            number: last.order_number,
          })}
        </p>
      )}
      {moneyCents(refusals.fee_due) > 0 && (
        <p className="text-[13px] font-semibold text-destructive">
          {t("customers.refusals.feeDue", {
            amount: formatCurrency(Number(refusals.fee_due)),
          })}
        </p>
      )}
    </div>
  );
}
