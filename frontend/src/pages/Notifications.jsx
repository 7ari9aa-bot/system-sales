import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  Bell, Check, CheckCheck, MessageSquare, Package, RotateCcw, Settings2,
  ShieldAlert, ShoppingBag, Sparkles, TriangleAlert, UserPlus, Wallet,
} from "lucide-react";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { internalActionUrl } from "@/lib/notificationActionUrl";
import { openNotificationStream } from "@/lib/notificationStream";
import { startNotificationPush } from "@/lib/realtimeNotifications";
import { browserWorld, startQuietRefresh } from "@/lib/quietRefresh";
import { groupNotifications } from "@/lib/notificationGrouping";
import { BidiText } from "@/lib/bidiText";
import { DsButton, IconButton, Notice, PageState, StatusBadge } from "@/components/ds";
import { DASH_FOCUS } from "@/components/dashboard/DashCard";
import "@/components/ds/ds.css";

export { notificationGroup, groupDuplicateNotifications } from "@/lib/notificationGrouping";

const PAGE_SIZE = 50;

// One icon per real kind the backend emits; unknown kinds get the bell,
// never a raw internal name.
const KIND_ICONS = {
  new_message: MessageSquare,
  ai_handover: MessageSquare,
  order_received: ShoppingBag,
  order_status_changed: ShoppingBag,
  "pos.sale": ShoppingBag,
  return: RotateCcw,
  return_requested: RotateCcw,
  return_approved: RotateCcw,
  "pos.return": RotateCcw,
  refund_issued: Wallet,
  pos_variance: Wallet,
  "pos.shift": Wallet,
  low_stock: Package,
  new_customer: UserPlus,
  member_joined: UserPlus,
  ai_budget_threshold: Sparkles,
  ai_budget_soft_cap: Sparkles,
  automation_notify: Sparkles,
  daily_sales_summary: Sparkles,
  delivery_failed: TriangleAlert,
  health: TriangleAlert,
  security: ShieldAlert,
  break_glass: ShieldAlert,
};

/**
 * The full notifications page (HAMED, 2026-12-09): the bell and the profile
 * card are badge + entry only; triage lives here. Real API only —
 * GET /notifications (unread_only/kind/limit/offset), /summary for the
 * filter counts, PATCH /{id}/read, POST /mark-read (filtered sweep) and
 * /mark-all-read. Sounds and delivery switches stay in settings, linked
 * from the header — never duplicated here. Dense edge-to-edge hairline
 * rows, no floating cards, no gaps beyond 2px group bands.
 */
