import React, { Suspense, lazy, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  Eye,
  Lock,
  MousePointerClick,
  RefreshCw,
  Server,
  Unlock,
  Users,
} from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import {
  Card, DsButton, IconButton, Notice, PageHeader, PageState, StatusBadge, Tabs,
} from "@/components/ds";
import "@/components/ds/ds.css";
import { cn } from "@/lib/utils";
import { TableFillerRows } from "@/lib/tableDensity";

const OwnerSitesPlatform = lazy(() => import("@/pages/OwnerSitesPlatform"));

const TABS = [
  { id: "overview", ar: "نظرة عامة", en: "Overview" },
  { id: "tenants", ar: "المستأجرون", en: "Tenants" },
  { id: "sites-platform", ar: "المواقع", en: "Websites" },
  { id: "visitors", ar: "الزوار", en: "Visitors" },
  { id: "system", ar: "الصحة", en: "System" },
];

const TONE = { healthy: "success", degraded: "warning", down: "danger" };

// ds renderings of the page's three repeated shapes (dashboard/ui retired
// here): section card, KPI card, status badge. Tone names at call sites
// keep the old vocabulary; they map to ds StatusBadge tones in one place.
const BADGE_TONE = {
  success: "success", warning: "warning", destructive: "danger", danger: "danger",
  primary: "action", muted: "neutral",
};
function Badge({ tone = "muted", children }) {
  return <StatusBadge tone={BADGE_TONE[tone] || "neutral"}>{children}</StatusBadge>;
}
function SectionCard({ title, action, children }) {
  return (
    <Card className="min-w-0" style={{ padding: 16 }}>
      {(title || action) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-[15px] font-semibold leading-snug text-[var(--ds-ink)]">{title}</h2>}
          {action && <span className="text-[12.5px] text-[var(--ds-ink-muted)]">{action}</span>}
        </div>
      )}
      {children}
    </Card>
  );
}
function KpiCard({ label, value, sub, accent }) {
  return (
    <Card className="flex h-full min-w-0 flex-col" style={{ padding: 16 }} aria-label={[label, value, sub].filter(Boolean).join(" — ")}>
      <div className="flex items-center justify-between gap-3">
        <span className="min-w-0 truncate text-[12.5px] font-medium leading-snug text-[var(--ds-ink-muted)]" title={label}>{label}</span>
        {accent && (
          <span className={cn("grid h-7 w-7 shrink-0 place-items-center rounded-[var(--ds-radius-md)]", accent.bg)}>
            {React.cloneElement(accent.icon, { className: cn("h-4 w-4", accent.color), "aria-hidden": true })}
          </span>
        )}
      </div>
      <div className="mt-2.5 truncate text-[24px] font-bold leading-none tabular-nums text-[var(--ds-ink)]" title={String(value)}>{value}</div>
      {sub != null && <div className="mt-auto pt-2 text-[12px] leading-snug tabular-nums text-[var(--ds-ink-muted)]">{sub}</div>}
    </Card>
  );
}

function fmt(value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString();
}

function time(value) {
  if (!value) return "—";
  try {
    return new Date(value).toLocaleString();
  } catch {
    return String(value);
  }
}

