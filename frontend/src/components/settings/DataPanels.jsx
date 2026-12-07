/** Section 17's surfaces: what the shop holds, how long it keeps it, and what it was asked to do.
 *
 * Three shapes, all read-only over a module that already owns the record —
 * except retention, which is also the DOOR for the choice:
 * - RetentionPanel : the structured position (GET /analytics/retention) — every
 *   policy with its choice, the shared gate in human words, and the
 *   choose/pause control that PUTs the policy. It is NOT a flat label/value
 *   list: the position answers {policies, gate, blocked_reason,
 *   unblock_requires}, and a scalar renderer shows exactly one pair of it
 *   ("Blocked Reason: policy_not_chosen_for_every_tenant") and none of the
 *   policies — which is the defect this page had on production.
 * - GenericListPanel: a list whose row shape may grow (imports, consents, data requests), rendered
 *   generically so a new field never becomes an em dash on the page.
 * - StaticNotePanel: a page whose engine does not exist yet, saying so plainly instead of showing
 *   an empty editor that would write nothing.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { SettingsButton, SettingsNotice, SettingsTextInput } from "@/components/settings/ui";

function useJson(path) {
  const [state, setState] = React.useState({ loading: true, data: null, error: "" });
  React.useEffect(() => {
    let alive = true;
    api(path)
      .then((data) => alive && setState({ loading: false, data, error: "" }))
      .catch((e) => alive && setState({ loading: false, data: null, error: e?.message || "" }));
    return () => {
      alive = false;
    };
  }, [path]);
  return state;
}

const SKIP = new Set(["id", "created_by_id", "updated_date"]);

/** The fields of one row that are worth reading on a screen, humanised. */
export function rowPairs(row, limit = 4) {
  if (!row || typeof row !== "object") return [];
  return Object.entries(row)
    .filter(([k, v]) => !SKIP.has(k) && (v === null || ["string", "number", "boolean"].includes(typeof v)))
    .slice(0, limit)
    .map(([k, v]) => [
      String(k).replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      v === null || v === "" ? "—" : typeof v === "boolean" ? (v ? "✓" : "✗") : String(v),
    ]);
}

function Frame({ titleKey, descKey, footerKey, state, empty, children }) {
  const t = useT();
  return (
    <SettingCard title={t(titleKey)} desc={t(descKey)}>
      {state.loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.data.loading")}
        </div>
      ) : state.error ? (
        <p role="alert" className="text-[13px] text-destructive">
          {t("settings.data.loadError")}
        </p>
      ) : empty ? (
        <p className="text-[13px] text-muted-foreground">{t(empty)}</p>
      ) : (
        children
      )}
      {footerKey ? <p className="mt-3 text-[12px] text-muted-foreground">{t(footerKey)}</p> : null}
    </SettingCard>
  );
}

