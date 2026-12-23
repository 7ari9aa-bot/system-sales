import React from "react";
import { AlertTriangle, Loader2, ShieldAlert } from "lucide-react";
import { useT } from "@/lib/i18n";
import { SettingCard } from "@/components/settings/SettingsShell";
import { SettingsButton, SettingsNotice, SettingsTextInput, SettingsTextarea, Field } from "@/components/settings/ui";
import { StatusBadge } from "@/components/ds";
import "@/components/ds/ds.css";

/** Closing the account, and the handover that has to happen before it.

 * Three states, all decided by the server: a request is open (show it, allow
 * withdrawing it), the person owns a shop alone (say WHICH shop and stop), or
 * nothing is in the way (offer the form). The card never guesses: an unknown
 * state renders the loading line instead of a form that would fail.
 */
export default function AccountClosureCard({ state, busy, error, notice, onOpen, onCancel, embedded = false }) {
  const t = useT();
  const [mode, setMode] = React.useState("close");
  const [reason, setReason] = React.useState("");
  const [password, setPassword] = React.useState("");

  const request = state?.request || null;
  const blockers = state?.blockers || [];
  const open = request && request.status === "pending";

  function submit(event) {
    event.preventDefault();
    if (busy || !password) return;
    onOpen?.(mode, reason.trim() || null, password);
  }

  // Embedded (settings redesign): the section rail already provides the
  // title + card, so render only the content — a second title card inside
  // read as two split-apart blocks.
  const body = (
      <div className={embedded ? "space-y-3 px-4 py-3" : "space-y-3 pt-1"}>
        {state != null ? (
          <p className="text-[12.5px] text-muted-foreground">
            {t("account.closure.memberships", { count: state.memberships ?? 0 })}
          </p>
        ) : null}

        {error && (
          <SettingsNotice tone="error">{error}</SettingsNotice>
        )}
        {notice && (
          <SettingsNotice tone="success">{notice}</SettingsNotice>
        )}

        {state == null ? (
          <div className="space-y-2" data-testid="closure-loading" role="status" aria-label={t("account.closure.loading")}>
            {[64, 48].map((w) => <div key={w} aria-hidden="true" className="ds-skeleton" style={{ width: `${w}%` }} />)}
          </div>
        ) : open ? (
          <div className="space-y-2" data-testid="closure-pending">
            <div className="flex items-center gap-2">
              <StatusBadge tone="warning">{t("account.closure.status.pending")}</StatusBadge>
              <span className="text-[12.5px] text-muted-foreground">
                {request.mode === "delete"
                  ? t("account.closure.mode.delete")
                  : t("account.closure.mode.close")}
              </span>
            </div>
            <p className="text-[12.5px] text-muted-foreground">{t("account.closure.pending")}</p>
            {request.created_at && (
              <p className="text-[12px] text-muted-foreground" dir="ltr">
                {t("account.closure.pending.since", {
                  date: String(request.created_at).slice(0, 10),
                })}
              </p>
            )}
            {request.effective_at && (
              <p className="text-[12px] font-medium text-foreground" dir="ltr" data-testid="closure-effective">
                {t("account.closure.pending.when", {
                  date: String(request.effective_at).slice(0, 10),
                })}
              </p>
            )}
            <SettingsButton
              type="button"
              variant="secondary"
              size="sm"
              disabled={busy}
              onClick={() => onCancel?.()}
              data-testid="closure-withdraw"
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              {t("account.closure.withdraw")}
            </SettingsButton>
          </div>
        ) : blockers.length > 0 ? (
          <div className="space-y-2" data-testid="closure-blocked">
            <div className="flex items-start gap-2">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              <div className="min-w-0">
                <div className="text-[13px] font-medium">{t("account.closure.blocked.title")}</div>
                <p className="mt-0.5 text-[12.5px] text-muted-foreground">
                  {t("account.closure.blocked.desc")}
                </p>
              </div>
            </div>
            <ul className="list-inside list-disc ps-1 text-start text-[12.5px] text-foreground">
              {blockers.map((blocker) => (
                <li key={blocker.tenant_id} data-testid="closure-blocker">
                  {blocker.tenant_name}
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-3" data-testid="closure-form">
            <fieldset className="space-y-2">
              <legend className="text-[12.5px] font-medium">{t("account.closure.mode")}</legend>
              {[
                { value: "close", label: t("account.closure.mode.close"), impact: t("account.closure.impact.close") },
                { value: "delete", label: t("account.closure.mode.delete"), impact: t("account.closure.impact.delete") },
              ].map((option) => (
                <label
                  key={option.value}
                  className={`flex min-h-11 cursor-pointer items-start gap-2 rounded-lg border p-3 transition-colors focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[var(--ds-action)] ${
                    mode === option.value ? "border-[var(--ds-action)] bg-[var(--ds-action-soft)]" : "border-[var(--ds-line-strong)] hover:bg-[var(--ds-surface-subtle)]"
                  }`}
                >
                  <input
                    type="radio"
                    name="closure-mode"
                    value={option.value}
                    checked={mode === option.value}
                    onChange={() => setMode(option.value)}
                    className="mt-1"
                  />
                  <span className="min-w-0">
                    <span className="block text-[13px] font-medium">{option.label}</span>
                    <span className="mt-0.5 block text-[12px] text-muted-foreground">{option.impact}</span>
                  </span>
                </label>
              ))}
            </fieldset>

            <Field label={t("account.closure.reason")}>
              <SettingsTextarea
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                maxLength={1000}
                rows={3}
                data-testid="closure-reason"
              />
            </Field>

            <Field label={t("account.closure.password")} hint={t("account.closure.password.desc")}>
              <SettingsTextInput
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                data-testid="closure-password"
                width="full"
              />
            </Field>

            <div className="flex items-start gap-2 text-[12px] text-muted-foreground">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning" />
              <span>{t("account.closure.desc")}</span>
            </div>

            <SettingsButton
              type="submit"
              variant="danger"
              size="sm"
              aria-busy={busy || undefined}
              disabled={busy || !password}
              data-testid="closure-submit"
            >
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              {t("account.closure.submit")}
            </SettingsButton>
          </form>
        )}

        {!open && request && (
          <p className="text-[12px] text-muted-foreground" data-testid="closure-decided">
            {t("account.closure.decided", {
              status: t(`account.closure.status.${request.status}`, request.status),
            })}
          </p>
        )}
      </div>
  );
  if (embedded) return body;
  return (
    <SettingCard title={t("account.closure.title")} desc={t("account.closure.desc")}>
      {body}
    </SettingCard>
  );
}
