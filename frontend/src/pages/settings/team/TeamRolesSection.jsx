import React from "react";
import { Loader2, Save, ShieldAlert } from "lucide-react";
import { useT, useI18n } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell, { SettingCard, SettingRow } from "@/components/settings/SettingsShell";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { useSettings } from "@/components/settings/useSettings";
import { SettingField } from "@/components/settings/SettingField";
import { SettingsButton, SettingsNotice } from "@/components/settings/ui";

/** The roles that exist, and the permissions each one actually carries.
 *
 * Read-only, and deliberately so: the four roles are seeded by the platform and the
 * guards in the API are written against their codes. A page that could rewrite a
 * role's permission set would let a workspace grant an action the server does not
 * expect to exist, which is the one kind of "flexible" that breaks a product.
 *
 * The four `team.*` policies below the list are the one thing on this page that IS
 * editable — they are the registry home for `team/default_role`,
 * `team/require_2fa`, `team/session_timeout_minutes` and
 * `team/allow_member_invites`, so this page is their single editor (Phase 2: the
 * TeamPolicyCard that used to edit the same four keys from the invitations page
 * is gone). The fields come from the same registry hook the Center pages use,
 * so validation, approval and the read-only gate behave the same here.
 */
export default function TeamRolesSection() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [matrix, setMatrix] = React.useState(null);
  const [error, setError] = React.useState("");

  // The team policies: this page is their registry home (team/roles), so the
  // four keys are edited here and nowhere else.
  const policies = useSettings({ section: "team", page: "roles" });
  const { canWrite } = useSettingsAccess();
  const mayWrite = canWrite !== false;
  const policyDefs = (policies.defs || []).filter((def) => def.key.startsWith("team."));

  React.useEffect(() => {
    let alive = true;
    api("/roles/matrix")
      .then((data) => {
        if (alive) setMatrix(data);
      })
      .catch((failure) => {
        if (alive) setError(failure?.message || "failed");
      });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <SettingsShell title={t("team.roles.title")} desc={t("team.roles.desc")}>
      {error && (
        <SettingsNotice tone="error">{t("team.loadFailed")}</SettingsNotice>
      )}
      {!matrix && !error && (
        <p className="inline-flex items-center gap-2 text-[12.5px] text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" />
          {t("team.loading")}
        </p>
      )}
      {matrix && (
        <SettingCard title={t("team.roles.list")} desc={t("team.roles.list.desc")}>
          {matrix.roles.map((role, index) => (
            <SettingRow
              key={role.code}
              label={t(`members.role.${role.code}`)}
              desc={t(`members.role.desc.${role.code}`, {
                _fallback: role.description || role.code,
              })}
              last={index === matrix.roles.length - 1}
            >
              <span className="text-[12px] font-medium tabular-nums text-muted-foreground">
                {t("team.roles.count", { count: role.permissions.length })}
              </span>
            </SettingRow>
          ))}
        </SettingCard>
      )}
      <SettingsNotice tone="info" className="mt-4">
        <span className="flex items-start gap-2">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{t("team.roles.readOnly")}</span>
        </span>
      </SettingsNotice>

      {policyDefs.length > 0 && (
        <SettingCard
          title={t("team.policies.title")}
          desc={t("team.policies.desc")}
        >
          {policyDefs.map((def) => (
            <SettingField
              key={def.key}
              defn={def}
              value={policies.values[def.key]}
              onChange={policies.setValue}
              isAr={isAr}
              source={policies.sources?.[def.key]}
            />
          ))}
          {policies.error && (
            <SettingsNotice tone="error" className="mt-3">{policies.error}</SettingsNotice>
          )}
          {policies.notice && (
            <SettingsNotice tone="success" className="mt-3">{t("team.policies.saved")}</SettingsNotice>
          )}
          {mayWrite && policies.dirty && (
            <div className="mt-4 flex justify-end gap-2">
              <SettingsButton type="button" variant="secondary" size="sm" onClick={policies.reset} disabled={policies.saving}>
                {t("settings.saveBar.reset")}
              </SettingsButton>
              <SettingsButton type="button" size="sm" onClick={policies.save} disabled={policies.saving} data-testid="team-policies-save">
                <Save className="h-3.5 w-3.5" />
                {policies.saving ? "…" : t("settings.saveBar.save")}
              </SettingsButton>
            </div>
          )}
        </SettingCard>
      )}
    </SettingsShell>
  );
}