function humanise(key) {
  return String(key)
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/** A retention gate reason in the screen's language, or the reason itself when
 * the screen does not know it yet — an invented description would mislead the
 * person who pays, so an unknown reason stays visible as its code. */
function gateReasonText(reason, t) {
  if (!reason) return "";
  return t(`settings.data.retention.reason.${reason}`, "") || reason;
}

/** Retention: the position as structured data, plus the choice that unblocks it.
 *
 * GET /analytics/retention answers {policies, gate, blocked_reason,
 * unblock_requires}. The gate is REAL — a shared month drops only when every
 * active tenant chose — so a blocked gate is explained in human words, never
 * printed as its code, and each store carries the control that answers the
 * question: a horizon in days plus Activate (PUT status "active") or Pause
 * (the same horizon, status "paused"). The PUT route is the door
 * retention.py documents; after a save the position is re-read so the caller
 * sees immediately whether the month is now droppable or still pinned by
 * someone else's silence.
 */
export function RetentionPanel({ titleKey, descKey, footerKey, emptyKey }) {
  const t = useT();
  const [state, setState] = React.useState({ loading: true, data: null, error: "" });
  const [days, setDays] = React.useState({});
  const [saving, setSaving] = React.useState({});
  const [notice, setNotice] = React.useState("");
  const [saveError, setSaveError] = React.useState("");

  const load = React.useCallback(() => {
    api("/analytics/retention")
      .then((data) => setState({ loading: false, data, error: "" }))
      .catch((e) => setState({ loading: false, data: null, error: e?.message || "" }));
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  const data = state.data;
  const policies = Array.isArray(data?.policies) ? data.policies : [];

  async function save(policy, status) {
    const raw = days[policy.data_class] ?? policy.retention_days ?? policy.offered_default_days;
    const horizon = Number(raw);
    if (!Number.isFinite(horizon) || horizon < 1 || horizon > 3650) {
      setSaveError(t("settings.data.retention.saveError"));
      return;
    }
    setSaveError("");
    setNotice("");
    setSaving((s) => ({ ...s, [policy.data_class]: true }));
    try {
      await api(`/analytics/retention/policies/${policy.data_class}`, {
        method: "PUT",
        body: { retention_days: horizon, status },
      });
      setNotice(t("settings.data.retention.saved"));
      load();
    } catch {
      setSaveError(t("settings.data.retention.saveError"));
    } finally {
      setSaving((s) => ({ ...s, [policy.data_class]: false }));
    }
  }

  return (
    <Frame
      titleKey={titleKey}
      descKey={descKey}
      footerKey={footerKey}
      state={state}
      empty={policies.length === 0 ? emptyKey : null}
    >
      {data?.blocked_reason ? (
        <SettingsNotice tone="warning" className="mb-3">
          <p>{gateReasonText(data.blocked_reason, t)}</p>
          <p>{t("settings.data.retention.chooseBelow")}</p>
        </SettingsNotice>
      ) : (
        <p className="mb-3 text-[13px] text-muted-foreground">
          {t("settings.data.retention.gateOpen")}
        </p>
      )}
      {notice ? (
        <SettingsNotice tone="success" className="mb-3">
          {notice}
        </SettingsNotice>
      ) : null}
      {saveError ? (
        <SettingsNotice tone="error" className="mb-3">
          {saveError}
        </SettingsNotice>
      ) : null}
      <ul className="divide-y divide-border">
        {policies.map((policy) => {
          const name = humanise(policy.data_class);
          const status = policy.chosen
            ? t("settings.data.retention.chosen")
            : policy.status === "paused"
              ? t("settings.data.retention.paused")
              : t("settings.data.retention.notChosen");
          const value =
            days[policy.data_class] ?? policy.retention_days ?? policy.offered_default_days ?? "";
          return (
            <li key={policy.data_class} className="py-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13px] font-medium">{name}</span>
                <span className="text-[12px] text-muted-foreground">{status}</span>
              </div>
              {policy.row_gate_reason &&
              policy.row_gate_reason !== "ok" &&
              // The banner above already says this sentence when the row's
              // reason is the shared gate's: one card must not print the
              // same line twice.
              policy.row_gate_reason !== data.blocked_reason ? (
                <p className="mt-1 text-[12px] text-muted-foreground">
                  {gateReasonText(policy.row_gate_reason, t)}
                </p>
              ) : null}
              {policy.offered_default_days ? (
                <p className="mt-1 text-[12px] text-muted-foreground">
                  {t("settings.data.retention.offeredDefault", { days: policy.offered_default_days })}
                </p>
              ) : null}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <label
                  htmlFor={`retention-days-${policy.data_class}`}
                  className="text-[12px] text-muted-foreground"
                >
                  {t("settings.data.retention.daysLabel", { store: name })}
                </label>
                <SettingsTextInput
                  id={`retention-days-${policy.data_class}`}
                  width="sm"
                  type="number"
                  min={1}
                  max={3650}
                  inputMode="numeric"
                  value={value}
                  onChange={(e) =>
                    setDays((d) => ({ ...d, [policy.data_class]: e.target.value }))
                  }
                />
                <SettingsButton
                  size="sm"
                  disabled={Boolean(saving[policy.data_class])}
                  onClick={() => save(policy, "active")}
                >
                  {t("settings.data.retention.activate")}
                </SettingsButton>
                {policy.chosen ? (
                  <SettingsButton
                    size="sm"
                    variant="secondary"
                    disabled={Boolean(saving[policy.data_class])}
                    onClick={() => save(policy, "paused")}
                  >
                    {t("settings.data.retention.pause")}
                  </SettingsButton>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </Frame>
  );
}

export function GenericListPanel({ endpoint, titleKey, descKey, footerKey, emptyKey }) {
  const state = useJson(endpoint);
  const raw = state.data;
  const rows = Array.isArray(raw) ? raw : (raw?.items ?? []);
  return (
    <Frame
      titleKey={titleKey}
      descKey={descKey}
      footerKey={footerKey}
      state={state}
      empty={rows.length === 0 ? emptyKey : null}
    >
      <ul className="divide-y divide-border">
        {rows.map((row, i) => (
          <li key={row.id || i} className="flex flex-wrap gap-x-4 gap-y-1 py-2 text-[12px]">
            {rowPairs(row).map(([label, value]) => (
              <span key={label} className="text-muted-foreground">
                {label}: <span className="text-foreground">{value}</span>
              </span>
            ))}
          </li>
        ))}
      </ul>
    </Frame>
  );
}

/** A page whose engine does not exist yet. It says what is missing and why it is not a switch. */
export function StaticNotePanel({ titleKey, descKey, bodyKey }) {
  const t = useT();
  return (
    <SettingCard title={t(titleKey)} desc={t(descKey)}>
      <p className="text-[13px] text-muted-foreground">{t(bodyKey)}</p>
    </SettingCard>
  );
}
