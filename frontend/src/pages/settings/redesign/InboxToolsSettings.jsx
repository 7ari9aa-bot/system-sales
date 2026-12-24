import React, { useCallback, useEffect, useState } from "react";
import { Download, Pencil, Plus, Printer, Trash2 } from "lucide-react";
import { api, apiUrl, getWorkspaceScope } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Switch } from "@/components/ui/switch";

/**
 * Inbox tools settings (Settings → Channels → Inbox tools): saved replies,
 * greeting/away + business hours, and the reply-team report with CSV and
 * print. Cards are warm-tinted and sized to their task — the report tiles
 * are compact numbers, the hours grid is one row per day, nothing is an
 * equal filler card. Lists scroll (thin) only when they overflow.
 */

const CHANNELS = ["whatsapp", "instagram", "messenger", "telegram", "webchat"];
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

const cardClass =
  "rounded-2xl border border-[var(--warm-border)] bg-[var(--warm-bg-soft)] p-4 shadow-sm dark:border-border dark:bg-card";
const inputClass =
  "w-full rounded-lg border border-[var(--warm-border-strong)] bg-white/70 px-3 py-2 text-[13px] outline-none focus:border-primary dark:border-border dark:bg-background";
const primaryBtn =
  "inline-flex items-center gap-1.5 rounded-xl bg-primary px-4 py-2 text-[13px] font-semibold text-primary-foreground disabled:opacity-60";
const ghostBtn =
  "inline-flex items-center gap-1.5 rounded-xl border border-[var(--warm-border-strong)] bg-white/70 px-3 py-2 text-[12.5px] font-semibold disabled:opacity-60 dark:border-border dark:bg-background";