export default function Notifications() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const state = params.get("state") === "unread" ? "unread" : "all";
  const kind = params.get("kind") || "all";

  const [rows, setRows] = useState(null);
  const [summary, setSummary] = useState(null);
  const [error, setError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [updating, setUpdating] = useState(false);
  const requestRef = useRef(0);

  const kindLabel = useCallback(
    (k) => t(`notifications.kind.${k}`, t("notifications.kind.unknown")),
    [t],
  );

  const listPath = useCallback((offset) => {
    const q = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
    if (state === "unread") q.set("unread_only", "true");
    if (kind !== "all") q.set("kind", kind);
    return `/notifications?${q.toString()}`;
  }, [state, kind]);

  const load = useCallback(async ({ quiet = false } = {}) => {
    const request = ++requestRef.current;
    if (!quiet) setError("");
    const [listResult, summaryResult] = await Promise.allSettled([
      api(listPath(0)),
      api("/notifications/summary"),
    ]);
    if (request !== requestRef.current) return;
    if (listResult.status === "fulfilled") {
      const page = Array.isArray(listResult.value) ? listResult.value : [];
      setRows(page);
      setHasMore(page.length === PAGE_SIZE);
    } else if (!quiet) {
      setRows((prev) => prev ?? []);
      setError(t("notifications.loadError"));
    }
    if (summaryResult.status === "fulfilled") setSummary(summaryResult.value);
  }, [listPath, t]);

  useEffect(() => { void load(); }, [load]);

  // Live arrivals refresh the first page (same stream + quiet backstop as
  // the bell); a frame is only a trigger, rows are re-read from the API.
  useEffect(() => {
    const look = () => load({ quiet: true });
    if (typeof EventSource === "undefined") {
      return startQuietRefresh({ look, everyMs: 60_000, ...browserWorld() });
    }
    const stopPush = startNotificationPush({ onEvent: look, open: openNotificationStream, ...browserWorld() });
    const stopQuiet = startQuietRefresh({ look, everyMs: 60_000, ...browserWorld() });
    return () => { stopPush(); stopQuiet(); };
  }, [load]);

  const setFilter = (next) => {
    const merged = { state, kind, ...next };
    const q = {};
    if (merged.state === "unread") q.state = "unread";
    if (merged.kind !== "all") q.kind = merged.kind;
    setRows(null);
    setParams(q, { replace: true });
  };

  async function loadMore() {
    if (loadingMore || !rows) return;
    setLoadingMore(true);
    try {
      const page = await api(listPath(rows.length));
      const next = Array.isArray(page) ? page : [];
      setRows((prev) => [...(prev || []), ...next]);
      setHasMore(next.length === PAGE_SIZE);
    } catch {
      setError(t("notifications.loadError"));
    } finally {
      setLoadingMore(false);
    }
  }

  const applyRead = (ids) => {
    const readAt = new Date().toISOString();
    setRows((prev) => (prev || []).map((row) =>
      ids.has(row.id) && !row.read_at ? { ...row, read_at: readAt } : row));
  };

  async function markOne(notification) {
    const ids = notification.ids || [notification.id];
    if (notification.read_at && ids.length === 1) return;
    try {
      const updated = await api(`/notifications/${notification.id}/read`, { method: "PATCH" });
      const rest = ids.filter((id) => id !== notification.id);
      for (let i = 0; i < rest.length; i += 100) {
        await api("/notifications/mark-read", { method: "POST", body: { ids: rest.slice(i, i + 100) } });
      }
      const idSet = new Set(ids);
      setRows((prev) => (prev || []).map((row) =>
        row.id === notification.id ? updated : idSet.has(row.id) ? { ...row, read_at: row.read_at || updated.read_at } : row));
      void load({ quiet: true });
    } catch {
      setError(t("notifications.updateError"));
    }
  }

  async function openRow(notification) {
    if (notification.unread ?? !notification.read_at) void markOne(notification);
    const target = internalActionUrl(notification.action_url);
    if (target) navigate(target);
  }

  const filtered = state === "unread" || kind !== "all";
  const visibleUnread = (rows || []).filter((row) => !row.read_at);
  const unreadTotal = summary?.unread ?? visibleUnread.length;

  async function markAll() {
    if (updating) return;
    setUpdating(true);
    setError("");
    try {
      if (filtered) {
        // Scoped sweep: only what this filter shows, in API-sized chunks.
        const ids = visibleUnread.map((row) => row.id);
        for (let i = 0; i < ids.length; i += 100) {
          await api("/notifications/mark-read", {
            method: "POST",
            body: { ids: ids.slice(i, i + 100) },
          });
        }
        applyRead(new Set(ids));
      } else {
        await api("/notifications/mark-all-read", { method: "POST" });
        applyRead(new Set((rows || []).map((row) => row.id)));
      }
      void load({ quiet: true });
    } catch {
      setError(t("notifications.updateError"));
    } finally {
      setUpdating(false);
    }
  }

  const groups = useMemo(() => groupNotifications(rows), [rows]);

  const relative = (iso) => {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const seconds = Math.round((date.getTime() - Date.now()) / 1000);
    const abs = Math.abs(seconds);
    if (abs >= 7 * 86400) return date.toLocaleDateString(isAr ? "ar-EG-u-nu-latn" : "en", { day: "numeric", month: "short", year: "numeric" });
    const [value, unit] = abs < 60 ? [seconds, "second"]
      : abs < 3600 ? [Math.round(seconds / 60), "minute"]
      : abs < 86400 ? [Math.round(seconds / 3600), "hour"]
      : [Math.round(seconds / 86400), "day"];
    try {
      return new Intl.RelativeTimeFormat(isAr ? "ar-EG-u-nu-latn" : "en", { numeric: "auto" }).format(value, unit);
    } catch {
      return date.toLocaleString(isAr ? "ar-EG-u-nu-latn" : "en");
    }
  };

  // Filter chips wear the ds button contract (6 states); aria-pressed,
  // not fake tab semantics — these switch the list filter, no tabpanel.
  const chipProps = (active) => ({
    variant: active ? "primary" : "secondary",
    size: "sm",
    "aria-pressed": active,
    className: "shrink-0 rounded-full",
  });

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="ds-card min-w-0 overflow-hidden p-0" data-testid="notifications-page">
      {/* Header: title + unread count, mark-all, settings/sounds link. */}
      <div className="flex flex-wrap items-center gap-2 border-b border-[var(--ds-line)] px-3 py-2.5 sm:px-4">
        <h1 className="flex items-center gap-2 text-[17px] font-semibold">
          <Bell className="h-[18px] w-[18px] text-[var(--ds-action-soft-ink)]" aria-hidden="true" />
          {t("notifications.title")}
          {unreadTotal > 0 && (
            <StatusBadge tone="action">
              <span className="tabular-nums">{unreadTotal > 99 ? "99+" : unreadTotal}</span>
            </StatusBadge>
          )}
        </h1>
        <div className="ms-auto flex items-center gap-2">
          <DsButton
            variant="secondary"
            size="sm"
            onClick={markAll}
            loading={updating}
            disabled={filtered ? visibleUnread.length === 0 : unreadTotal === 0}
          >
            <CheckCheck className="h-4 w-4" aria-hidden="true" />
            {filtered ? t("notifications.markFiltered") : t("notifications.markAll")}
          </DsButton>
          <Link to="/settings/notifications" className={`ds-btn ds-btn--ghost ds-btn--sm ${DASH_FOCUS}`}>
            <Settings2 className="h-4 w-4" aria-hidden="true" />
            {t("notifications.settingsLink")}
          </Link>
        </div>
      </div>

      {/* Filters: state segmented + real kinds from /summary. */}
      <div className="flex items-center gap-1.5 overflow-x-auto border-b border-[var(--ds-line)] px-3 py-2 sm:px-4" role="group" aria-label={t("notifications.title")}>
        <DsButton {...chipProps(state === "all")} data-testid="notif-state-all"
          onClick={() => setFilter({ state: "all" })}>
          {t("notifications.tabs.all")}
          {summary ? <bdi dir="ltr" className="tabular-nums">({summary.total})</bdi> : null}
        </DsButton>
        <DsButton {...chipProps(state === "unread")} data-testid="notif-state-unread"
          onClick={() => setFilter({ state: "unread" })}>
          {t("notifications.tabs.unread")}
          {summary ? <bdi dir="ltr" className="tabular-nums">({summary.unread})</bdi> : null}
        </DsButton>
        <span className="mx-1 h-4 w-px shrink-0 bg-[var(--ds-line)]" aria-hidden="true" />
        <DsButton {...chipProps(kind === "all")} data-testid="notif-kind-all"
          onClick={() => setFilter({ kind: "all" })}>
          {t("notifications.tabs.allKinds")}
        </DsButton>
        {(summary?.by_kind || []).map((entry) => (
          <DsButton key={entry.kind} {...chipProps(kind === entry.kind)}
            data-testid={`notif-kind-${entry.kind}`}
            onClick={() => setFilter({ kind: entry.kind })}>
            {kindLabel(entry.kind)}
            <bdi dir="ltr" className="tabular-nums">({state === "unread" ? entry.unread : entry.total})</bdi>
          </DsButton>
        ))}
      </div>

      {error && (
        <div className="border-b border-[var(--ds-line)] px-3 py-2 sm:px-4">
          <Notice tone="danger" action={{ label: t("common.retry", "Retry"), onClick: () => void load() }}>
            {error}
          </Notice>
        </div>
      )}

      {rows == null ? (
        <div role="status" aria-label={t("common.loading", "Loading…")} className="divide-y divide-[var(--ds-line)]">
          {Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className="flex items-center gap-3 px-3 py-3 sm:px-4" aria-hidden="true">
              <span className="ds-skeleton h-8 w-8 shrink-0 rounded-full" />
              <span className="min-w-0 flex-1 space-y-1.5">
                <span className="ds-skeleton block h-3 w-2/5" />
                <span className="ds-skeleton block h-3 w-3/5" />
              </span>
            </div>
          ))}
        </div>
      ) : rows.length === 0 ? (
        <>
          <PageState
            kind={filtered ? "empty-filtered" : "empty-first"}
            title={filtered ? t("notifications.emptyFiltered") : t("notifications.empty")}
            body={filtered ? t("notifications.emptyFilteredHint") : t("notifications.emptyHint")}
            action={filtered
              ? { label: t("notifications.showAll"), onClick: () => setFilter({ state: "all", kind: "all" }) }
              : undefined}
          />
          {!filtered && (
            <div className="-mt-6 flex justify-center pb-8">
              <Link to="/settings/notifications" className={`ds-btn ds-btn--secondary ${DASH_FOCUS}`}>
                {t("notifications.settingsLink")}
              </Link>
            </div>
          )}
        </>
      ) : (
        <>
          {groups.map((group, groupIndex) => (
            <section key={group.id} aria-label={t(`notifications.group.${group.id}`)}
              className={groupIndex > 0 ? "border-t-2 border-[var(--ds-line)]" : undefined}>
              <h2 className="sticky top-0 z-10 border-b border-[var(--ds-line)] bg-[var(--ds-surface-subtle)] px-3 py-1.5 text-[12px] font-semibold text-[var(--ds-ink-muted)] sm:px-4">
                {t(`notifications.group.${group.id}`)}
              </h2>
              <ul className="divide-y divide-[var(--ds-line)]">
                {group.rows.map((row) => {
                  const Icon = KIND_ICONS[row.kind] || Bell;
                  const unread = row.unread ?? !row.read_at;
                  const target = internalActionUrl(row.action_url);
                  return (
                    <li key={row.id} className={cn("flex items-stretch", unread && "bg-[var(--ds-action-soft)]")}>
                      <button
                        type="button"
                        onClick={() => void openRow(row)}
                        className={cn(
                          "flex min-w-0 flex-1 items-start gap-3 px-3 py-2.5 text-start hover:bg-[var(--ds-surface-subtle)] focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--ds-focus)] sm:px-4",
                          !target && "cursor-default",
                        )}
                      >
                        <span className={cn(
                          "mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full",
                          unread ? "bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]" : "bg-[var(--ds-neutral-soft)] text-[var(--ds-ink-muted)]",
                        )}>
                          <Icon className="h-4 w-4" aria-hidden="true" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className={cn("flex items-baseline gap-2 text-[13.5px] leading-snug", unread ? "font-semibold" : "font-medium")}>
                            {unread && <span className="h-1.5 w-1.5 shrink-0 translate-y-[-2px] rounded-full bg-[var(--ds-action)]" aria-hidden="true" />}
                            <bdi className="min-w-0 truncate"><BidiText text={(isAr && row.title_ar) || row.title || kindLabel(row.kind)} /></bdi>
                            {row.count > 1 && (
                              <span className="shrink-0 rounded-full bg-[var(--ds-neutral-soft)] px-1.5 py-px text-[12px] font-semibold tabular-nums" dir="ltr">×{row.count}</span>
                            )}
                          </span>
                          {((isAr && row.body_ar) || row.body) && (
                            <span dir="auto" className="mt-0.5 block w-full truncate text-start text-[13px] leading-snug text-[var(--ds-ink-muted)]">
                              <BidiText text={(isAr && row.body_ar) || row.body} />
                            </span>
                          )}
                          <span className="mt-0.5 block w-full text-start text-[12px] text-[var(--ds-ink-muted)]">
                            {kindLabel(row.kind)}
                            {" · "}
                            <time dateTime={row.created_at} title={new Date(row.created_at).toLocaleString(isAr ? "ar-EG-u-nu-latn" : "en")}>
                              {relative(row.created_at)}
                            </time>
                          </span>
                        </span>
                      </button>
                      {unread && (
                        <IconButton
                          label={t("notifications.markOne")}
                          onClick={() => void markOne(row)}
                          className="h-auto w-11 shrink-0 self-stretch rounded-none"
                        >
                          <Check className="h-4 w-4" aria-hidden="true" />
                        </IconButton>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
          {hasMore && (
            <div className="border-t border-[var(--ds-line)] p-2">
              <DsButton variant="ghost" onClick={loadMore} loading={loadingMore} className="w-full">
                {loadingMore ? t("common.loading", "Loading…") : t("notifications.loadMore")}
              </DsButton>
            </div>
          )}
        </>
      )}
    </div>
  );
}
