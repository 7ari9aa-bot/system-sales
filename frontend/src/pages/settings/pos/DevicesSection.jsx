import React from "react";
import { Loader2, Plus, ScanLine, Trash2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import {
  Field,
  SettingsButton,
  SettingsNotice,
  SettingsSelect,
  SettingsTextInput,
  SettingsToggle,
} from "@/components/settings/ui";
import { createProfileBody, updateProfileBody } from "../posProfileBody";

/** أجهزة الكاشير والبروفايلات — قسم مستقل بمساره تحت /settings/pos/devices.
 *
 * كان جوّا صفحة إعدادات نقاط البيع (٦١٤ سطر). اتنقل هنا زي ما هو بدون حذف أي سطر،
 * والصفحة الأم بقت غلاف بسيط بيختار القسم من المسار. */

export default function DevicesSection() {
  const t = useT();

  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  const [profiles, setProfiles] = React.useState([]);
  const [registers, setRegisters] = React.useState([]);
  const [warehouses, setWarehouses] = React.useState([]);
  const [customers, setCustomers] = React.useState([]);
  const [members, setMembers] = React.useState([]);

  const [showProfileForm, setShowProfileForm] = React.useState(false);
  const [editing, setEditing] = React.useState(null); // profile id under edit

  const [profileForm, setProfileForm] = React.useState({
    name: "",
    code: "",
    warehouse_id: "",
    default_customer_id: "",
    default_payment_method: "cash",
    allowed_payment_methods: ["cash"],
    require_customer: false,
    max_discount_pct: "",
  });
  const [registerForm, setRegisterForm] = React.useState({
    name: "",
    code: "",
    warehouse_id: "",
    profile_id: "",
  });
  const [grantUser, setGrantUser] = React.useState({});

  const load = React.useCallback(async () => {
    setLoading(true);
    try {
      const [profiles, registers, warehouses, customers, members] = await Promise.all([
        api("/pos/profiles"),
        api("/pos/registers"),
        api("/warehouses?limit=200"),
        api("/customers?limit=100"),
        api("/users"),
      ]);
      const profileRows = Array.isArray(profiles) ? profiles : [];
      // المسموحين لكل بروفايل — بأسمائهم الحقيقية من نفس الـ endpoint.
      const withGrantees = await Promise.all(
        profileRows.map(async (row) => {
          try {
            const grantees = await api(`/pos/profiles/${row.id}/users`);
            return { ...row, _grantees: Array.isArray(grantees) ? grantees : [] };
          } catch {
            return { ...row, _grantees: [] };
          }
        })
      );
      setProfiles(withGrantees);
      setRegisters(Array.isArray(registers) ? registers : []);
      setWarehouses(Array.isArray(warehouses) ? warehouses : []);
      setCustomers(
        Array.isArray(customers)
          ? customers
          : Array.isArray(customers?.items)
            ? customers.items
            : []
      );
      setMembers(Array.isArray(members) ? members : []);
      setError("");
    } catch (e) {
      setError(e?.message || t("posSettings.err.load", "Could not load the cashier settings."));
    } finally {
      setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void load();
  }, [load]);

  function flash(message) {
    setNotice(message);
    setError("");
  }

  // ------------------------------------------------------------- profiles --

  async function createProfile() {
    try {
      await api("/pos/profiles", {
        method: "POST",
        body: createProfileBody(profileForm),
      });
      setShowProfileForm(false);
      setProfileForm({
        name: "",
        code: "",
        warehouse_id: profileForm.warehouse_id,
        default_customer_id: "",
        default_payment_method: "cash",
        allowed_payment_methods: ["cash"],
        require_customer: false,
        max_discount_pct: "",
      });
      await load();
      flash(t("posSettings.created", "Profile created."));
    } catch (e) {
      setError(e?.message || t("posSettings.err.save", "Could not save the profile."));
    }
  }

  async function saveProfile(p) {
    try {
      await api(`/pos/profiles/${p.id}`, {
        method: "PATCH",
        body: updateProfileBody(p),
      });
      setEditing(null);
      await load();
      flash(t("posSettings.saved", "Profile updated."));
    } catch (e) {
      setError(e?.message || t("posSettings.err.save", "Could not save the profile."));
    }
  }

  // ------------------------------------------------------------ registers --

  async function createRegister() {
    try {
      await api("/pos/registers", {
        method: "POST",
        body: {
          name: registerForm.name,
          code: registerForm.code,
          warehouse_id: registerForm.warehouse_id,
          profile_id: registerForm.profile_id || undefined,
        },
      });
      setRegisterForm({ name: "", code: "", warehouse_id: registerForm.warehouse_id, profile_id: "" });
      await load();
      flash(t("posSettings.registerCreated", "Register created."));
    } catch (e) {
      setError(e?.message || t("posSettings.err.register", "Could not create the register."));
    }
  }

  // -------------------------------------------------------------- grantees --

  async function grant(profile) {
    const userId = grantUser[profile.id];
    if (!userId) return;
    try {
      await api(`/pos/profiles/${profile.id}/users`, {
        method: "POST",
        body: { user_id: userId },
      });
      setGrantUser((prev) => ({ ...prev, [profile.id]: "" }));
      await load();
      flash(t("posSettings.granted", "Cashier granted."));
    } catch (e) {
      setError(e?.message || t("posSettings.err.grant", "Could not grant the cashier."));
    }
  }

  async function revoke(profile, userId) {
    try {
      await api(`/pos/profiles/${profile.id}/users/${userId}`, { method: "DELETE" });
      await load();
    } catch (e) {
      setError(e?.message || t("posSettings.err.revoke", "Could not revoke the cashier."));
    }
  }

  const whName = (id) => warehouses.find((w) => w.id === id)?.name || "—";
  const custName = (id) => customers.find((c) => c.id === id)?.name || "—";
  const patchProfile = (id, changes) =>
    setProfiles((prev) => prev.map((row) => (row.id === id ? { ...row, ...changes } : row)));
  const warehouseOptions = warehouses.map((w) => ({ value: w.id, label: w.name }));
  const customerOptions = [
    { value: "", label: t("posSettings.noWalkIn", "No walk-in customer") },
    ...customers.map((c) => ({ value: c.id, label: c.name })),
  ];

  return (
    <>
      {error && <SettingsNotice tone="error">{error}</SettingsNotice>}
      {notice && <SettingsNotice tone="success">{notice}</SettingsNotice>}

      {/* البروفايلات */}
      <SettingCard
        title={t("posSettings.profiles", "Cashier profiles")}
        desc={t("posSettings.profilesDesc", "One profile preconfigures a till: warehouse, walk-in customer, payment methods.")}
      >
        {loading ? (
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        ) : (
          <>
            <div className="space-y-3">
              {profiles.length === 0 && (
                <p className="text-[13px] text-[var(--st-text-muted)]">
                  {t("posSettings.noProfiles", "No profiles yet — create one below.")}
                </p>
              )}
              {profiles.map((p) => {
                const isEditing = editing === p.id;
                return (
                  <div key={p.id} className="space-y-2 border-b border-[var(--st-border)] py-3">
                    {isEditing ? (
                      <div className="space-y-2">
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <Field label={t("posSettings.name", "Name")}>
                            <SettingsTextInput
                              width="full"
                              value={p.name}
                              onChange={(e) => patchProfile(p.id, { name: e.target.value })}
                            />
                          </Field>
                          <Field label={t("posSettings.warehouse", "Warehouse")}>
                            <SettingsSelect
                              width="full"
                              value={p.warehouse_id}
                              onValueChange={(v) => patchProfile(p.id, { warehouse_id: v })}
                              options={warehouseOptions}
                              ariaLabel={t("posSettings.warehouse", "Warehouse")}
                            />
                          </Field>
                          <Field label={t("posSettings.walkIn", "Walk-in")}>
                            <SettingsSelect
                              width="full"
                              value={p.default_customer_id || ""}
                              onValueChange={(v) => patchProfile(p.id, { default_customer_id: v })}
                              options={customerOptions}
                              ariaLabel={t("posSettings.walkIn", "Walk-in")}
                            />
                          </Field>
                          <Field label={t("posSettings.maxDiscount", "Highest discount a cashier may give (%)")}>
                            <SettingsTextInput
                              type="number"
                              min="0"
                              max="100"
                              step="0.01"
                              inputMode="decimal"
                              dir="ltr"
                              width="full"
                              value={p.max_discount_pct ?? ""}
                              placeholder={t("posSettings.maxDiscountNone", "Empty = no limit")}
                              onChange={(e) => patchProfile(p.id, { max_discount_pct: e.target.value })}
                            />
                          </Field>
                          <div className="sm:col-span-2">
                            <SettingsToggle
                              label={t("posSettings.requireCustomer", "A sale needs a customer")}
                              checked={!!p.require_customer}
                              onCheckedChange={(checked) => patchProfile(p.id, { require_customer: checked })}
                            />
                          </div>
                        </div>
                        <div className="flex gap-2">
                          <SettingsButton size="sm" type="button" onClick={() => void saveProfile(p)}>
                            {t("posSettings.save", "Save")}
                          </SettingsButton>
                          <SettingsButton size="sm" variant="secondary" type="button" onClick={() => setEditing(null)}>
                            {t("posSettings.cancel", "Cancel")}
                          </SettingsButton>
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="flex items-center justify-between">
                          <div>
                            <div className="text-[13.5px] font-medium">
                              <bdi>{p.name}</bdi>{" "}
                              <span className="text-muted-foreground" dir="ltr">({p.code})</span>
                            </div>
                            <div className="text-[12px] text-muted-foreground">
                              {t("posSettings.warehouse", "Warehouse")}: {whName(p.warehouse_id)} ·{" "}
                              {t("posSettings.walkIn", "Walk-in")}: {p.default_customer_id ? custName(p.default_customer_id) : t("posSettings.none", "none")} ·{" "}
                              {t("posSettings.maxDiscountShort", "Max discount")}:{" "}
                              {p.max_discount_pct == null ? t("posSettings.none", "None") : `${Number(p.max_discount_pct)}%`}
                              {p.require_customer ? ` · ${t("posSettings.requireCustomerShort", "Customer required")}` : ""}
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            {!p.is_active && (
                              <span className="text-[11.5px] text-muted-foreground">{t("posSettings.inactive", "inactive")}</span>
                            )}
                            <SettingsButton
                              size="sm"
                              variant="secondary"
                              type="button"
                              onClick={() => setEditing(isEditing ? null : p.id)}
                            >
                              {isEditing ? t("posSettings.cancel", "Cancel") : t("posSettings.edit", "Edit")}
                            </SettingsButton>
                          </div>
                        </div>
                        {/* الكاشيرين المسموحين */}
                        <div className="text-[12px] text-muted-foreground">
                          {t("posSettings.grantees", "Granted cashiers")}:
                        </div>
                        <ul className="flex flex-wrap gap-1.5">
                          {(p._grantees || []).length === 0 && (
                            <li className="text-[12px] text-muted-foreground">
                              {t("posSettings.noGrantees", "Everyone with orders:write (no restriction)")}
                            </li>
                          )}
                          {(p._grantees || []).map((g) => (
                            <li key={g.user_id} className="inline-flex items-center gap-1 rounded-md bg-muted/60 px-2 py-1 text-[11.5px]">
                              {g.full_name || g.user_id.slice(0, 8)}
                              <button
                                type="button"
                                aria-label={t("posSettings.revoke", "Revoke")}
                                onClick={() => void revoke(p, g.user_id)}
                                className="text-destructive"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            </li>
                          ))}
                        </ul>
                        {members.filter((m) => !(p._grantees || []).some((g) => g.user_id === m.id)).length === 0 ? (
                          <p className="text-[12px] text-muted-foreground" data-testid="pos-no-members">
                            {t("posSettings.noMembersToGrant", "No other team members yet — add one from team settings first.")}
                          </p>
                        ) : (
                        <div className="flex gap-2">
                          <div className="min-w-0 flex-1">
                            <SettingsSelect
                              width="full"
                              value={grantUser[p.id] || ""}
                              onValueChange={(v) => setGrantUser((prev) => ({ ...prev, [p.id]: v }))}
                              options={[
                                { value: "", label: t("posSettings.pickMember", "Pick a team member…") },
                                ...members
                                  .filter((m) => !(p._grantees || []).some((g) => g.user_id === m.id))
                                  .map((m) => ({
                                    value: m.id,
                                    label: `${m.full_name || m.email} — ${t(`posSettings.role.${m.role_code}`, m.role_code)}`,
                                  })),
                              ]}
                              ariaLabel={t("posSettings.pickMember", "Pick a team member…")}
                            />
                          </div>
                          <SettingsButton
                            size="sm"
                            variant="secondary"
                            type="button"
                            onClick={() => void grant(p)}
                            disabled={!grantUser[p.id]}
                          >
                            <Plus className="h-3.5 w-3.5" />
                            {t("posSettings.grant", "Grant")}
                          </SettingsButton>
                        </div>
                        )}
                      </>
                    )}
                  </div>
                );
              })}
            </div>

            {!showProfileForm ? (
              <SettingsButton
                variant="secondary"
                type="button"
                onClick={() => setShowProfileForm(true)}
                className="mt-3"
              >
                <Plus className="h-4 w-4" />
                {t("posSettings.newProfile", "New profile")}
              </SettingsButton>
            ) : (
              <div className="mt-3 space-y-2 border-t border-[var(--st-border)] pt-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <Field label={t("posSettings.name", "Name")}>
                    <SettingsTextInput
                      width="full"
                      value={profileForm.name}
                      onChange={(e) => setProfileForm((prev) => ({ ...prev, name: e.target.value }))}
                      placeholder={t("posSettings.name", "Name")}
                    />
                  </Field>
                  <Field label={t("posSettings.code", "Code (e.g. MAIN)")}>
                    <SettingsTextInput
                      width="full"
                      value={profileForm.code}
                      onChange={(e) => setProfileForm((prev) => ({ ...prev, code: e.target.value }))}
                      placeholder={t("posSettings.code", "Code (e.g. MAIN)")}
                      dir="ltr"
                    />
                  </Field>
                  <Field label={t("posSettings.warehouse", "Warehouse")}>
                    <SettingsSelect
                      width="full"
                      value={profileForm.warehouse_id}
                      onValueChange={(v) => setProfileForm((prev) => ({ ...prev, warehouse_id: v }))}
                      options={[
                        { value: "", label: t("posSettings.pickWarehouse", "Pick a warehouse…") },
                        ...warehouseOptions,
                      ]}
                      ariaLabel={t("posSettings.warehouse", "Warehouse")}
                    />
                  </Field>
                  <Field label={t("posSettings.walkIn", "Walk-in")}>
                    <SettingsSelect
                      width="full"
                      value={profileForm.default_customer_id}
                      onValueChange={(v) => setProfileForm((prev) => ({ ...prev, default_customer_id: v }))}
                      options={customerOptions}
                      ariaLabel={t("posSettings.walkIn", "Walk-in")}
                    />
                  </Field>
                  <Field label={t("posSettings.maxDiscount", "Highest discount a cashier may give (%)")}>
                    <SettingsTextInput
                      type="number"
                      min="0"
                      max="100"
                      step="0.01"
                      inputMode="decimal"
                      dir="ltr"
                      width="full"
                      value={profileForm.max_discount_pct}
                      placeholder={t("posSettings.maxDiscountNone", "Empty = no limit")}
                      onChange={(e) => setProfileForm((prev) => ({ ...prev, max_discount_pct: e.target.value }))}
                    />
                  </Field>
                  <div className="flex items-end pb-1">
                    <SettingsToggle
                      label={t("posSettings.requireCustomer", "A sale needs a customer")}
                      checked={profileForm.require_customer}
                      onCheckedChange={(checked) => setProfileForm((prev) => ({ ...prev, require_customer: checked }))}
                    />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <SettingsButton
                    type="button"
                    onClick={() => void createProfile()}
                    disabled={!profileForm.name || !profileForm.code || !profileForm.warehouse_id}
                  >
                    {t("posSettings.create", "Create profile")}
                  </SettingsButton>
                  {(!profileForm.name || !profileForm.code || !profileForm.warehouse_id) && (
                    <span className="text-[12px] text-muted-foreground">{t("posSettings.createHint", "Fill in the name, code and warehouse first.")}</span>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </SettingCard>

      {/* الكاشيرات */}
      <SettingCard
        title={t("posSettings.registers", "Registers")}
        desc={t("posSettings.registersDesc", "The physical tills. Each sells from one warehouse, optionally under a profile.")}
      >
        <ul className="space-y-1.5 mb-3">
          {registers.length === 0 && (
            <li className="text-[13px] text-muted-foreground">
              {t("posSettings.noRegisters", "No registers yet — create one below.")}
            </li>
          )}
          {registers.map((r) => (
            <li key={r.id} className="flex items-center justify-between border-b border-[var(--st-border)] py-2 text-[13px]">
              <span>
                <bdi>{r.name}</bdi>{" "}
                <span className="text-muted-foreground" dir="ltr">({r.code})</span>
              </span>
              <span className="text-[12px] text-muted-foreground">
                {whName(r.warehouse_id)}
                {r.profile_id ? ` · ${profiles.find((x) => x.id === r.profile_id)?.name || ""}` : ""}
              </span>
            </li>
          ))}
        </ul>
        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
          <Field label={t("posSettings.name", "Name")}>
            <SettingsTextInput
              width="full"
              value={registerForm.name}
              onChange={(e) => setRegisterForm((prev) => ({ ...prev, name: e.target.value }))}
              placeholder={t("posSettings.name", "Name")}
            />
          </Field>
          <Field label={t("posSettings.code", "Code (e.g. T1)")}>
            <SettingsTextInput
              width="full"
              value={registerForm.code}
              onChange={(e) => setRegisterForm((prev) => ({ ...prev, code: e.target.value }))}
              placeholder={t("posSettings.code", "Code (e.g. T1)")}
              dir="ltr"
            />
          </Field>
          <Field label={t("posSettings.warehouse", "Warehouse")}>
            <SettingsSelect
              width="full"
              value={registerForm.warehouse_id}
              onValueChange={(v) => setRegisterForm((prev) => ({ ...prev, warehouse_id: v }))}
              options={[
                { value: "", label: t("posSettings.pickWarehouse", "Pick a warehouse…") },
                ...warehouseOptions,
              ]}
              ariaLabel={t("posSettings.warehouse", "Warehouse")}
            />
          </Field>
          <Field label={t("posSettings.pickProfile", "No profile")}>
            <SettingsSelect
              width="full"
              value={registerForm.profile_id}
              onValueChange={(v) => setRegisterForm((prev) => ({ ...prev, profile_id: v }))}
              options={[
                { value: "", label: t("posSettings.pickProfile", "No profile") },
                ...profiles.map((p) => ({ value: p.id, label: p.name })),
              ]}
              ariaLabel={t("posSettings.pickProfile", "No profile")}
            />
          </Field>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <SettingsButton
            type="button"
            onClick={() => void createRegister()}
            disabled={!registerForm.name || !registerForm.code || !registerForm.warehouse_id}
          >
            <ScanLine className="h-4 w-4" />
            {t("posSettings.createRegister", "Create register")}
          </SettingsButton>
          {(!registerForm.name || !registerForm.code || !registerForm.warehouse_id) && (
            <span className="text-[12px] text-muted-foreground">{t("posSettings.createHint", "Fill in the name, code and warehouse first.")}</span>
          )}
        </div>
      </SettingCard>
    </>
  );
}

// قسم إعدادات واحد للنظام: إعدادات الكاشير (بيانات المحل، الطباعة، الفئات، المستخدمون،