export default function OwnerConsole() {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const L = (ar, en) => (isAr ? ar : en);
  const [tab, setTab] = useState("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [overview, setOverview] = useState(null);
  const [tenants, setTenants] = useState([]);
  const [visitors, setVisitors] = useState(null);
  const [system, setSystem] = useState(null);
  const [visitorSummary, setVisitorSummary] = useState(null);
  const [matrix, setMatrix] = useState(null);
  const [matrixLoading, setMatrixLoading] = useState(false);
  const [savingCell, setSavingCell] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    Promise.all([
      api("/owner/overview"),
      api("/owner/tenants?limit=50"),
      api("/owner/visitors?hours=24&limit=80"),
      api("/owner/system"),
      api("/owner/visitors/summary?hours=24"),
    ])
      .then(([ov, ten, vis, sys, summary]) => {
        if (!alive) return;
        setOverview(ov);
        setTenants(Array.isArray(ten?.items) ? ten.items : []);
        setVisitors(vis);
        setSystem(sys);
        setVisitorSummary(summary);
      })
      .catch((err) => {
        if (alive) setError(err?.message || L("تعذر تحميل لوحة مالك المنصة.", "Could not load the owner console."));
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [refresh]);

  const accessMap = useMemo(() => {
    const map = new Map();
    for (const row of matrix?.access || []) {
      map.set(`${row.user_id}:${row.provider}`, row);
    }
    return map;
  }, [matrix]);

  async function openMatrix(tenantId) {
    setMatrixLoading(true);
    setTab("tenants");
    try {
      const data = await api(`/owner/tenants/${tenantId}/channels`);
      setMatrix(data);
    } catch (err) {
      setError(err?.message || L("تعذر تحميل مصفوفة القنوات.", "Could not load the channel matrix."));
    } finally {
      setMatrixLoading(false);
    }
  }

  async function toggleAccess(member, provider, enabled) {
    if (!matrix) return;
    const key = `${member.id}:${provider}`;
    setSavingCell(key);
    try {
      const saved = await api(
        `/owner/tenants/${matrix.tenant_id}/channels/${provider}/users/${member.id}`,
        { method: "PUT", body: { enabled, can_send: enabled } }
      );
      setMatrix((prev) => {
        if (!prev) return prev;
        const rest = (prev.access || []).filter(
          (row) => !(row.user_id === member.id && row.provider === provider)
        );
        return { ...prev, access: [...rest, saved] };
      });
    } catch (err) {
      setError(err?.message || L("تعذر تحديث صلاحية القناة.", "Could not update channel access."));
    } finally {
      setSavingCell("");
    }
  }

  const counts = overview?.counts || {};
  const subsystems = overview?.subsystems || [];
  const channelSummary = overview?.channels || [];

  return (
    <div data-density="ledger" aria-busy={loading || undefined} className="flex w-full flex-col gap-3 text-[var(--ds-ink)]">
      <PageHeader
        title={L("لوحة مالك المنصة", "Owner console")}
        description={L(
          "مركز تحكم كامل في المنصة، القنوات، المستخدمين، والزوار.",
          "Full control over the platform, channels, users, and visitors."
        )}
        actions={
          <DsButton variant="secondary" onClick={() => setRefresh((n) => n + 1)} disabled={loading}>
            <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} aria-hidden />
            {L("تحديث", "Refresh")}
          </DsButton>
        }
      />

      {error && tab !== "sites-platform" && overview && <Notice tone="danger">{error}</Notice>}

      <Tabs
        ariaLabel={L("أقسام لوحة مالك المنصة", "Owner console sections")}
        value={tab}
        onChange={setTab}
        items={TABS.map((item) => ({ value: item.id, label: isAr ? item.ar : item.en }))}
      />

      {tab === "sites-platform" ? (
        <Suspense
          fallback={<PageState kind="loading" title={L("جارٍ التحميل…", "Loading…")} />}
        >
          <OwnerSitesPlatform />
        </Suspense>
      ) : loading && !overview ? (
        <PageState kind="loading" title={L("جارٍ تحميل حالة النظام…", "Loading system status…")} />
      ) : error && !overview ? (
        <PageState
          kind="error"
          title={L("تعذر تحميل لوحة مالك المنصة.", "Could not load the owner console.")}
          body={error}
          action={{ label: L("إعادة المحاولة", "Retry"), onClick: () => setRefresh((n) => n + 1) }}
        />
      ) : tab === "overview" ? (
        <OverviewTab
          L={L}
          counts={counts}
          subsystems={subsystems}
          channels={channelSummary}
          visitors={overview?.recent_visitors || []}
        />
      ) : tab === "tenants" ? (
        <TenantsTab
          L={L}
          tenants={tenants}
          matrix={matrix}
          matrixLoading={matrixLoading}
          accessMap={accessMap}
          savingCell={savingCell}
          onOpenMatrix={openMatrix}
          onToggle={toggleAccess}
        />
      ) : tab === "system" ? (
        <SystemTab L={L} data={system} summary={visitorSummary} />
      ) : (
        <VisitorsTab L={L} data={visitors} summary={visitorSummary} />
      )}
    </div>
  );
}

const STATUS_AR = { ok: "يعمل", healthy: "سليم", up: "يعمل", warning: "تحذير", degraded: "متدهور", error: "خطأ", down: "متوقف", unknown: "غير معروف" };

function OverviewTab({ L, counts, subsystems, channels, visitors }) {
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          label={L("المستأجرون", "Tenants")}
          value={fmt(counts.tenants)}
          sub={`${fmt(counts.active_tenants)} ${L("نشط", "active")}`}
          accent={{ icon: <Building2 />, bg: "bg-[var(--ds-action-soft)]", color: "text-[var(--ds-action-soft-ink)]" }}
        />
        <KpiCard
          label={L("المستخدمون", "Users")}
          value={fmt(counts.users)}
          sub={`${fmt(counts.platform_admins)} ${L("مسؤول منصة", "platform admins")}`}
          accent={{ icon: <Users />, bg: "bg-[var(--ds-neutral-soft)]", color: "text-[var(--ds-ink-muted)]" }}
        />
        <KpiCard
          label={L("زوار 24 ساعة", "Visitors 24h")}
          value={fmt(counts.visitors_24h)}
          sub={`${fmt(counts.visitor_events_24h)} ${L("حدث", "events")}`}
          accent={{ icon: <Eye />, bg: "bg-[var(--ds-neutral-soft)]", color: "text-[var(--ds-ink-muted)]" }}
        />
        <KpiCard
          label={L("أحداث معلّقة", "Pending outbox")}
          value={fmt(counts.pending_outbox)}
          sub={`${fmt(counts.failed_webhooks_24h)} ${L("إشعارات ويب فاشلة", "failed webhooks")}`}
          accent={{ icon: <AlertTriangle />, bg: "bg-[var(--ds-warning-soft)]", color: "text-[var(--ds-warning)]" }}
        />
      </div>

      <div className="grid gap-3 xl:grid-cols-2">
        <SectionCard title={L("حالة النظام", "System health")}>
          <div className="space-y-3">
            {subsystems.map((row) => (
              <div key={row.name} className="flex items-start justify-between gap-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] px-3 py-2.5">
                <div className="flex min-w-0 items-start gap-3">
                  <Server className="mt-0.5 h-4 w-4 shrink-0 text-[var(--ds-ink-muted)]" />
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium capitalize">{row.name}</div>
                    {row.detail && <div className="text-[11.5px] text-[var(--ds-ink-muted)]">{row.detail}</div>}
                  </div>
                </div>
                <Badge tone={TONE[row.status] || "muted"}>{L(STATUS_AR[row.status] || row.status, row.status)}</Badge>
              </div>
            ))}
          </div>
        </SectionCard>

        <SectionCard title={L("القنوات", "Channels")}>
          <div className="space-y-3">
            {channels.map((row) => (
              <div key={row.provider} className="flex items-center justify-between gap-3 rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)] px-3 py-2.5">
                <div>
                  <div className="text-[13px] font-medium">{row.display_name}</div>
                  <div className="text-[11.5px] text-[var(--ds-ink-muted)]">
                    {row.connected_tenants}/{row.total_tenants} {L("متصل", "connected")}
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  {row.attention > 0 && <Badge tone="warning">{row.attention} {L("تحتاج انتباه", "attention")}</Badge>}
                  <Badge tone={row.connected_tenants > 0 ? "success" : "muted"}>
                    {row.connected_tenants > 0 ? L("يعمل", "live") : L("غير متصل", "offline")}
                  </Badge>
                </div>
              </div>
            ))}
          </div>
        </SectionCard>
      </div>

      <SectionCard title={L("أحدث أحداث الزوار", "Latest visitor events")}>
        <div className="divide-y divide-[var(--ds-line)]">
          {visitors.length === 0 ? (
            <p role="status" className="p-4 text-center text-[13px] text-[var(--ds-ink-muted)]">
              {L("لا توجد أحداث بعد.", "No events yet.")}
            </p>
          ) : visitors.map((event) => (
            <div key={event.id} className="flex items-center justify-between gap-3 py-2.5 text-[12.5px]">
              <div className="flex min-w-0 items-center gap-3">
                <MousePointerClick className="h-4 w-4 shrink-0 text-[var(--ds-ink-muted)]" />
                <span className="truncate font-medium"><bdi>{event.event_type}</bdi></span>
                <span className="truncate text-[var(--ds-ink-muted)]" dir="ltr">{event.path}</span>
              </div>
              <span className="shrink-0 text-[11px] tabular-nums text-[var(--ds-ink-muted)]">{time(event.created_at)}</span>
            </div>
          ))}
        </div>
      </SectionCard>
    </div>
  );
}

