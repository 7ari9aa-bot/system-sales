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

/** today | yesterday | week | older — calendar days in the viewer's zone. */
export function notificationGroup(createdAt, now = new Date()) {
  const date = new Date(createdAt);
  if (Number.isNaN(date.getTime())) return "older";
  const startOf = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(date)) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 7) return "week";
  return "older";
}

const GROUP_ORDER = ["today", "yesterday", "week", "older"];

/**
 * Collapse exact duplicates (same kind/title/body/target, e.g. a burst of
 * identical low-stock alerts) into one row carrying every id, so the page
 * reads as events, not spam. Order = first occurrence; unread if any copy
 * is unread; count shown as ×N.
 */
export function groupDuplicateNotifications(rows) {
  const byKey = new Map();
  const out = [];
  for (const row of rows || []) {
    const key = [row.kind, row.title_ar || row.title || "", row.body_ar || row.body || "",
      row.action_url || ""].join("\u0000");
    const existing = byKey.get(key);
    if (existing) {
      existing.ids.push(row.id);
      existing.count += 1;
      if (!row.read_at) existing.unread = true;
    } else {
      const grouped = { ...row, ids: [row.id], count: 1, unread: !row.read_at };
      byKey.set(key, grouped);
      out.push(grouped);
    }
  }
  return out;
}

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

  const groups = useMemo(() => {
    const byGroup = new Map(GROUP_ORDER.map((g) => [g, []]));
    for (const row of groupDuplicateNotifications(rows)) byGroup.get(notificationGroup(row.created_at)).push(row);
    return GROUP_ORDER.filter((g) => byGroup.get(g).length > 0)
      .map((g) => ({ id: g, rows: byGroup.get(g) }));
  }, [rows]);

  const relative = (iso) => {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const seconds = Math.round((date.getTime() - Date.now()) / 1000);
    const abs = Math.abs(seconds);
    const [value, unit] = abs < 60 ? [seconds, "second"]
      : abs < 3600 ? [Math.round(seconds / 60), "minute"]
      : abs < 86400 ? [Math.round(seconds / 3600), "hour"]
      : [Math.round(seconds / 86400), "day"];
    try {
      return new Intl.RelativeTimeFormat(isAr ? "ar-EG" : "en", { numeric: "auto" }).format(value, unit);
    } catch {
      return date.toLocaleString(isAr ? "ar-EG" : "en");
    }
  };

  const chip = (active) => cn(
    "shrink-0 rounded-full border px-2.5 py-1 text-[12px] font-medium",
    active
      ? "border-primary bg-primary text-primary-foreground"
      : "border-border bg-surface text-muted-foreground hover:bg-surface/70",
  );

  return (
    <div dir={isAr ? "rtl" : "ltr"} className="border border-border bg-card" data-testid="notifications-page">
      {/* Header: title + unread count, mark-all, settings/sounds link. */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2.5 sm:px-4">
        <h1 className="flex items-center gap-2 text-[17px] font-semibold">
          <Bell className="h-[18px] w-[18px] text-primary" aria-hidden="true" />
          {t("notifications.title")}
          {unreadTotal > 0 && (
            <span className="rounded-full bg-primary px-1.5 py-px text-[11px] font-semibold text-primary-foreground tabular-nums">
              {unreadTotal > 99 ? "99+" : unreadTotal}
            </span>
          )}
        </h1>
        <div className="ms-auto flex items-center gap-2">
          <button
            type="button"
            onClick={markAll}
            disabled={updating || (filtered ? visibleUnread.length === 0 : unreadTotal === 0)}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-[12.5px] font-medium hover:bg-surface disabled:opacity-50"
          >
            <CheckCheck className="h-4 w-4" aria-hidden="true" />
            {filtered ? t("notifications.markFiltered") : t("notifications.markAll")}
          </button>
          <Link
            to="/settings/notifications"
            className="inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[12.5px] font-medium text-muted-foreground hover:bg-surface hover:text-foreground"
          >
            <Settings2 className="h-4 w-4" aria-hidden="true" />
            {t("notifications.settingsLink")}
          </Link>
        </div>
      </div>

      {/* Filters: state segmented + real kinds from /summary. */}
      <div className="flex items-center gap-1.5 overflow-x-auto border-b border-border px-3 py-2 sm:px-4" role="tablist" aria-label={t("notifications.title")}>
        <button type="button" role="tab" aria-selected={state === "all"} data-testid="notif-state-all"
          onClick={() => setFilter({ state: "all" })} className={chip(state === "all")}>
          {t("notifications.tabs.all")}
          {summary ? <span className="tabular-nums"> ({summary.total})</span> : null}
        </button>
        <button type="button" role="tab" aria-selected={state === "unread"} data-testid="notif-state-unread"
          onClick={() => setFilter({ state: "unread" })} className={chip(state === "unread")}>
          {t("notifications.tabs.unread")}
          {summary ? <span className="tabular-nums"> ({summary.unread})</span> : null}
        </button>
        <span className="mx-1 h-4 w-px shrink-0 bg-border" aria-hidden="true" />
        <button type="button" role="tab" aria-selected={kind === "all"} data-testid="notif-kind-all"
          onClick={() => setFilter({ kind: "all" })} className={chip(kind === "all")}>
          {t("notifications.tabs.allKinds")}
        </button>
        {(summary?.by_kind || []).map((entry) => (
          <button key={entry.kind} type="button" role="tab" aria-selected={kind === entry.kind}
            data-testid={`notif-kind-${entry.kind}`}
            onClick={() => setFilter({ kind: entry.kind })} className={chip(kind === entry.kind)}>
            {kindLabel(entry.kind)}
            <span className="tabular-nums"> ({entry.unread})</span>
          </button>
        ))}
      </div>

      {error && (
        <div role="alert" className="flex items-center justify-between gap-2 border-b border-border bg-destructive/10 px-3 py-2 text-[12.5px] text-destructive sm:px-4">
          <span>{error}</span>
          <button type="button" onClick={() => void load()} className="shrink-0 font-medium underline">
            {t("common.retry", "Retry")}
          </button>
        </div>
      )}

      {rows == null ? (
        <div role="status" aria-label={t("common.loading", "Loading…")} className="divide-y divide-border">
          {Array.from({ length: 8 }).map((_, i) => (
            <div key={i} className="flex items-center gap-3 px-3 py-3 sm:px-4" aria-hidden="true">
              <span className="h-8 w-8 shrink-0 animate-pulse rounded-full bg-muted" />
              <span className="min-w-0 flex-1 space-y-1.5">
                <span className="block h-3 w-2/5 animate-pulse rounded bg-muted" />
                <span className="block h-3 w-3/5 animate-pulse rounded bg-muted" />
              </span>
            </div>
          ))}
        </div>
      ) : rows.length === 0 ? (
        <div className="px-4 py-10 text-center">
          <Bell className="mx-auto h-8 w-8 text-muted-foreground/60" aria-hidden="true" />
          <p className="mt-2 text-[14px] font-medium">
            {filtered ? t("notifications.emptyFiltered") : t("notifications.empty")}
          </p>
          <p className="mx-auto mt-1 max-w-md text-[12.5px] leading-relaxed text-muted-foreground">
            {filtered ? t("notifications.emptyFilteredHint") : t("notifications.emptyHint")}
          </p>
          {filtered ? (
            <button type="button" onClick={() => setFilter({ state: "all", kind: "all" })}
              className="mt-3 rounded-md border border-border px-3 py-1.5 text-[12.5px] font-medium hover:bg-surface">
              {t("notifications.showAll")}
            </button>
          ) : (
            <Link to="/settings/notifications"
              className="mt-3 inline-block rounded-md border border-border px-3 py-1.5 text-[12.5px] font-medium hover:bg-surface">
              {t("notifications.settingsLink")}
            </Link>
          )}
        </div>
      ) : (
        <>
          {groups.map((group, groupIndex) => (
            <section key={group.id} aria-label={t(`notifications.group.${group.id}`)}
              className={groupIndex > 0 ? "border-t-2 border-border" : undefined}>
              <h2 className="sticky top-0 z-10 border-b border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-muted-foreground sm:px-4">
                {t(`notifications.group.${group.id}`)}
              </h2>
              <ul className="divide-y divide-border">
                {group.rows.map((row) => {
                  const Icon = KIND_ICONS[row.kind] || Bell;
                  const unread = row.unread ?? !row.read_at;
                  const target = internalActionUrl(row.action_url);
                  return (
                    <li key={row.id} className={cn("flex items-stretch", unread && "bg-primary/5")}>
                      <button
                        type="button"
                        onClick={() => void openRow(row)}
                        className={cn(
                          "flex min-w-0 flex-1 items-start gap-3 px-3 py-2.5 text-start hover:bg-surface sm:px-4",
                          !target && "cursor-default",
                        )}
                      >
                        <span className={cn(
                          "mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full",
                          unread ? "bg-primary/15 text-primary" : "bg-muted text-muted-foreground",
                        )}>
                          <Icon className="h-4 w-4" aria-hidden="true" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className={cn("flex items-baseline gap-2 text-[13.5px] leading-snug", unread ? "font-semibold" : "font-medium")}>
                            {unread && <span className="h-1.5 w-1.5 shrink-0 translate-y-[-2px] rounded-full bg-primary" aria-hidden="true" />}
                            <bdi className="min-w-0 truncate">{(isAr && row.title_ar) || row.title || kindLabel(row.kind)}</bdi>
                            {row.count > 1 && (
                              <span className="shrink-0 rounded-full bg-muted px-1.5 py-px text-[11px] font-semibold tabular-nums" dir="ltr">×{row.count}</span>
                            )}
                          </span>
                          {((isAr && row.body_ar) || row.body) && (
                            <span className="mt-0.5 block w-full truncate text-start text-[12.5px] leading-snug text-muted-foreground">
                              <bdi>{(isAr && row.body_ar) || row.body}</bdi>
                            </span>
                          )}
                          <span className="mt-0.5 block w-full text-start text-[11.5px] text-muted-foreground">
                            {kindLabel(row.kind)}
                            {" · "}
                            <time dateTime={row.created_at} title={new Date(row.created_at).toLocaleString(isAr ? "ar-EG" : "en")}>
                              {relative(row.created_at)}
                            </time>
                          </span>
                        </span>
                      </button>
                      {unread && (
                        <button
                          type="button"
                          onClick={() => void markOne(row)}
                          aria-label={t("notifications.markOne")}
                          title={t("notifications.markOne")}
                          className="grid w-11 shrink-0 place-items-center text-muted-foreground hover:bg-surface hover:text-primary"
                        >
                          <Check className="h-4 w-4" aria-hidden="true" />
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
          {hasMore && (
            <button type="button" onClick={loadMore} disabled={loadingMore}
              className="w-full border-t border-border px-4 py-2.5 text-[13px] font-medium text-primary hover:bg-surface disabled:opacity-50">
              {loadingMore ? t("common.loading", "Loading…") : t("notifications.loadMore")}
            </button>
          )}
        </>
      )}
    </div>
  );
}
