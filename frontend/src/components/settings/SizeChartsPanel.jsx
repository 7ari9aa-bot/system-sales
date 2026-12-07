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
import {
  Field,
  SettingsButton,
  SettingsNotice,
  SettingsSelect,
  SettingsTextInput,
} from "@/components/settings/ui";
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
        <div className="flex items-center gap-2 py-4 text-[13px] text-[var(--st-text-muted)]">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.catalog.sizeCharts.loading")}
        </div>
      ) : (
        <div className="space-y-3">
          {error ? <SettingsNotice tone="error">{error}</SettingsNotice> : null}
          {notice ? <SettingsNotice tone="success">{notice}</SettingsNotice> : null}
          {rows.length === 0 ? (
            <p className="py-2 text-[13px] text-[var(--st-text-muted)]">
              {t("settings.catalog.sizeCharts.empty")}
            </p>
          ) : (
            <ul className="divide-y divide-[var(--st-border)]">
              {rows.map((chart) => (
                <li key={chart.id} className="py-2 text-[13px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      className="font-semibold hover:underline"
                      aria-expanded={openId === chart.id}
                      onClick={() => setOpenId(openId === chart.id ? null : chart.id)}
                    >
                      {chart.name}
                    </button>
                    {chart.size_system ? (
                      <span className="num text-[var(--st-text-muted)]">{chart.size_system}</span>
                    ) : null}
                    <span className="text-[var(--st-text-muted)]">
                      {(chart.rows ?? []).length} {t("settings.catalog.sizeCharts.sizes")}
                    </span>
                    <Badge tone={chart.is_active ? "muted" : "warn"}>
                      {chart.is_active
                        ? t("settings.catalog.sizeCharts.active")
                        : t("settings.catalog.sizeCharts.retired")}
                    </Badge>
                    <span className="ms-auto flex gap-1.5">
                      {chart.is_active ? (
                        <SettingsButton size="sm" variant="secondary" onClick={() => patch(chart, { is_active: false })}>
                          {t("settings.catalog.sizeCharts.retire")}
                        </SettingsButton>
                      ) : (
                        <SettingsButton size="sm" variant="secondary" onClick={() => patch(chart, { is_active: true })}>
                          {t("settings.catalog.sizeCharts.reactivate")}
                        </SettingsButton>
                      )}
                      <SettingsButton size="sm" variant="danger" onClick={() => remove(chart)}>
                        {t("settings.catalog.sizeCharts.delete")}
                      </SettingsButton>
                    </span>
                  </div>
                  {openId === chart.id ? (
                    <div className="mt-2 space-y-1.5 ps-1">
                      {(chart.rows ?? []).map((r, i) => (
                        <p key={`${r.size}-${i}`} className="text-xs text-[var(--st-text-muted)]">
                          <span className="num font-semibold text-[var(--st-text)]">{r.size}</span>
                          {" — "}
                          {measuresText(r.measures)}
                        </p>
                      ))}
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        <SettingsTextInput
                          value={rowSize}
                          onChange={(e) => setRowSize(e.target.value)}
                          placeholder={t("settings.catalog.sizeCharts.rowSize")}
                          width="sm"
                        />
                        <SettingsTextInput
                          value={rowMeasures}
                          onChange={(e) => setRowMeasures(e.target.value)}
                          placeholder={t("settings.catalog.sizeCharts.rowMeasures")}
                          width="md"
                        />
                        <SettingsButton size="sm" variant="secondary" onClick={() => addRow(chart)} disabled={!rowSize.trim()}>
                          {t("settings.catalog.sizeCharts.addRow")}
                        </SettingsButton>
                      </div>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}

          <form onSubmit={add} className="mt-3 flex flex-wrap items-end gap-2">
            <Field label={t("settings.catalog.sizeCharts.nameLabel")} htmlFor="size-chart-name">
              <SettingsTextInput
                id="size-chart-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                width="sm"
              />
            </Field>
            <Field label={t("settings.catalog.sizeCharts.systemLabel")} htmlFor="size-chart-system">
              <SettingsSelect
                value={system}
                onValueChange={setSystem}
                options={SYSTEMS}
                width="sm"
                ariaLabel={t("settings.catalog.sizeCharts.systemLabel")}
              />
            </Field>
            <SettingsButton type="submit" disabled={!name.trim()}>
              <Plus className="h-4 w-4" /> {t("settings.catalog.sizeCharts.addButton")}
            </SettingsButton>
          </form>
        </div>
      )}
    </SettingCard>
  );
}