function TenantsTab({ L, tenants, matrix, matrixLoading, accessMap, savingCell, onOpenMatrix, onToggle }) {
  return (
    <div className="space-y-3">
      <SectionCard title={L("المستأجرون", "Tenants")}>
        <div className="overflow-auto scroll-slim">
          <table className="w-full text-[12.5px]">
            <thead className="sticky top-0 z-10 bg-[var(--ds-table-head-bg)]">
              <tr className="border-b border-[var(--ds-line)] text-[11px] text-[var(--ds-ink-muted)]">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-medium">م</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("الاسم", "Name")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("الحالة", "Status")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("المستخدمون", "Users")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("القنوات", "Channels")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("صرف الذكاء (الشهر)", "AI spend (month)")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-end font-medium">{L("تحكم", "Control")}</th>
              </tr>
            </thead>
            <tbody>
              {tenants.map((tenant, index) => (
                <tr key={tenant.id} className="border-b border-[var(--ds-line)]">
                  <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-[var(--ds-ink-muted)]">{index + 1}</td>
                  <td className="h-[34px] px-2.5 py-0 font-medium"><bdi>{tenant.name}</bdi></td>
                  <td className="h-[34px] px-2.5 py-0">
                    <Badge tone={tenant.is_active ? "success" : "warning"}>{tenant.lifecycle_state}</Badge>
                  </td>
                  <td className="h-[34px] px-2.5 py-0 tabular-nums">{fmt(tenant.users)}</td>
                  <td className="h-[34px] px-2.5 py-0 tabular-nums">{tenant.channels_connected}/{tenant.channels_total}</td>
                  <td className="h-[34px] px-2.5 py-0">
                    <SpendCell L={L} tenant={tenant} />
                  </td>
                  <td className="h-[34px] px-2.5 py-0 text-end">
                    <DsButton variant="secondary" size="sm" onClick={() => onOpenMatrix(tenant.id)}>
                      {L("فتح القنوات", "Open channels")}
                    </DsButton>
                  </td>
                </tr>
              ))}
              <TableFillerRows rowCount={tenants.length} columns={6} />
            </tbody>
          </table>
        </div>
        {tenants.length === 0 && (
          <p role="status" className="py-3 text-center text-[13px] text-[var(--ds-ink-muted)]">
            {L("لا يوجد مستأجرون بعد.", "No tenants yet.")}
          </p>
        )}
      </SectionCard>

      {matrixLoading && (
        <PageState kind="loading" title={L("جارٍ تحميل مصفوفة القنوات…", "Loading channel matrix…")} />
      )}

      {matrix && !matrixLoading && (
        <SectionCard
          title={`${L("صلاحيات القنوات", "Channel access")} — ${matrix.tenant_name}`}
          action={L("المستخدم × القناة", "User × channel")}
        >
          <div className="mb-4 flex flex-wrap gap-3">
            {matrix.providers.map((provider) => (
              <span key={provider.provider} className="inline-flex items-center gap-1 rounded-md bg-[var(--ds-surface-subtle)] px-2 py-1 text-[11.5px]">
                {provider.connected ? <CheckCircle2 className="h-3 w-3 text-[var(--ds-success)]" /> : <Lock className="h-3 w-3 text-[var(--ds-ink-muted)]" />}
                {provider.display_name}
              </span>
            ))}
          </div>
          <div className="overflow-auto scroll-slim">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 z-10 bg-[var(--ds-table-head-bg)]">
                <tr className="border-b border-[var(--ds-line)] text-[11px] text-[var(--ds-ink-muted)]">
                  <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-medium">م</th>
                  <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("المستخدم", "User")}</th>
                  {matrix.providers.map((provider) => (
                    <th key={provider.provider} className="h-8 px-2.5 py-0 text-center font-medium">
                      {provider.display_name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrix.members.map((member, index) => (
                  <tr key={member.id} className="border-b border-[var(--ds-line)]">
                    <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-[var(--ds-ink-muted)]">{index + 1}</td>
                    <td className="h-[34px] px-2.5 py-0">
                      <div className="font-medium"><bdi>{member.full_name || member.email}</bdi></div>
                      <div className="text-[11px] text-[var(--ds-ink-muted)]">{member.role_code} · <bdi dir="ltr">{member.email}</bdi></div>
                    </td>
                    {matrix.providers.map((provider) => {
                      const row = accessMap.get(`${member.id}:${provider.provider}`);
                      const enabled = row ? row.enabled : true;
                      const key = `${member.id}:${provider.provider}`;
                      return (
                        <td key={provider.provider} className="h-[34px] px-2.5 py-0 text-center">
                          <IconButton
                            label={`${provider.display_name}: ${enabled ? L("مسموح — اضغط للإيقاف", "Enabled — click to disable") : L("مقفول — اضغط للتفعيل", "Disabled — click to enable")}`}
                            variant="secondary"
                            size="sm"
                            aria-pressed={enabled}
                            disabled={savingCell === key}
                            onClick={() => onToggle(member, provider.provider, !enabled)}
                            style={enabled
                              ? { borderColor: "var(--ds-success)", background: "var(--ds-success-soft)", color: "var(--ds-success)" }
                              : { color: "var(--ds-ink-muted)" }}
                          >
                            {enabled ? <Unlock className="h-3.5 w-3.5" aria-hidden /> : <Lock className="h-3.5 w-3.5" aria-hidden />}
                          </IconButton>
                        </td>
                      );
                    })}
                  </tr>
                ))}
                <TableFillerRows rowCount={matrix.members.length} columns={1 + matrix.providers.length} ariaHidden />
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-[11.5px] leading-relaxed text-[var(--ds-ink-muted)]">
            {L(
              "القفل هنا يخص ظهور القناة لهذا المستخدم في صندوق الوارد. فصل القناة نفسه يتم من إعدادات القنوات.",
              "This lock controls whether the channel appears for this user in the inbox. Disconnecting the channel itself stays in Channels settings."
            )}
          </p>
        </SectionCard>
      )}
    </div>
  );
}

function VisitorsTab({ L, data, summary }) {
  const items = data?.items || [];
  const series = summary?.series || [];
  const peak = Math.max(1, ...series.map((row) => row.events));
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <KpiCard label={L("إجمالي الأحداث", "Total events")} value={fmt(data?.total)} sub={L("آخر 24 ساعة", "last 24h")} />
        <KpiCard label={L("زوار فريدون", "Unique visitors")} value={fmt(data?.unique_visitors)} sub={L("آخر 24 ساعة", "last 24h")} />
        <KpiCard label={L("أكثر صفحة", "Top page")} value={data?.top_paths?.[0]?.path || "—"} sub={data?.top_paths?.[0]?.count != null ? `${fmt(data.top_paths[0].count)} ${L("زيارة في آخر 24 ساعة", "visits in the last 24h")}` : L("آخر 24 ساعة", "last 24h")} />
      </div>
      {series.length > 0 && (
        <SectionCard title={L("الحدث بالساعة (24 ساعة)", "Events by hour (24h)")}>
          <div className="flex items-end gap-3" dir="ltr">
            {series.map((row) => (
              <div
                key={row.bucket}
                title={`${row.bucket.slice(11, 16)} — ${row.events} events / ${row.errors} errors`}
                className="flex-1 rounded-t [background:color-mix(in_srgb,var(--ds-action)_38%,transparent)]"
                style={{ height: `${Math.max(6, Math.round((row.events / peak) * 72))}px` }}
              />
            ))}
          </div>
          <div className="mt-2 grid gap-3 text-[12px] tabular-nums text-[var(--ds-ink-muted)] sm:grid-cols-3">
            <span>
              {L("معدل الأخطاء", "Error rate")}:{" "}
              <span className="font-medium text-[var(--ds-ink)]">{((summary?.error_rate || 0) * 100).toFixed(1)}%</span>
            </span>
            <span>
              {L("زمن التحميل الوسيط (p50)", "Load p50")}:{" "}
              <span className="font-medium text-[var(--ds-ink)]">{summary?.perf_p50_ms != null ? `${summary.perf_p50_ms} ms` : "—"}</span>
            </span>
            <span>
              {L("زمن التحميل عند النسبة 95 (p95)", "Load p95")}:{" "}
              <span className="font-medium text-[var(--ds-ink)]">{summary?.perf_p95_ms != null ? `${summary.perf_p95_ms} ms` : "—"}</span>
            </span>
          </div>
        </SectionCard>
      )}
      <SectionCard title={L("أحداث الزوار", "Visitor events")}>
        <div className="overflow-auto scroll-slim">
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 z-10 bg-[var(--ds-table-head-bg)]">
              <tr className="border-b border-[var(--ds-line)] text-[11px] text-[var(--ds-ink-muted)]">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-medium">م</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("الحدث", "Event")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("الصفحة", "Path")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("الزائر", "Visitor")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-start font-medium">{L("التفاصيل", "Detail")}</th>
                <th scope="col" className="h-8 px-2.5 py-0 text-end font-medium">{L("الوقت", "Time")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((event, index) => (
                <tr key={event.id} className="border-b border-[var(--ds-line)]">
                  <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-[var(--ds-ink-muted)]">{index + 1}</td>
                  <td className="h-[34px] px-2.5 py-0">
                    <Badge tone={event.event_type === "error" ? "destructive" : event.event_type === "click" ? "primary" : "muted"}>
                      {event.event_type}
                    </Badge>
                  </td>
                  <td className="max-w-[260px] truncate h-[34px] px-2.5 py-0" dir="ltr" title={event.path}>{event.path}</td>
                  <td className="h-[34px] px-2.5 py-0 font-mono text-[11px] text-[var(--ds-ink-muted)]" dir="ltr">{event.visitor_id.slice(0, 8)}</td>
                  <td className="max-w-[260px] truncate h-[34px] px-2.5 py-0 text-[var(--ds-ink-muted)]">
                    {event.element || (event.duration_ms != null ? `${event.duration_ms} ms` : event.status_code || "—")}
                  </td>
                  <td className="h-[34px] px-2.5 py-0 text-end text-[11px] tabular-nums text-[var(--ds-ink-muted)]">{time(event.created_at)}</td>
                </tr>
              ))}
              <TableFillerRows rowCount={items.length} columns={5} />
            </tbody>
          </table>
        </div>
          {items.length === 0 && (
            <p role="status" className="py-3 text-center text-[13px] text-[var(--ds-ink-muted)]">
              {L("لا توجد أحداث بعد. افتح الموقع العام وسجّل زيارة.", "No events yet. Open the public site and record a visit.")}
            </p>
          )}
      </SectionCard>
    </div>
  );
}

function SystemTab({ L, data }) {
  const tone = TONE[data?.status] || "muted";
  const outbox = data?.outbox || {};
  const deliveries = data?.webhook_deliveries || {};
  const ingress = data?.webhook_ingress || {};
  const visitors = data?.visitors || {};
  const alerts = data?.alerts || [];
  const probe = data?.probe;
  const probeResults = probe?.results || [];
  const age = (seconds) => {
    if (seconds == null) return L("لا يوجد", "none");
    if (seconds < 90) return `${seconds}s`;
    if (seconds < 5400) return `${Math.round(seconds / 60)}m`;
    return `${Math.round(seconds / 3600)}h`;
  };
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <Badge tone={tone}>{data?.status || "—"}</Badge>
        <span className="text-[11.5px] tabular-nums text-[var(--ds-ink-muted)]">{time(data?.generated_at)}</span>
      </div>

      {alerts.length > 0 && (
        <SectionCard title={L("تنبيهات نشطة — راجعها قبل العميل", "Active alerts — see them before customers do")}>
          <ul className="space-y-3">
            {alerts.map((alert) => (
              <li key={alert.fingerprint} className="flex items-start gap-3 text-[12.5px]">
                <Badge tone={alert.severity === "critical" ? "destructive" : "warning"}>{alert.severity}</Badge>
                <div>
                  <div className="font-medium"><bdi>{alert.code}</bdi></div>
                  <div className="text-[var(--ds-ink-muted)]"><bdi>{alert.detail}</bdi></div>
                </div>
              </li>
            ))}
          </ul>
        </SectionCard>
      )}

      {probeResults.length > 0 && (
        <SectionCard title={L("فحص المكوّنات (فحوص اصطناعية)", "Synthetic probes")}>
          <div className="space-y-3 text-[12.5px]">
            {probeResults.map((result) => (
              <div key={result.url} className="flex items-center justify-between gap-3">
                <span className="max-w-[60%] truncate font-mono text-[11px] text-[var(--ds-ink-muted)]" dir="ltr" title={result.url}>{result.url}</span>
                <span className="flex items-center gap-3">
                  <span className="tabular-nums text-[var(--ds-ink-muted)]">{result.ms} ms</span>
                  <Badge tone={result.ok ? "success" : "destructive"}>
                    {result.ok ? L("يعمل", "up") : result.detail || L("فشل", "down")}
                  </Badge>
                </span>
              </div>
            ))}
          </div>
          {probe?.at && (
            <div className="mt-2 text-[11px] tabular-nums text-[var(--ds-ink-muted)]">
              {L("آخر فحص", "Last run")}: {time(probe.at)}
            </div>
          )}
        </SectionCard>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <SectionCard title={L("قائمة انتظار الأحداث", "Event backlog (Outbox)")}>
          <dl className="space-y-3 text-[12.5px]">
            <Row label={L("في الانتظار", "Pending")} value={fmt(outbox.pending)} />
            <Row label={L("فاشلة", "Failed")} value={fmt(outbox.failed)} />
            <Row
              label={L("أقدم صف معلّق", "Oldest pending")}
              value={age(outbox.oldest_pending_age_seconds)}
            />
          </dl>
        </SectionCard>
        <SectionCard title={L("تسليمات إشعارات الويب", "Webhook deliveries")}>
          <dl className="space-y-3 text-[12.5px]">
            <Row label={L("في الطابور", "Queued")} value={fmt(deliveries.queued)} />
            <Row label={L("فاشلة", "Failed")} value={fmt(deliveries.failed)} />
            <Row label={L("منتهية", "Dead")} value={fmt(deliveries.dead)} />
            <Row
              label={L("أقدم صف في الطابور", "Oldest queued")}
              value={age(deliveries.oldest_queued_age_seconds)}
            />
          </dl>
        </SectionCard>
        <SectionCard title={L("استقبال إشعارات الويب (24 ساعة)", "Webhook ingress (24h)")}>
          <dl className="space-y-3 text-[12.5px]">
            <Row label={L("فاشلة/منتهية", "Failed / dead")} value={fmt(ingress.failed_24h)} />
          </dl>
        </SectionCard>
        <SectionCard title={L("سلوك الزوار (24 ساعة)", "Visitor behavior (24h)")}>
          <dl className="space-y-3 text-[12.5px]">
            <Row label={L("أحداث", "Events")} value={fmt(visitors.events_24h)} />
            <Row label={L("أخطاء", "Errors")} value={fmt(visitors.errors_24h)} />
            <Row label={L("معدل الأخطاء", "Error rate")} value={`${((visitors.error_rate || 0) * 100).toFixed(1)}%`} />
          </dl>
        </SectionCard>
      </div>
    </div>
  );
}

function Row({ label, value }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-[var(--ds-ink-muted)]">{label}</dt>
      <dd className="font-medium tabular-nums text-[var(--ds-ink)]">{value}</dd>
    </div>
  );
}

function SpendCell({ L, tenant }) {
  // Money crosses the wire as Decimal STRINGS on purpose (ADR-053) — derive
  // the ratio from the strings' numeric values at render, never store floats.
  const spend = Number(tenant.ai_spend || "0");
  const cap = Number(tenant.ai_cap || "0");
  const ratio = cap > 0 ? (spend / cap) * 100 : 0;
  // Same thresholds the runtime's own alerts fire at: 50 / 80 / 90 / 100.
  const tone = ratio >= 90 ? "destructive" : ratio >= 80 ? "warning" : ratio >= 50 ? "primary" : "muted";
  const barTone =
    ratio >= 90 ? "bg-[var(--ds-danger)]" : ratio >= 80 ? "bg-[var(--ds-warning)]" : ratio >= 50 ? "bg-[var(--ds-action)]" : "bg-[var(--ds-success)]";
  return (
    <div className="min-w-36" title={`${tenant.ai_on_exceed} · ${tenant.ai_cap_source}`}>
      <div className="flex items-center justify-between gap-3 text-[11.5px] tabular-nums">
        <span className="font-medium">{spend.toFixed(2)}</span>
        <span className="text-[var(--ds-ink-muted)]">/ {cap.toFixed(0)}</span>
      </div>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-[var(--ds-surface-subtle)]">
        <div
          className={`h-full rounded-full ${barTone}`}
          style={{ width: `${Math.min(100, Math.max(ratio > 0 ? 4 : 0, ratio))}%` }}
        />
      </div>
      <div className="mt-1 flex items-center gap-3 text-[11px] tabular-nums text-[var(--ds-ink-muted)]">
        <span>{ratio.toFixed(0)}%</span>
        {tenant.ai_failed_runs_24h > 0 && (
          <Badge tone="warning">
            {L("فشل 24س", "failed 24h")}: {tenant.ai_failed_runs_24h}
          </Badge>
        )}
        {tenant.ai_on_exceed === "warn" && <Badge tone="muted">{L("تحذير فقط", "warn only")}</Badge>}
      </div>
      <span className="sr-only">{L("نسبة الصرف", "spend ratio")}: <Badge tone={tone}>{ratio.toFixed(0)}%</Badge></span>
    </div>
  );
}

