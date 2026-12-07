/** The shop's warehouses (D26, settings round 2).
 *
 * A second warehouse is at last creatable through the product: the owner
 * adds one here, renames it, retires it when it is no longer used — and
 * reactivates it, because a retired row stays listed. Retiring the last
 * active warehouse, or one still holding stock, is refused by the backend
 * and the reason is shown. With two warehouses the transfers screen
 * appears in the stock screens; with one it stays hidden.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { SettingCard } from "@/components/settings/SettingsShell";
import {
  Field,
  SettingsButton,
  SettingsNotice,
  SettingsTextInput,
} from "@/components/settings/ui";
import { Badge } from "@/components/dashboard/ui";
import { supplyChainApi } from "@/lib/supplyChainApi";

export default function WarehousesSettings() {
  const t = useT();
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [name, setName] = React.useState("");
  const [code, setCode] = React.useState("");
  const [address, setAddress] = React.useState("");
  const [rows, setRows] = React.useState([]);
  const [confirmId, setConfirmId] = React.useState(null);
  const [editingId, setEditingId] = React.useState(null);
  const [editName, setEditName] = React.useState("");
  const [editAddress, setEditAddress] = React.useState("");

  const load = React.useCallback(async () => {
    const res = await supplyChainApi.listWarehouses(true);
    setRows(Array.isArray(res) ? res : (res?.items ?? []));
  }, []);

  React.useEffect(() => {
    let alive = true;
    load()
      .catch((e) => alive && setError(e?.message || t("settings.inventory.warehouses.loadError")))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [load, t]);

  async function add(e) {
    e?.preventDefault?.();
    const trimmed = name.trim();
    if (!trimmed) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await supplyChainApi.createWarehouse({
        name: trimmed,
        ...(code.trim() ? { code: code.trim() } : {}),
        ...(address.trim() ? { address: address.trim() } : {}),
      });
      setName("");
      setCode("");
      setAddress("");
      await load();
      setNotice(t("settings.inventory.warehouses.added"));
    } catch (err) {
      setError(err?.message || t("settings.inventory.warehouses.saveError"));
    } finally {
      setSaving(false);
    }
  }

  async function setActive(row, isActive) {
    setError("");
    setNotice("");
    try {
      await supplyChainApi.updateWarehouse(row.id, { is_active: isActive });
      setConfirmId(null);
      await load();
      setNotice(t("settings.inventory.warehouses.updated"));
    } catch (err) {
      setError(err?.message || t("settings.inventory.warehouses.saveError"));
    }
  }

  async function saveEdit(row) {
    const trimmed = editName.trim();
    if (!trimmed) return;
    setError("");
    setNotice("");
    try {
      await supplyChainApi.updateWarehouse(row.id, {
        name: trimmed,
        address: editAddress.trim() || null,
      });
      setEditingId(null);
      await load();
      setNotice(t("settings.inventory.warehouses.updated"));
    } catch (err) {
      setError(err?.message || t("settings.inventory.warehouses.saveError"));
    }
  }

  return (
    <SettingCard
      title={t("settings.inventory.warehouses.title")}
      desc={t("settings.inventory.warehouses.desc")}
      footer={t("settings.inventory.warehouses.whereToEdit")}
    >
      {loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-[var(--st-text-muted)]">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.inventory.warehouses.loading")}
        </div>
      ) : (
        <div className="space-y-3">
          {error ? <SettingsNotice tone="error">{error}</SettingsNotice> : null}
          {notice ? <SettingsNotice tone="success">{notice}</SettingsNotice> : null}
          {rows.length === 0 ? (
            <p className="py-2 text-[13px] text-[var(--st-text-muted)]">
              {t("settings.inventory.warehouses.empty")}
            </p>
          ) : (
            <ul className="divide-y divide-[var(--st-border)]">
              {rows.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center gap-2 py-2 text-[13px]">
                  {editingId === row.id ? (
                    <>
                      <SettingsTextInput
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        width="sm"
                        aria-label={t("settings.inventory.warehouses.nameLabel")}
                      />
                      <SettingsTextInput
                        value={editAddress}
                        onChange={(e) => setEditAddress(e.target.value)}
                        placeholder={t("settings.inventory.warehouses.addressLabel")}
                        width="md"
                        aria-label={t("settings.inventory.warehouses.addressLabel")}
                      />
                      <SettingsButton size="sm" onClick={() => saveEdit(row)} disabled={!editName.trim()}>
                        {t("settings.inventory.warehouses.save")}
                      </SettingsButton>
                      <SettingsButton size="sm" variant="secondary" onClick={() => setEditingId(null)}>
                        {t("settings.inventory.warehouses.cancel")}
                      </SettingsButton>
                    </>
                  ) : (
                    <>
                      <span className="font-semibold">{row.name}</span>
                      <span className="num text-[var(--st-text-muted)]">{row.code}</span>
                      {row.address ? (
                        <span className="text-[var(--st-text-muted)]">{row.address}</span>
                      ) : null}
                      <Badge tone={row.is_active ? "muted" : "warn"}>
                        {row.is_active
                          ? t("settings.inventory.warehouses.active")
                          : t("settings.inventory.warehouses.retired")}
                      </Badge>
                      <span className="ms-auto flex gap-1.5">
                        <SettingsButton
                          size="sm"
                          variant="secondary"
                          onClick={() => {
                            setEditingId(row.id);
                            setEditName(row.name);
                            setEditAddress(row.address ?? "");
                          }}
                        >
                          {t("settings.inventory.warehouses.edit")}
                        </SettingsButton>
                        {row.is_active ? (
                          confirmId === row.id ? (
                            <SettingsButton size="sm" variant="danger" onClick={() => setActive(row, false)}>
                              {t("settings.inventory.warehouses.confirmDeactivate")}
                            </SettingsButton>
                          ) : (
                            <SettingsButton size="sm" variant="secondary" onClick={() => setConfirmId(row.id)}>
                              {t("settings.inventory.warehouses.deactivate")}
                            </SettingsButton>
                          )
                        ) : (
                          <SettingsButton size="sm" variant="secondary" onClick={() => setActive(row, true)}>
                            {t("settings.inventory.warehouses.reactivate")}
                          </SettingsButton>
                        )}
                      </span>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}

          <form onSubmit={add} className="mt-3 flex flex-wrap items-end gap-2">
            <Field label={t("settings.inventory.warehouses.nameLabel")} htmlFor="warehouse-name">
              <SettingsTextInput
                id="warehouse-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                width="sm"
              />
            </Field>
            <Field label={t("settings.inventory.warehouses.codeLabel")} htmlFor="warehouse-code">
              <SettingsTextInput
                id="warehouse-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                width="sm"
              />
            </Field>
            <Field label={t("settings.inventory.warehouses.addressLabel")} htmlFor="warehouse-address">
              <SettingsTextInput
                id="warehouse-address"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                width="md"
              />
            </Field>
            <SettingsButton type="submit" disabled={saving || !name.trim()}>
              {t("settings.inventory.warehouses.addButton")}
            </SettingsButton>
          </form>
        </div>
      )}
    </SettingCard>
  );
}
