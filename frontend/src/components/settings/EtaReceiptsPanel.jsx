/** The ETA receipts page: what the authority accepted, refused, or is about to give up on.
 *
 * Read-only, over the merchant endpoints that already exist (GET /einvoice/receipts/summary
 * and GET /einvoice/receipts): the counters at the top, the list below, refused receipts
 * closest to their deadline first — the server does the sorting and the deadline maths
 * (96 hours to replace a refused receipt, 72 for a return with no reference), so this
 * screen can never disagree with the sender about when time runs out. Correcting a
 * refused receipt has NO code path in the app at all: the sender only re-sends
 * pending/failed receipts and nothing issues a correction (referenceOldUUID). This screen
 * says so instead of pretending a button — or the system — will fix it.
 *
 * The group query string is the shared helper from `cashier/api/receiptTracking`
 * (`groupQuery`): only what the server accepts ever goes out. The labels are this
 * panel's own i18n keys — the cashier helper's Arabic-only wording stays on the
 * cashier screen.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { groupQuery } from "@/cashier/api/receiptTracking";
import { cn } from "@/lib/utils";
import { LIST_SCROLL_MAX_HEIGHT_PX, ListFillerRows } from "@/lib/tableDensity";

const GROUPS = ["", "rejected", "retrying", "waiting", "accepted", "cancelled"];

const GROUP_LABEL_KEYS = {
  "": "settings.einvoice.receipts.groupAll",
  rejected: "settings.einvoice.receipts.groupRejected",
  retrying: "settings.einvoice.receipts.groupRetrying",
  waiting: "settings.einvoice.receipts.groupWaiting",
  accepted: "settings.einvoice.receipts.groupAccepted",
  cancelled: "settings.einvoice.receipts.groupCancelled",
};

const STATUS_LABEL_KEYS = {
  draft: "settings.einvoice.receipts.statusDraft",
  signed: "settings.einvoice.receipts.statusSigned",
  submitted: "settings.einvoice.receipts.statusSubmitted",
  cleared: "settings.einvoice.receipts.statusCleared",
  reported: "settings.einvoice.receipts.statusReported",
  rejected: "settings.einvoice.receipts.statusRejected",
  failed: "settings.einvoice.receipts.statusFailed",
  cancelled: "settings.einvoice.receipts.statusCancelled",
};

const ATTENTION_LABEL_KEYS = {
  retrying: "settings.einvoice.receipts.attentionRetrying",
  fix: "settings.einvoice.receipts.attentionFix",
  urgent: "settings.einvoice.receipts.attentionUrgent",
  expired: "settings.einvoice.receipts.attentionExpired",
};

const SUMMARY_CARDS = [
  { key: "needs_attention", labelKey: "settings.einvoice.receipts.needsAttention", tone: "danger" },
  { key: "urgent", labelKey: "settings.einvoice.receipts.urgent", tone: "danger" },
  { key: "accepted", labelKey: "settings.einvoice.receipts.accepted", tone: "ok" },
  { key: "waiting", labelKey: "settings.einvoice.receipts.waiting", tone: "muted" },
  { key: "retrying", labelKey: "settings.einvoice.receipts.retrying", tone: "muted" },
];

const CARD_TONE = {
  danger: "border-red-200 bg-red-50 text-red-700",
  ok: "border-emerald-200 bg-emerald-50 text-emerald-700",
  muted: "border-border bg-muted/40 text-muted-foreground",
};

const ROW_TONE = {
  expired: "border-red-300 bg-red-50",
  urgent: "border-orange-300 bg-orange-50",
  fix: "border-amber-200 bg-amber-50/60",
  retrying: "border-border bg-muted/30",
  ok: "border-border bg-card",
};

/** "3d 14h" / "5h": the time left to replace a refused receipt, in whole units. Pure. */
export function formatHoursLeft(hours, t) {
  if (hours === null || hours === undefined || Number.isNaN(Number(hours))) return "";
  const h = Number(hours);
  if (h <= 0) return t("settings.einvoice.receipts.deadlineOver");
  if (h < 1) return t("settings.einvoice.receipts.lessThanHour");
  const total = Math.floor(h);
  const days = Math.floor(total / 24);
  const rest = total % 24;
  if (days === 0) return `${rest}h`;
  return rest === 0 ? `${days}d` : `${days}d ${rest}h`;
}