function Card({ title, desc, children, testId }) {
  return (
    <section className={cardClass} data-testid={testId}>
      <h3 className="text-[15px] font-bold">{title}</h3>
      {desc && <p className="mt-0.5 text-[12.5px] leading-5 text-muted-foreground">{desc}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

function StateLine({ loading, error, empty, t, onRetry }) {
  if (loading)
    return (
      <p role="status" className="py-3 text-center text-[12.5px] text-muted-foreground">
        {t("inboxTools.loading")}
      </p>
    );
  if (error)
    return (
      <p role="alert" className="py-2 text-[12.5px] text-destructive">
        {error}{" "}
        {onRetry && (
          <button type="button" className="font-semibold underline" onClick={onRetry}>
            {t("common.retry", "Retry")}
          </button>
        )}
      </p>
    );
  if (empty)
    return <p className="py-3 text-[12.5px] leading-5 text-muted-foreground">{empty}</p>;
  return null;
}

function ChannelChecks({ value, onChange, t }) {
  return (
    <div className="flex flex-wrap gap-2">
      {CHANNELS.map((channel) => {
        const active = value.includes(channel);
        return (
          <button
            key={channel}
            type="button"
            aria-pressed={active}
            onClick={() =>
              onChange(active ? value.filter((c) => c !== channel) : [...value, channel])
            }
            className={
              "rounded-full border px-3 py-1 text-[12px] font-medium transition-colors " +
              (active
                ? "border-primary bg-primary text-primary-foreground"
                : "border-[var(--warm-border-strong)] bg-white/70 hover:bg-[var(--warm-hover)] dark:border-border dark:bg-background")
            }
          >
            {t(`channel.${channel}`, channel)}
          </button>
        );
      })}
    </div>
  );
}

function SavedRepliesCard({ t }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState(null); // {id?, title, shortcut, body, channels}
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      const data = await api("/inbox/saved-replies");
      setItems(data.items || []);
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
      setItems([]);
    }
  }, [t]);
  useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const body = {
        title: form.title,
        shortcut: form.shortcut || null,
        body: form.body,
        channels: form.channels,
      };
      if (form.id) await api(`/inbox/saved-replies/${form.id}`, { method: "PUT", body });
      else await api("/inbox/saved-replies", { method: "POST", body });
      setForm(null);
      await load();
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (item) => {
    if (!window.confirm(`${t("inboxTools.delete")} «${item.title}»؟`)) return;
    try {
      await api(`/inbox/saved-replies/${item.id}`, { method: "DELETE" });
      await load();
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    }
  };

  return (
    <Card
      title={t("inboxTools.savedReplies")}
      desc={t("inboxTools.savedReplies.desc")}
      testId="inbox-tools-saved-replies"
    >
      <StateLine
        loading={items === null}
        error={error}
        empty={items?.length === 0 && !form ? t("inboxTools.savedReplies.empty") : ""}
        t={t}
        onRetry={() => void load()}
      />
      {items?.length > 0 && (
        <ul className="scrollbar-thin max-h-80 divide-y divide-[var(--warm-divider)] overflow-y-auto dark:divide-border">
          {items.map((item) => (
            <li key={item.id} className="flex items-start gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 text-[13px] font-semibold">
                  {item.title}
                  {item.shortcut && (
                    <span dir="ltr" className="rounded bg-[var(--warm-chip)] px-1.5 py-0.5 text-[10.5px] text-[var(--warm-text)] dark:bg-surface">
                      /{item.shortcut}
                    </span>
                  )}
                  <span className="text-[11px] font-normal text-muted-foreground">
                    {t("inboxTools.savedReplies.used", { count: item.usage_count })}
                  </span>
                </div>
                <p className="mt-0.5 line-clamp-2 text-[12.5px] leading-5 text-muted-foreground">{item.body}</p>
              </div>
              <button type="button" aria-label={t("inboxTools.edit")} className={ghostBtn} onClick={() => setForm({ ...item, shortcut: item.shortcut || "" })}>
                <Pencil className="h-3.5 w-3.5" />
              </button>
              <button type="button" aria-label={t("inboxTools.delete")} className={ghostBtn} onClick={() => void remove(item)}>
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {form ? (
        <div className="mt-3 grid gap-2.5 rounded-2xl border border-[var(--warm-border)] bg-[var(--warm-panel)] p-3 dark:border-border dark:bg-surface/40">
          <div className="grid gap-2.5 sm:grid-cols-2">
            <label className="text-[12.5px] font-medium">
              {t("inboxTools.savedReplies.titleField")}
              <input className={inputClass + " mt-1"} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            </label>
            <label className="text-[12.5px] font-medium">
              {t("inboxTools.savedReplies.shortcut")}
              <input dir="ltr" className={inputClass + " mt-1 text-start"} value={form.shortcut} onChange={(e) => setForm({ ...form, shortcut: e.target.value })} placeholder="shipping" />
            </label>
          </div>
          <label className="text-[12.5px] font-medium">
            {t("inboxTools.savedReplies.body")}
            <textarea rows={3} className={inputClass + " mt-1"} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
          </label>
          <div>
            <p className="mb-1.5 text-[12.5px] font-medium">{t("inboxTools.savedReplies.channels")}</p>
            <ChannelChecks t={t} value={form.channels} onChange={(channels) => setForm({ ...form, channels })} />
          </div>
          <div className="flex gap-2">
            <button type="button" disabled={busy || !form.title.trim() || !form.body.trim()} className={primaryBtn} onClick={() => void save()}>
              {t("inboxTools.save")}
            </button>
            <button type="button" className={ghostBtn} onClick={() => setForm(null)}>
              {t("inboxTools.cancel")}
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          className={primaryBtn + " mt-3"}
          onClick={() => setForm({ title: "", shortcut: "", body: "", channels: [] })}
        >
          <Plus className="h-4 w-4" /> {t("inboxTools.savedReplies.add")}
        </button>
      )}
    </Card>
  );
}

function AutomationCard({ t }) {
  const [value, setValue] = useState(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      setValue(await api("/inbox/automation"));
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    }
  }, [t]);
  useEffect(() => {
    void load();
  }, [load]);

  if (!value)
    return (
      <Card title={t("inboxTools.automation")} desc={t("inboxTools.automation.desc")} testId="inbox-tools-automation">
        <StateLine loading={!error} error={error} t={t} onRetry={() => void load()} />
      </Card>
    );

  const set = (patch) => {
    setValue({ ...value, ...patch });
    setSaved(false);
  };
  const dayHours = (day) => value.business_hours?.[day]?.[0] || null;
  const setDay = (day, interval) => {
    const hours = { ...(value.business_hours || {}) };
    hours[day] = interval ? [interval] : [];
    set({ business_hours: hours });
  };

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const data = await api("/inbox/automation", {
        method: "PUT",
        body: {
          greeting_enabled: value.greeting_enabled,
          greeting_text: value.greeting_text,
          away_enabled: value.away_enabled,
          away_text: value.away_text,
          business_hours: value.business_hours || {},
          channels: value.channels || [],
          send_when_agent_enabled: value.send_when_agent_enabled,
        },
      });
      setValue(data);
      setSaved(true);
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={t("inboxTools.automation")} desc={t("inboxTools.automation.desc")} testId="inbox-tools-automation">
      <p className="mb-3 inline-flex rounded-full bg-[var(--warm-chip)] px-3 py-1 text-[12px] font-semibold text-[var(--warm-text)] dark:bg-surface dark:text-foreground">
        {value.open_now ? t("inboxTools.openNow") : t("inboxTools.closedNow")}
        {value.timezone ? ` · ${value.timezone}` : ""}
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-[var(--warm-border)] bg-[var(--warm-panel)] p-3 dark:border-border dark:bg-surface/40">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-[13.5px] font-bold">{t("inboxTools.greeting")}</p>
              <p className="text-[12px] leading-5 text-muted-foreground">{t("inboxTools.greeting.desc")}</p>
            </div>
            <Switch
              aria-label={t("inboxTools.greeting")}
              checked={value.greeting_enabled}
              onCheckedChange={(checked) => set({ greeting_enabled: checked })}
            />
          </div>
          <textarea
            rows={3}
            maxLength={1024}
            className={inputClass + " mt-2"}
            value={value.greeting_text}
            onChange={(e) => set({ greeting_text: e.target.value })}
            placeholder={t("inboxTools.greeting")}
            aria-label={t("inboxTools.greeting")}
          />
        </div>
        <div className="rounded-2xl border border-[var(--warm-border)] bg-[var(--warm-panel)] p-3 dark:border-border dark:bg-surface/40">
          <div className="flex items-center justify-between gap-3">
            <div>
              <p className="text-[13.5px] font-bold">{t("inboxTools.away")}</p>
              <p className="text-[12px] leading-5 text-muted-foreground">{t("inboxTools.away.desc")}</p>
            </div>
            <Switch
              aria-label={t("inboxTools.away")}
              checked={value.away_enabled}
              onCheckedChange={(checked) => set({ away_enabled: checked })}
            />
          </div>
          <textarea
            rows={3}
            maxLength={1024}
            className={inputClass + " mt-2"}
            value={value.away_text}
            onChange={(e) => set({ away_text: e.target.value })}
            placeholder={t("inboxTools.away")}
            aria-label={t("inboxTools.away")}
          />
        </div>
      </div>

      <h4 className="mt-4 text-[13.5px] font-bold">{t("inboxTools.hours")}</h4>
      <div className="mt-2 grid gap-1.5">
        {DAYS.map((day) => {
          const interval = dayHours(day);
          return (
            <div key={day} className="flex flex-wrap items-center gap-2 rounded-xl bg-[var(--warm-panel)] px-3 py-1.5 dark:bg-surface/40">
              <span className="w-20 text-[12.5px] font-semibold">{t(`inboxTools.day.${day}`)}</span>
              <Switch
                aria-label={`${t(`inboxTools.day.${day}`)} ${t("inboxTools.closed")}`}
                checked={Boolean(interval)}
                onCheckedChange={(checked) => setDay(day, checked ? ["10:00", "22:00"] : null)}
              />
              {interval ? (
                <span dir="ltr" className="flex items-center gap-1.5">
                  <input type="time" value={interval[0]} aria-label={t(`inboxTools.day.${day}`)} className="rounded-lg border border-[var(--warm-border-strong)] bg-white/70 px-2 py-1 text-[12.5px] dark:border-border dark:bg-background" onChange={(e) => setDay(day, [e.target.value, interval[1]])} />
                  <span aria-hidden="true">–</span>
                  <input type="time" value={interval[1]} aria-label={t(`inboxTools.day.${day}`)} className="rounded-lg border border-[var(--warm-border-strong)] bg-white/70 px-2 py-1 text-[12.5px] dark:border-border dark:bg-background" onChange={(e) => setDay(day, [interval[0], e.target.value])} />
                </span>
              ) : (
                <span className="text-[12.5px] text-muted-foreground">{t("inboxTools.closed")}</span>
              )}
            </div>
          );
        })}
      </div>

      <div className="mt-4 grid gap-3">
        <div>
          <p className="mb-1.5 text-[12.5px] font-medium">{t("inboxTools.savedReplies.channels")}</p>
          <ChannelChecks t={t} value={value.channels || []} onChange={(channels) => set({ channels })} />
        </div>
        <div className="flex items-start justify-between gap-3 rounded-xl bg-[var(--warm-panel)] px-3 py-2 dark:bg-surface/40">
          <div>
            <p className="text-[13px] font-semibold">{t("inboxTools.agentBoth")}</p>
            <p className="text-[12px] leading-5 text-muted-foreground">{t("inboxTools.agentBoth.desc")}</p>
          </div>
          <Switch
            aria-label={t("inboxTools.agentBoth")}
            checked={value.send_when_agent_enabled}
            onCheckedChange={(checked) => set({ send_when_agent_enabled: checked })}
          />
        </div>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-[12.5px] text-destructive">
          {error}
        </p>
      )}
      <div className="mt-3 flex items-center gap-3">
        <button type="button" disabled={busy} className={primaryBtn} onClick={() => void save()}>
          {t("inboxTools.save")}
        </button>
        {saved && <span role="status" className="text-[12.5px] font-semibold text-[var(--warm-success)]">✓ {t("inboxTools.saved")}</span>}
      </div>
    </Card>
  );
}

