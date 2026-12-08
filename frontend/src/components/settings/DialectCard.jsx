import React from "react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { activeTenantId } from "@/lib/activeTenant";
import { useAuth } from "@/lib/AuthContext";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useSaveFeedback } from "@/components/settings/redesign/SettingsSaveFeedback";
import { AUTO, dialectBody, dialectOptions, selectionFrom, sourceKey } from "@/pages/settings/dialectSetting";

/** How the assistant talks to the owner: the dialect setting (settings v2).
 *
 * Tenant-wide, not per-agent — it lives on the agent page as its own
 * section (moved from the /settings/ai console, its only home before, so
 * the same value never has two editors). Instant save like the rest of
 * the page: picking a dialect saves it and confirms with the pill.
 * "Automatic" is sent as an explicit null (clear my choice), and the card
 * shows what the SERVER says is in use, not just the pick. */
export default function DialectCard() {
  const t = useT();
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  const { notifySaved, notifySaveError } = useSaveFeedback();
  const [info, setInfo] = React.useState(null);
  const [choice, setChoice] = React.useState(AUTO);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    if (!tenantId) return undefined;
    let alive = true;
    api(`/tenants/${tenantId}/dialect`)
      .then((loaded) => {
        if (!alive) return;
        setInfo(loaded);
        setChoice(selectionFrom(loaded));
      })
      .catch((failure) => {
        if (alive) setError(failure?.message || t("dialect.loadFailed"));
      });
    return () => {
      alive = false;
    };
  }, [tenantId, t]);

  async function pick(next) {
    setChoice(next);
    if (!tenantId || !info) return;
    setSaving(true);
    setError("");
    try {
      const saved = await api(`/tenants/${tenantId}/dialect`, {
        method: "PUT",
        body: dialectBody(next, info.choices),
      });
      setInfo(saved);
      setChoice(selectionFrom(saved));
      notifySaved();
    } catch (failure) {
      setChoice(selectionFrom(info));
      setError(failure?.message || t("dialect.saveFailed"));
      notifySaveError(failure?.message || t("dialect.saveFailed"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      id="agent-dialect"
      data-testid="agent-dialect"
      className="scroll-mt-24 rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5"
    >
      <h2 className="text-[15px] font-semibold">{t("dialect.title")}</h2>
      <p className="mt-0.5 text-[12.5px] leading-6 text-muted-foreground">{t("dialect.desc")}</p>
      <div className="mt-3 grid gap-1.5 sm:grid-cols-[190px_minmax(0,1fr)] sm:gap-4">
        <div className="min-w-0">
          <span className="block text-[13px] font-medium">{t("dialect.label")}</span>
          {info && (
            <span className="mt-0.5 block text-[12px] text-muted-foreground">
              {`${t("dialect.using")}: ${t(`dialect.name.${info.effective}`)} (${t(sourceKey(info))})`}
            </span>
          )}
        </div>
        <div className="flex min-w-0 items-center gap-3">
          <Select value={choice} onValueChange={pick} disabled={!info || saving}>
            <SelectTrigger className="w-[220px] max-w-full" data-testid="dialect-select">
              <SelectValue>
                {choice === AUTO ? t("dialect.auto") : t(`dialect.name.${choice}`)}
              </SelectValue>
            </SelectTrigger>
            <SelectContent>
              {dialectOptions(info).map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.value === AUTO ? t("dialect.auto") : t(`dialect.name.${option.value}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {saving ? (
            <span role="status" className="text-[12px] text-muted-foreground">
              {t("agentSettings.saving")}
            </span>
          ) : null}
        </div>
      </div>
      {error && (
        <p role="alert" data-testid="dialect-message" className="mt-3 rounded-lg bg-destructive/10 px-3 py-2 text-[12px] text-destructive">
          {error}
        </p>
      )}
    </section>
  );
}