export function ReceiptsView({ summary, receipts, total, group, onGroup, t }) {
  return (
    <div className="space-y-3" data-testid="eta-receipts">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {SUMMARY_CARDS.map((c) => {
          const value = Number(summary?.[c.key] ?? 0);
          const tone =
            c.key === "needs_attention" || c.key === "urgent"
              ? value > 0
                ? "danger"
                : "muted"
              : c.tone;
          return (
            <div key={c.key} className={cn("rounded-lg border p-2.5", CARD_TONE[tone])} data-card={c.key}>
              <div className="text-[11px]">{t(c.labelKey)}</div>
              <div className="mt-0.5 text-xl font-bold tabular-nums">{value}</div>
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label={t("settings.einvoice.receipts.title")}>
        {GROUPS.map((g) => (
          <button
            key={g || "all"}
            type="button"
            role="tab"
            aria-selected={g === group}
            onClick={() => onGroup?.(g)}
            className={cn(
              "rounded-full border px-3 py-1 text-[12px]",
              g === group ? "border-primary bg-primary text-primary-foreground" : "border-border bg-card",
            )}
          >
            {t(GROUP_LABEL_KEYS[g])}
          </button>
        ))}
      </div>

      {receipts.length === 0 && (
        <p className="rounded-none border border-dashed border-border px-2.5 py-1.5 text-center text-[13px] text-muted-foreground">
          {t("settings.einvoice.receipts.empty")}
        </p>
      )}
      {/* Density contract: 10 numbered rows visible, filler when short. */}
      <ul className="divide-y divide-border overflow-y-auto scroll-slim border border-border" style={{ maxHeight: LIST_SCROLL_MAX_HEIGHT_PX }}>
          {receipts.map((r, index) => (
            <li
              key={r.id}
              className={cn("min-h-[34px] px-2.5 py-1.5", ROW_TONE[r.attention] ?? ROW_TONE.ok)}
              data-attention={r.attention}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="num w-8 shrink-0 text-center text-xs text-muted-foreground">{index + 1}</span>
                <span className="font-mono text-[12.5px] font-bold" dir="ltr">
                  {r.invoice_number}
                </span>
                <span className="ms-auto text-[12px]">
                  {t(STATUS_LABEL_KEYS[r.status] ?? "settings.einvoice.receipts.statusDraft")}
                </span>
              </div>
              {ATTENTION_LABEL_KEYS[r.attention] && (
                <p className="mt-1 text-[12px] font-medium">{t(ATTENTION_LABEL_KEYS[r.attention])}</p>
              )}
              {(r.attention === "fix" || r.attention === "urgent") && (
                <p className="mt-0.5 text-[12px]">
                  {t("settings.einvoice.receipts.timeLeft")} <b>{formatHoursLeft(r.hours_left, t)}</b>
                </p>
              )}
              {Array.isArray(r.errors) && r.errors.length > 0 && (
                <ul className="mt-1 list-disc pe-4 text-[11.5px] text-muted-foreground">
                  {r.errors.map((e, i) => (
                    <li key={i} dir="auto">
                      {e}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
          <ListFillerRows rowCount={receipts.length} asListItem />
      </ul>
      {total > receipts.length && (
        <p className="text-center text-[11px] text-muted-foreground">
          {t("settings.einvoice.receipts.showing", { shown: receipts.length, total })}
        </p>
      )}
    </div>
  );
}

export default function EtaReceiptsPanel({ plain = false } = {}) {
  const t = useT();
  const [group, setGroup] = React.useState("");
  const [summary, setSummary] = React.useState(null);
  const [receipts, setReceipts] = React.useState(null);
  const [total, setTotal] = React.useState(0);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    setReceipts(null);
    setError("");
    (async () => {
      const [s, list] = await Promise.all([
        api("/einvoice/receipts/summary"),
        api(`/einvoice/receipts${groupQuery({ group, limit: 100 })}`),
      ]);
      if (!alive) return;
      setSummary(s);
      setReceipts(list?.items ?? []);
      setTotal(list?.total ?? 0);
    })().catch((e) => alive && setError(e?.message || ""));
    return () => {
      alive = false;
    };
  }, [group]);

  const loading = receipts === null && !error;

  return (
    <SettingCard plain={plain} title={t("settings.einvoice.receipts.title")} desc={t("settings.einvoice.receipts.desc")}>
      {loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground" role="status">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />{" "}
          {t("settings.einvoice.receipts.loading")}
        </div>
      ) : error ? (
        <p role="alert" className="py-2 text-[13px] text-destructive">
          {t("settings.einvoice.receipts.loadError")}
        </p>
      ) : (
        <ReceiptsView
          summary={summary}
          receipts={receipts}
          total={total}
          group={group}
          onGroup={setGroup}
          t={t}
        />
      )}
    </SettingCard>
  );
}