export function formatDuration(seconds, lang = "ar") {
  if (seconds == null) return "—";
  if (seconds < 60) return lang === "ar" ? `${seconds} ثانية` : `${seconds}s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return lang === "ar" ? `${minutes} دقيقة` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return lang === "ar" ? `${hours} ساعة${rest ? ` و${rest} دقيقة` : ""}` : `${hours}h${rest ? ` ${rest}m` : ""}`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[ch]);
}

function ReportCard({ t, lang }) {
  const [days, setDays] = useState(30);
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setReport(await api(`/inbox/report?days=${days}`));
    } catch (e) {
      setError(e?.message || t("inboxTools.error"));
      setReport(null);
    }
  }, [days, t]);
  useEffect(() => {
    void load();
  }, [load]);

  const downloadCsv = async () => {
    try {
      const { workspaceId, locationId } = getWorkspaceScope();
      const res = await fetch(apiUrl(`/inbox/report.csv?days=${days}`), {
        credentials: "include",
        headers: {
          ...(workspaceId ? { "X-Workspace-Id": workspaceId } : {}),
          ...(locationId ? { "X-Location-Id": locationId } : {}),
        },
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const url = URL.createObjectURL(await res.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `inbox-report-${days}d.csv`;
      link.click();
      URL.revokeObjectURL(url);
      return;
    } catch {
      // Fallback: build the CSV from the report already on screen.
      if (!report) return;
      const rows = [["section", "key", "value", "extra"]];
      Object.entries(report.summary).forEach(([k, v]) => rows.push(["summary", k, v, ""]));
      report.by_channel.forEach((r) => rows.push(["channel", r.channel, r.inbound, r.replies]));
      report.by_agent.forEach((r) => rows.push(["agent", r.name, r.replies, r.conversations]));
      const csv = "\ufeff" + rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `inbox-report-${days}d.csv`;
      link.click();
      URL.revokeObjectURL(url);
    }
  };

  const print = () => {
    if (!report) return;
    const tiles = [
      [t("inboxTools.report.new"), report.summary.new_conversations],
      [t("inboxTools.report.resolved"), report.summary.resolved],
      [t("inboxTools.report.inbound"), report.summary.inbound_messages],
      [t("inboxTools.report.replies"), report.summary.replies],
      [t("inboxTools.report.firstResponse"), formatDuration(report.first_response.median_seconds, lang)],
      [t("inboxTools.report.unassigned"), report.summary.unassigned_open],
    ];
    const win = window.open("", "_blank");
    if (!win) return;
    win.document.write(
      `<!doctype html><html lang="${lang}" dir="${lang === "ar" ? "rtl" : "ltr"}"><head><meta charset="utf-8"><title>${escapeHtml(t("inboxTools.report"))}</title>` +
        `<style>body{font-family:system-ui,sans-serif;padding:24px;color:black}table{border-collapse:collapse;width:100%;margin:12px 0}td,th{border:1px solid silver;padding:6px 10px;text-align:start}.tiles{display:flex;flex-wrap:wrap;gap:12px}.tile{border:1px solid silver;background:whitesmoke;border-radius:12px;padding:12px 16px}.tile b{display:block;font-size:22px}</style></head><body>` +
        `<h1>${escapeHtml(t("inboxTools.report"))} — ${escapeHtml(t("inboxTools.report.days", { days }))}</h1>` +
        `<div class="tiles">${tiles.map(([label, value]) => `<div class="tile"><b>${escapeHtml(value)}</b>${escapeHtml(label)}</div>`).join("")}</div>` +
        `<h2>${escapeHtml(t("inboxTools.report.byChannel"))}</h2><table>${report.by_channel.map((r) => `<tr><td>${escapeHtml(t(`channel.${r.channel}`, r.channel))}</td><td>${r.inbound}</td><td>${r.replies}</td></tr>`).join("")}</table>` +
        `<h2>${escapeHtml(t("inboxTools.report.byAgent"))}</h2><table>${report.by_agent.map((r) => `<tr><td>${escapeHtml(r.name)}</td><td>${r.replies}</td><td>${r.conversations}</td></tr>`).join("")}</table>` +
        `</body></html>`
    );
    win.document.close();
    win.focus();
    win.print();
  };

  const tiles = report
    ? [
        [t("inboxTools.report.new"), report.summary.new_conversations],
        [t("inboxTools.report.resolved"), report.summary.resolved],
        [t("inboxTools.report.inbound"), report.summary.inbound_messages],
        [t("inboxTools.report.replies"), report.summary.replies],
        [t("inboxTools.report.firstResponse"), formatDuration(report.first_response.median_seconds, lang)],
        [t("inboxTools.report.firstAverage"), formatDuration(report.first_response.average_seconds, lang)],
        [t("inboxTools.report.answered"), report.first_response.answered],
        [t("inboxTools.report.unassigned"), report.summary.unassigned_open],
        [t("inboxTools.report.waiting"), report.summary.waiting_unread],
      ]
    : [];

  return (
    <Card title={t("inboxTools.report")} desc={t("inboxTools.report.desc")} testId="inbox-tools-report">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        {[7, 30, 90].map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={days === value}
            onClick={() => setDays(value)}
            className={
              "rounded-full border px-3 py-1 text-[12px] font-medium " +
              (days === value
                ? "border-primary bg-primary text-primary-foreground"
                : "border-[var(--warm-border-strong)] bg-white/70 dark:border-border dark:bg-background")
            }
          >
            {t("inboxTools.report.days", { days: value })}
          </button>
        ))}
        <span className="ms-auto flex gap-2">
          <button type="button" className={ghostBtn} onClick={() => void downloadCsv()} disabled={!report}>
            <Download className="h-3.5 w-3.5" /> {t("inboxTools.report.export")}
          </button>
          <button type="button" className={ghostBtn} onClick={print} disabled={!report}>
            <Printer className="h-3.5 w-3.5" /> {t("inboxTools.report.print")}
          </button>
        </span>
      </div>
      <StateLine loading={!report && !error} error={error} t={t} onRetry={() => void load()} />
      {report && (
        <>
          <div className="flex flex-wrap gap-2">
            {tiles.map(([label, value]) => (
              <div key={label} className="min-w-[118px] flex-1 rounded-2xl border border-[var(--warm-border)] bg-[var(--warm-panel)] px-3 py-2.5 dark:border-border dark:bg-surface/40">
                <div className="text-[20px] font-bold leading-6 tabular-nums">{value}</div>
                <div className="text-[11.5px] text-muted-foreground">{label}</div>
              </div>
            ))}
          </div>
          {report.by_channel.length === 0 && report.by_agent.length === 0 ? (
            <p className="py-3 text-[12.5px] text-muted-foreground">{t("inboxTools.report.empty")}</p>
          ) : (
            <div className="mt-3 grid gap-3 lg:grid-cols-2">
              <div>
                <h4 className="mb-1.5 text-[13px] font-bold">{t("inboxTools.report.byChannel")}</h4>
                <div className="scrollbar-thin max-h-56 overflow-y-auto rounded-xl border border-[var(--warm-border)] dark:border-border">
                  <table className="w-full text-[12.5px]">
                    <tbody>
                      {report.by_channel.map((row) => (
                        <tr key={row.channel} className="border-b border-[var(--warm-border-soft)] last:border-0 dark:border-border">
                          <td className="px-3 py-2 font-medium">{t(`channel.${row.channel}`, row.channel)}</td>
                          <td className="px-3 py-2 tabular-nums">{row.inbound}</td>
                          <td className="px-3 py-2 tabular-nums">{row.replies}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
              <div>
                <h4 className="mb-1.5 text-[13px] font-bold">{t("inboxTools.report.byAgent")}</h4>
                <div className="scrollbar-thin max-h-56 overflow-y-auto rounded-xl border border-[var(--warm-border)] dark:border-border">
                  <table className="w-full text-[12.5px]">
                    <thead>
                      <tr className="text-muted-foreground">
                        <th className="px-3 py-2 text-start font-medium">{t("inboxTools.report.agent")}</th>
                        <th className="px-3 py-2 text-start font-medium">{t("inboxTools.report.replies")}</th>
                        <th className="px-3 py-2 text-start font-medium">{t("inboxTools.report.conversations")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.by_agent.map((row) => (
                        <tr key={row.user_id} className="border-t border-[var(--warm-border-soft)] dark:border-border">
                          <td className="px-3 py-2 font-medium">{row.name}</td>
                          <td className="px-3 py-2 tabular-nums">{row.replies}</td>
                          <td className="px-3 py-2 tabular-nums">{row.conversations}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export default function InboxToolsSettings({ lang = "ar" }) {
  const t = useT();
  return (
    <div className="grid gap-4" data-testid="inbox-tools-settings">
      <SavedRepliesCard t={t} />
      <AutomationCard t={t} />
      <ReportCard t={t} lang={lang} />
    </div>
  );
}
