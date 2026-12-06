import React from "react";
import { Loader2, Save, ShieldAlert } from "lucide-react";
import { useT, useI18n } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell, { SettingCard, SettingRow } from "@/components/settings/SettingsShell";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { useSettings } from "@/components/settings/useSettings";
import { SettingField } from "@/components/settings/SettingField";
import { Button } from "@/components/ui/button";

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
        <div role="alert" className="rounded-lg bg-destructive/10 px-3 py-2 text-[12px] text-destructive">
          {t("team.loadFailed")}
        </div>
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
      <div className="mt-4 flex items-start gap-2 rounded-lg bg-muted px-3 py-2 text-[11.5px] leading-relaxed">
        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
        <span>{t("team.roles.readOnly")}</span>
      </div>

      {policyDefs.length > 0 && (
        <SettingCard
          title={t("team.policies.title", isAr ? "سياسات الفريق" : "Team policies")}
          desc={t(
            "team.policies.desc",
            isAr
              ? "الدور الافتراضي للعضو الجديد، وإلزام المصادقة الثنائية، ومدة الجلسة، والسماح بالدعوات."
              : "Default role for a new member, required 2FA, session length, and whether invites are allowed.",
          )}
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
            <div role="alert" className="mt-3 rounded-lg bg-destructive/10 px-3 py-2 text-[12px] text-destructive">
              {policies.error}
            </div>
          )}
          {policies.notice && (
            <div role="status" className="mt-3 rounded-lg bg-success/10 px-3 py-2 text-[12px] text-foreground">
              {isAr ? "تم الحفظ" : "Saved"}
            </div>
          )}
          {mayWrite && policies.dirty && (
            <div className="mt-4 flex justify-end gap-2">
              <Button type="button" variant="outline" size="sm" onClick={policies.reset} disabled={policies.saving}>
                {isAr ? "تراجع" : "Reset"}
              </Button>
              <Button type="button" size="sm" onClick={policies.save} disabled={policies.saving} data-testid="team-policies-save">
                <Save className="h-3.5 w-3.5" />
                {policies.saving ? "…" : isAr ? "حفظ" : "Save"}
              </Button>
            </div>
          )}
        </SettingCard>
      )}
    </SettingsShell>
  );
}
