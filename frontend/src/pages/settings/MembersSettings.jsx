import React from "react";
import { UserPlus, Copy, X } from "lucide-react";
import { useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import { activeTenantId } from "@/lib/activeTenant";
import SettingsShell, { SettingCard } from "@/components/settings/SettingsShell";
import { SettingsButton, SettingsNotice, SettingsTextInput, Field } from "@/components/settings/ui";
import { Badge } from "@/components/dashboard/ui";
import { TABLE_SCROLL_MAX_HEIGHT_PX, TableFillerRows } from "@/lib/tableDensity";

const ROLE_TONE = { owner: "primary", manager: "warning", staff: "muted", cashier: "muted" };

const initials = (member) =>
  (member?.full_name || member?.email || "?")
    .split(/[\s@._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();

export default function MembersSettings({ view = "all" }) {
  const t = useT();
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  // Two entry points, one implementation: the Team section shows the roster on its
  // "members" page and the invite form on its "invitations" page, and /settings/members
  // keeps showing both exactly as it did before the split.
  const showMembers = view === "all" || view === "members";
  const showInvitations = view === "all" || view === "invitations";
  // Who is in the workspace comes from GET /users (the same roster the cashier's grant picker
  // reads); what is still on its way comes from /invitations. The page shows both because
  // "who has access" is one question, and it used to answer half of it while claiming the API
  // could not answer the other half at all.
  const [members, setMembers] = React.useState(null);
  const [invitations, setInvitations] = React.useState(null);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [revoking, setRevoking] = React.useState("");
  const [formOpen, setFormOpen] = React.useState(false);
  const [email, setEmail] = React.useState("");
  // The form's default is the product default (team.default_role's registry
  // default): a new member is a cashier unless the inviter picks otherwise.
  const [roleCode, setRoleCode] = React.useState("cashier");
  const [error, setError] = React.useState("");
  const [createdInvite, setCreatedInvite] = React.useState(null);
  const [busyMember, setBusyMember] = React.useState("");

  const load = React.useCallback(async () => {
    // The roster and the invites are independent reads: one failing must not
    // wipe the other — a failed roster fetch used to clear a just-created
    // invitation from the table until a reload.
    const [rosterRes, invitesRes] = await Promise.allSettled([
      api("/users"),
      api("/invitations"),
    ]);
    if (rosterRes.status === "fulfilled") {
      setMembers(Array.isArray(rosterRes.value) ? rosterRes.value : []);
    }
    if (invitesRes.status === "fulfilled") {
      setInvitations(Array.isArray(invitesRes.value) ? invitesRes.value : []);
    }
    const failure = [rosterRes, invitesRes].find((res) => res.status === "rejected");
    if (failure) {
      setError(failure.reason?.message || t("members.loadFailed"));
    } else {
      setError("");
    }
    setLoading(false);
  }, [t]);

  React.useEffect(() => { void load(); }, [load]);

  async function invite(event) {
    event.preventDefault();
    if (!tenantId) {
      setError(t("members.noWorkspace"));
      return;
    }
    setSaving(true);
    setError("");
    try {
      const invitation = await api(`/tenants/${tenantId}/invitations`, {
        method: "POST",
        body: { email: email.trim(), role_code: roleCode },
      });
      const inviteUrl = `${window.location.origin}/accept-invitation#token=${encodeURIComponent(invitation.token)}`;
      setCreatedInvite({ email: invitation.email, inviteUrl });
      // Show the row at once, from the create response itself: the refetch
      // below reconciles with the server, but the table must not wait on it
      // (round-2 UX: the row only appeared after a manual reload).
      setInvitations((prev) => {
        const row = {
          id: invitation.id,
          email: invitation.email,
          role_code: invitation.role_code,
          status: invitation.status,
        };
        const list = Array.isArray(prev) ? prev : [];
        return list.some((item) => item.id === row.id) ? list : [row, ...list];
      });
      setEmail("");
      setRoleCode("cashier");
      setFormOpen(false);
      await load();
    } catch (err) {
      setError(err?.message || t("members.inviteFailed"));
    } finally {
      setSaving(false);
    }
  }

  async function changeRole(member, nextRole) {
    if (!tenantId || busyMember) return;
    setBusyMember(member.id);
    setError("");
    try {
      await api(`/tenants/${tenantId}/members/${member.id}`, {
        method: "PUT",
        body: { role_code: nextRole },
      });
      await load();
    } catch (err) {
      setError(err?.message || t("members.roleFailed"));
    } finally {
      setBusyMember("");
    }
  }

  async function removeMember(member) {
    if (!tenantId || busyMember) return;
    const confirmed = window.confirm(
      t("members.removeConfirm", { name: member.full_name || member.email }),
    );
    if (!confirmed) return;
    setBusyMember(member.id);
    setError("");
    try {
      await api(`/tenants/${tenantId}/members/${member.id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      setError(err?.message || t("members.removeFailed"));
    } finally {
      setBusyMember("");
    }
  }

  async function revoke(invitation) {
    const confirmed = window.confirm(t("members.revokeConfirm", { email: invitation.email }));
    if (!confirmed) return;
    setRevoking(invitation.id);
    setError("");
    try {
      await api(`/invitations/${invitation.id}`, { method: "DELETE" });
      await load();
    } catch (err) {
      setError(err?.message || t("members.revokeFailed"));
    } finally {
      setRevoking("");
    }
  }

  async function copyInvite() {
    try {
      await navigator.clipboard.writeText(createdInvite.inviteUrl);
    } catch {
      setError(t("members.copyFailed"));
    }
  }

  const rows = members || [];
  const pendingInvitations = (invitations || []).filter((item) => item.status === "pending");

  return (
    <SettingsShell
      title={t("settings.members")}
      subtitle={t("settings.members.desc")}
      actions={
        showInvitations ? (
          <SettingsButton type="button" size="sm" onClick={() => { setCreatedInvite(null); setFormOpen((open) => !open); }} data-testid="members-invite">
            <UserPlus className="h-4 w-4" /> {t("members.invite")}
          </SettingsButton>
        ) : null
      }
    >
      {error && <SettingsNotice tone="error" className="mb-3">{error}</SettingsNotice>}

      {showInvitations && createdInvite && (
        <div className="mb-4 border-b border-border pb-4">
          <div className="text-[13px] font-semibold">{t("members.inviteCreated", { email: createdInvite.email })}</div>
          <p className="mt-1 text-[12px] text-muted-foreground">{t("members.inviteCreated.desc")}</p>
          <div className="mt-3 flex flex-col sm:flex-row gap-2">
            <SettingsTextInput aria-label={t("members.inviteLink")} readOnly value={createdInvite.inviteUrl} width="full" className="min-w-0 flex-1" />
            <SettingsButton type="button" variant="secondary" size="sm" onClick={copyInvite} className="shrink-0"><Copy className="me-1.5 h-4 w-4" />{t("members.copyLink")}</SettingsButton>
            <SettingsButton type="button" variant="ghost" size="sm" aria-label={t("members.dismissLink")} onClick={() => setCreatedInvite(null)}><X className="h-4 w-4" /></SettingsButton>
          </div>
        </div>
      )}

      {showInvitations && formOpen && (
        <SettingCard title={t("members.inviteTitle")} className="mb-4">
          <form onSubmit={invite} className="grid gap-3 py-2 sm:grid-cols-[1fr_180px_auto] sm:items-end">
            <Field label={t("members.emailAddress")}>
              <SettingsTextInput type="email" required value={email} onChange={(event) => setEmail(event.target.value)} autoComplete="email" width="full" />
            </Field>
            <Field label={t("members.role")}>
              <select value={roleCode} onChange={(event) => setRoleCode(event.target.value)} className="h-9 rounded-[var(--st-radius-control,8px)] border border-[var(--st-border-strong)] bg-[var(--st-surface)] px-3 text-[13px] text-[var(--st-text)]">
                <option value="cashier">{t("members.role.cashier")}</option>
                <option value="staff">{t("members.role.staff")}</option>
                <option value="manager">{t("members.role.manager")}</option>
              </select>
            </Field>
            <SettingsButton type="submit" size="sm" disabled={saving || !tenantId}>{saving ? "…" : t("members.invite")}</SettingsButton>
          </form>
          {!tenantId && <p className="text-[11.5px] text-destructive">{t("members.noWorkspaceInvite")}</p>}
        </SettingCard>
      )}

      {showMembers && (
      <SettingCard title={t("members.whoHasAccess")} desc={t("members.whoHasAccess.desc")}>
        <div className="overflow-auto scroll-slim" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
          <table className="w-full text-start" data-testid="members-table">
            <thead className="sticky top-0 z-10 bg-[var(--st-surface)]">
              <tr className="text-[11px] uppercase tracking-wide text-muted-foreground border-b border-border">
                <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-medium">م</th>
                <th className="h-8 px-2.5 py-0 font-medium">{t("members.name")}</th>
                <th className="h-8 px-2.5 py-0 font-medium hidden sm:table-cell">{t("members.role")}</th>
                <th className="h-8 px-2.5 py-0 font-medium">{t("members.status")}</th>
                <th className="h-8 px-2.5 py-0 w-8"></th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan="5" className="h-[34px] px-2.5 py-0 text-center text-[12.5px] text-muted-foreground">{t("members.loading")}</td></tr>
              ) : members == null ? (
                <tr><td colSpan="5" className="h-[34px] px-2.5 py-0 text-center text-[12.5px] text-muted-foreground">
                  <span>{t("members.loadErrorLine")}</span>
                  <SettingsButton type="button" variant="secondary" size="sm" onClick={() => void load()} className="ml-3">{t("common.retry", "Retry")}</SettingsButton>
                </td></tr>
              ) : (
                <>
                  {rows.map((member, index) => {
                    const isMe = member.id === user?.id;
                    return (
                      <tr key={member.id} className="border-b border-border" data-testid="member-row">
                        <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                        <td className="h-[34px] px-2.5 py-0">
                          <div className="flex items-center gap-2.5 min-w-0">
                            <span className="h-6 w-6 shrink-0 rounded-full bg-accent/15 text-accent grid place-items-center text-[10.5px] font-semibold">{initials(member)}</span>
                            <div className="min-w-0">
                              <div className="text-[13px] font-medium truncate">
                                {member.full_name || member.email}
                                {isMe && <span className="ms-2 text-[11px] font-normal text-muted-foreground">{t("members.you")}</span>}
                              </div>
                              <div className="text-[11.5px] text-muted-foreground truncate">{member.email}</div>
                            </div>
                          </div>
                        </td>
                        <td className="h-[34px] px-2.5 py-0 hidden sm:table-cell">
                          {member.role_code === "owner" || isMe ? (
                            <Badge tone={ROLE_TONE[member.role_code] || "muted"}>{member.role_code ? t(`members.role.${member.role_code}`) : "—"}</Badge>
                          ) : (
                            <select
                              aria-label={t("members.roleFor", { name: member.full_name || member.email })}
                              value={member.role_code || "staff"}
                              disabled={busyMember === member.id}
                              onChange={(event) => changeRole(member, event.target.value)}
                              className="h-8 rounded-[var(--st-radius-control,8px)] border border-[var(--st-border-strong)] bg-[var(--st-surface)] px-2 text-[12.5px] text-[var(--st-text)] disabled:opacity-50"
                              data-testid="member-role"
                            >
                              <option value="manager">{t("members.role.manager")}</option>
                              <option value="staff">{t("members.role.staff")}</option>
                              <option value="cashier">{t("members.role.cashier")}</option>
                            </select>
                          )}
                        </td>
                        <td className="h-[34px] px-2.5 py-0"><span className="text-[12.5px] text-muted-foreground">{t("members.active")}</span></td>
                        <td className="h-[34px] px-2.5 py-0 text-end">
                          {member.role_code !== "owner" && !isMe && (
                            <button
                              type="button"
                              aria-label={t("members.removeLabel", { name: member.full_name || member.email })}
                              disabled={busyMember === member.id}
                              onClick={() => removeMember(member)}
                              className="h-7 w-7 grid place-items-center rounded-lg hover:bg-[var(--st-surface-muted)] text-[var(--st-text-muted)] disabled:opacity-50"
                              data-testid="member-remove"
                            >
                              <X className="h-4 w-4" />
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {showInvitations ? null : pendingInvitations.map((invitation, index) => (
                    <tr key={invitation.id} className="border-b border-border" data-testid="invitation-row">
                      <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{rows.length + index + 1}</td>
                      <td className="h-[34px] px-2.5 py-0">
                        <div className="text-[13px] font-medium truncate">{invitation.email}</div>
                        <div className="text-[11.5px] text-muted-foreground">{t("members.invitedNotJoined")}</div>
                      </td>
                      <td className="h-[34px] px-2.5 py-0 hidden sm:table-cell"><Badge tone={ROLE_TONE[invitation.role_code] || "muted"}>{invitation.role_code ? t(`members.role.${invitation.role_code}`) : "—"}</Badge></td>
                      <td className="h-[34px] px-2.5 py-0"><Badge tone="warning">{t("members.pending")}</Badge></td>
                      <td className="h-[34px] px-2.5 py-0 text-end">
                        <button type="button" aria-label={t("members.revokeLabel", { email: invitation.email })} disabled={revoking === invitation.id} onClick={() => revoke(invitation)} className="h-7 w-7 grid place-items-center rounded-lg hover:bg-[var(--st-surface-muted)] text-[var(--st-text-muted)] disabled:opacity-50">
                          <X className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                  {rows.length === 0 && pendingInvitations.length === 0 && (
                    <tr><td colSpan="5" className="h-[34px] px-2.5 py-0 text-center text-[12.5px] text-muted-foreground">{t("members.empty")}</td></tr>
                  )}
                </>
              )}
              <TableFillerRows
                rowCount={
                  loading || members == null
                    ? 1
                    : rows.length +
                      (showInvitations ? 0 : pendingInvitations.length) +
                      (rows.length === 0 && pendingInvitations.length === 0 ? 1 : 0)
                }
                columns={4}
                columnClassNames={[undefined, "hidden h-[34px] px-2.5 py-0 text-center text-[13px] sm:table-cell", undefined, undefined]}
              />
            </tbody>
          </table>
        </div>
      </SettingCard>
      )}

      {showInvitations && (
        <SettingCard title={t("team.invitations.pending")} desc={t("team.invitations.pending.desc")}>
          <div className="overflow-auto scroll-slim" style={{ maxHeight: TABLE_SCROLL_MAX_HEIGHT_PX }}>
            <table className="w-full text-start" data-testid="invitations-table">
              <thead className="sticky top-0 z-10 bg-[var(--st-surface)]">
                <tr className="text-[11px] uppercase tracking-wide text-muted-foreground border-b border-border">
                  <th scope="col" className="num h-8 w-10 px-2.5 py-0 text-center font-medium">م</th>
                  <th className="h-8 px-2.5 py-0 font-medium">{t("members.name")}</th>
                  <th className="h-8 px-2.5 py-0 font-medium hidden sm:table-cell">{t("members.role")}</th>
                  <th className="h-8 px-2.5 py-0 font-medium">{t("members.status")}</th>
                  <th className="h-8 px-2.5 py-0 w-8"></th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan="5" className="h-[34px] px-2.5 py-0 text-center text-[12.5px] text-muted-foreground">{t("team.loading")}</td></tr>
                ) : (invitations || []).length === 0 ? (
                  <tr><td colSpan="5" className="h-[34px] px-2.5 py-0 text-center text-[12.5px] text-muted-foreground">{t("team.invitations.none")}</td></tr>
                ) : (
                  (invitations || []).map((invitation, index) => (
                    <tr key={invitation.id} className="border-b border-border" data-testid="invitation-row">
                      <td className="num h-[34px] px-2.5 py-0 text-center text-xs text-muted-foreground">{index + 1}</td>
                      <td className="h-[34px] px-2.5 py-0 text-[13px] font-medium truncate">{invitation.email}</td>
                      <td className="h-[34px] px-2.5 py-0 hidden sm:table-cell"><Badge tone={ROLE_TONE[invitation.role_code] || "muted"}>{invitation.role_code ? t(`members.role.${invitation.role_code}`) : "—"}</Badge></td>
                      <td className="h-[34px] px-2.5 py-0"><Badge tone={invitation.status === "pending" ? "warning" : "muted"}>{t(`team.invitation.status.${invitation.status}`)}</Badge></td>
                      <td className="h-[34px] px-2.5 py-0 text-end">
                        {invitation.status === "pending" && (
                          <button type="button" aria-label={t("members.revokeLabel", { email: invitation.email })} disabled={revoking === invitation.id} onClick={() => revoke(invitation)} className="h-7 w-7 grid place-items-center rounded-lg hover:bg-[var(--st-surface-muted)] text-[var(--st-text-muted)] disabled:opacity-50">
                            <X className="h-4 w-4" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
                <TableFillerRows
                  rowCount={loading || (invitations || []).length === 0 ? 1 : (invitations || []).length}
                  columns={4}
                  columnClassNames={[undefined, "hidden h-[34px] px-2.5 py-0 text-center text-[13px] sm:table-cell", undefined, undefined]}
                />
              </tbody>
            </table>
          </div>
        </SettingCard>
      )}
    </SettingsShell>
  );
}
