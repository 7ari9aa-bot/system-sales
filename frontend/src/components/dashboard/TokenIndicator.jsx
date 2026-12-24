import React from "react";
import { useNavigate } from "react-router-dom";
import { Gauge, ChevronDown } from "lucide-react";
import { formatCount, formatCurrency } from "@/lib/regional";
import { cn } from "@/lib/utils";
import useUsageSummary from "@/hooks/useUsageSummary";
import { loadSettingsAccess } from "@/lib/settingsAccess";
import { useT } from "@/lib/i18n";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

/** Compact token count: 950 / 12.5K / 1.01M — the old K-only format
 *  printed 1012.6K for a million tokens (live 2026-12-11). */
export function formatTokens(tokens) {
  const n = Number(tokens) || 0;
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (Math.abs(n) >= 1000) return `${(n / 1000).toFixed(1)}K`;
  return `${n}`;
}

/** مؤشر استهلاك الذكاء — أرقام حقيقية من /ai/usage/summary: التوكنز
 *  المستهلكة (in+out) ومصروف الفترة. مفيش «حد باقة» من الـbackend
 *  فمش بنعرض حد وهمي.
 *
 *  A Radix DropdownMenu like the bell/help beside it (live 2026-12-11):
 *  the hand-rolled popover only listened for mousedown outside, and a
 *  Radix trigger's pointerdown preventDefault suppresses that mousedown
 *  — so opening Help left this menu open underneath it, and Escape
 *  never closed it. One menu system: opening any header menu closes
 *  the others, Escape/outside-click close this one too. */
export default function TokenIndicator() {
  const [open, setOpen] = React.useState(false);
  const navigate = useNavigate();
  const t = useT();
  // /ai/usage/summary is billing:read-gated (PR 473). A member without it
  // used to collect a 403 and a broken "—" chip on every page; the
  // indicator simply does not exist for them, and the request never
  // fires. Unknown (still loading / read failed) also renders nothing:
  // hiding a courtesy chip beats flashing a broken one.
  const [mayReadBilling, setMayReadBilling] = React.useState(false);
  React.useEffect(() => {
    let alive = true;
    loadSettingsAccess()
      .then((access) => alive && setMayReadBilling(access.permissions.has("billing:read")))
      .catch(() => alive && setMayReadBilling(false));
    return () => { alive = false; };
  }, []);
  const usage = useUsageSummary(mayReadBilling);
  if (!mayReadBilling) return null;

  const tokens = usage?.totals ? (usage.totals.tokens_in ?? 0) + (usage.totals.tokens_out ?? 0) : null;
  const cost = usage?.totals?.cost ?? null;

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex min-w-[92px] items-center justify-center gap-2 h-9 px-2.5 rounded-lg border border-border text-[12.5px] font-medium hover:bg-surface transition-colors cursor-pointer outline-none"
          title={t("ai.stat.tokens")}
          aria-label={t("ai.usage.title")}
        >
          <Gauge className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="tabular-nums hidden sm:inline" dir="ltr">
            {tokens == null ? "—" : formatTokens(tokens)}
          </span>
          <ChevronDown className={cn("h-3.5 w-3.5 text-muted-foreground transition-transform", open && "rotate-180")} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64 rounded-xl border border-border bg-popover shadow-lg p-3 animate-fade-in">
        <div className="flex items-center justify-between mb-1">
          <span className="text-[12.5px] font-semibold">{t("ai.usage.title")}</span>
        </div>
        {usage?.error && <div role="status" className="mb-2 flex items-center justify-between gap-3 text-[11px] text-muted-foreground">
          <span>{usage.error}</span>
          <button type="button" onClick={usage.retry} className="shrink-0 text-primary hover:underline">{t("common.retry", "Retry")}</button>
        </div>}
        <div className="flex items-center justify-between text-[12px]">
          <span className="text-muted-foreground">{t("ai.usage.used")}</span>
          <span className="tabular-nums font-medium bdi">
            {tokens == null ? "—" : formatCount(tokens)}
          </span>
        </div>
        <div className="mt-3 pt-2 border-t border-border flex items-center justify-between text-[11.5px] text-muted-foreground">
          <span>{t("ai.usage.spend")} · {t("ai.usage.thisCycle")}</span>
          <span className="tabular-nums font-medium text-foreground bdi">
            {cost == null ? "—" : formatCurrency(Number(cost), false, "USD")}
          </span>
        </div>
        <DropdownMenuItem
          onSelect={() => navigate("/usage")}
          className="mt-2 w-full cursor-pointer justify-center rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-primary hover:bg-surface"
        >
          {t("ai.usage.details", "Usage details")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
