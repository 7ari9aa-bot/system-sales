/** The shop's size charts (G13, settings round 2).
 *
 * A chart names the size system its sizes are numbered in (EU/US/UK —
 * the same systems `catalog.size_system` picks between), links to one of
 * the shop's size sets, and carries one measurement row per size
 * (`{size, measures: {chest_cm: 104, …}}`). Rows are JSONB, not a fixed
 * column per measure, so a shirt chart and a shoe chart hold different
 * measures. Retiring keeps old products' charts; deleting is only for a
 * chart nothing points at.
 */
import React from "react";
import { Loader2, Plus } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/dashboard/ui";

const SYSTEMS = ["EU", "US", "UK"];

/** "chest_cm=104, length_cm=70" -> {chest_cm: 104, length_cm: 70}. */
function parseMeasures(text) {
  const measures = {};
  for (const part of String(text ?? "").split(",")) {
    const [rawKey, rawVal] = part.split("=").map((s) => s?.trim());
    if (!rawKey || rawVal === undefined || rawVal === "") continue;
    const num = Number(rawVal);
    measures[rawKey] = Number.isFinite(num) && String(rawVal).match(/^-?\d+(\.\d+)?$/) ? num : rawVal.slice(0, 63);
  }
  return measures;
}

function measuresText(measures) {
  return Object.entries(measures ?? {})
    .map(([k, v]) => `${k}=${v}`)
    .join(", ");
}

export default function SizeChartsPanel() {
  const t = useT();
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [rows, setRows] = React.useState([]);
  const [name, setName] = React.useState("");
  const [system, setSystem] = React.useState("EU");
  const [openId, setOpenId] = React.useState(null);
  const [rowSize, setRowSize] = React.useState("");
  const [rowMeasures, setRowMeasures] = React.useState("");

  const load = React.useCallback(async () => {
    const res = await api("/apparel/size-charts");
    setRows(Array.isArray(res) ? res : []);
  }, []);

  React.useEffect(() => {
    let alive = true;
    load()
      .catch((e) => alive && setError(e?.message || t("settings.catalog.sizeCharts.loadError")))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [load, t]);

  async function add(e) {
    e?.preventDefault?.();
    const trimmed = name.trim();
    if (!trimmed) return;
    setError("");
    setNotice("");
    try {
      const created = await api("/apparel/size-charts", {
        method: "POST",
        body: { name: trimmed, size_system: system },
      });
      setName("");
      setRows((cur) => [...cur, created]);
      setNotice(t("settings.catalog.sizeCharts.added"));
    } catch (err) {
      setError(err?.message || t("settings.catalog.sizeCharts.saveError"));
    }
  }

  async function patch(chart, body) {
    setError("");
    setNotice("");
    try {
      const updated = await api(`/apparel/size-charts/${chart.id}`, { method: "PATCH", body });
      setRows((cur) => cur.map((r) => (r.id === chart.id ? updated : r)));
      setNotice(t("settings.catalog.sizeCharts.updated"));
    } catch (err) {
      setError(err?.message || t("settings.catalog.sizeCharts.saveError"));
    }
  }

  async function addRow(chart) {
    const size = rowSize.trim();
    if (!size) return;
    const measures = parseMeasures(rowMeasures);
    await patch(chart, { rows: [...(chart.rows ?? []), { size, measures }] });
    setRowSize("");
    setRowMeasures("");
  }

  async function remove(chart) {
    setError("");
    try {
      await api(`/apparel/size-charts/${chart.id}`, { method: "DELETE" });
      setRows((cur) => cur.filter((r) => r.id !== chart.id));
    } catch (err) {
      setError(err?.message || t("settings.catalog.sizeCharts.saveError"));
    }
  }

  return (
    <SettingCard
      title={t("settings.catalog.sizeCharts.title")}
      desc={t("settings.catalog.sizeCharts.desc")}
    >
      {loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.catalog.sizeCharts.loading")}
        </div>
      ) : (
        <>
          {error ? (
            <p role="alert" className="text-[13px] text-destructive">
              {error}
            </p>
          ) : null}
          {notice ? (
            <p role="status" className="text-[13px] text-emerald-700">
              {notice}
            </p>
          ) : null}
          {rows.length === 0 ? (
            <p className="py-2 text-[13px] text-muted-foreground">
              {t("settings.catalog.sizeCharts.empty")}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {rows.map((chart) => (
                <li key={chart.id} className="py-2 text-[13px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      className="font-semibold hover:underline"
                      onClick={() => setOpenId(openId === chart.id ? null : chart.id)}
                    >
                      {chart.name}
                    </button>
                    {chart.size_system ? (
                      <span className="num text-muted-foreground">{chart.size_system}</span>
                    ) : null}
                    <span className="text-muted-foreground">
                      {(chart.rows ?? []).length} {t("settings.catalog.sizeCharts.sizes")}
                    </span>
                    <Badge tone={chart.is_active ? "muted" : "warn"}>
                      {chart.is_active
                        ? t("settings.catalog.sizeCharts.active")
                        : t("settings.catalog.sizeCharts.retired")}
                    </Badge>
                    <span className="ms-auto flex gap-1.5">
                      {chart.is_active ? (
                        <Button size="sm" variant="outline" onClick={() => patch(chart, { is_active: false })}>
                          {t("settings.catalog.sizeCharts.retire")}
                        </Button>
                      ) : (
                        <Button size="sm" variant="outline" onClick={() => patch(chart, { is_active: true })}>
                          {t("settings.catalog.sizeCharts.reactivate")}
                        </Button>
                      )}
                      <Button size="sm" variant="outline" onClick={() => remove(chart)}>
                        {t("settings.catalog.sizeCharts.delete")}
                      </Button>
                    </span>
                  </div>
                  {openId === chart.id ? (
                    <div className="mt-2 space-y-1.5 ps-1">
                      {(chart.rows ?? []).map((r, i) => (
                        <p key={`${r.size}-${i}`} className="text-xs text-muted-foreground">
                          <span className="num font-semibold text-foreground">{r.size}</span>
                          {" — "}
                          {measuresText(r.measures)}
                        </p>
                      ))}
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <Input
                          value={rowSize}
                          onChange={(e) => setRowSize(e.target.value)}
                          placeholder={t("settings.catalog.sizeCharts.rowSize")}
                          className="h-8 w-20"
                        />
                        <Input
                          value={rowMeasures}
                          onChange={(e) => setRowMeasures(e.target.value)}
                          placeholder={t("settings.catalog.sizeCharts.rowMeasures")}
                          className="h-8 w-64"
                        />
                        <Button size="sm" variant="outline" onClick={() => addRow(chart)} disabled={!rowSize.trim()}>
                          {t("settings.catalog.sizeCharts.addRow")}
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}

          <form onSubmit={add} className="mt-3 flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
              {t("settings.catalog.sizeCharts.nameLabel")}
              <Input value={name} onChange={(e) => setName(e.target.value)} className="h-9 w-44" />
            </label>
            <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
              {t("settings.catalog.sizeCharts.systemLabel")}
              <select
                value={system}
                onChange={(e) => setSystem(e.target.value)}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
              >
                {SYSTEMS.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </label>
            <Button type="submit" disabled={!name.trim()}>
              <Plus className="h-4 w-4" /> {t("settings.catalog.sizeCharts.addButton")}
            </Button>
          </form>
        </>
      )}
    </SettingCard>
  );
}
