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
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/dashboard/ui";
import { EmptyState } from "@/components/settings/ui";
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
    >
      {loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.inventory.warehouses.loading")}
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
              {t("settings.inventory.warehouses.empty")}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {rows.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center gap-2 py-2 text-[13px]">
                  {editingId === row.id ? (
                    <>
                      <Input
                        value={editName}
                        onChange={(e) => setEditName(e.target.value)}
                        className="h-8 w-40"
                        aria-label={t("settings.inventory.warehouses.nameLabel")}
                      />
                      <Input
                        value={editAddress}
                        onChange={(e) => setEditAddress(e.target.value)}
                        placeholder={t("settings.inventory.warehouses.addressLabel")}
                        className="h-8 w-48"
                      />
                      <Button size="sm" onClick={() => saveEdit(row)} disabled={!editName.trim()}>
                        {t("settings.inventory.warehouses.save")}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => setEditingId(null)}>
                        {t("settings.inventory.warehouses.cancel")}
                      </Button>
                    </>
                  ) : (
                    <>
                      <span className="font-semibold">{row.name}</span>
                      <span className="num text-muted-foreground">{row.code}</span>
                      {row.address ? (
                        <span className="text-muted-foreground">{row.address}</span>
                      ) : null}
                      <Badge tone={row.is_active ? "muted" : "warn"}>
                        {row.is_active
                          ? t("settings.inventory.warehouses.active")
                          : t("settings.inventory.warehouses.retired")}
                      </Badge>
                      <span className="ms-auto flex gap-1.5">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setEditingId(row.id);
                            setEditName(row.name);
                            setEditAddress(row.address ?? "");
                          }}
                        >
                          {t("settings.inventory.warehouses.edit")}
                        </Button>
                        {row.is_active ? (
                          confirmId === row.id ? (
                            <Button size="sm" variant="destructive" onClick={() => setActive(row, false)}>
                              {t("settings.inventory.warehouses.confirmDeactivate")}
                            </Button>
                          ) : (
                            <Button size="sm" variant="outline" onClick={() => setConfirmId(row.id)}>
                              {t("settings.inventory.warehouses.deactivate")}
                            </Button>
                          )
                        ) : (
                          <Button size="sm" variant="outline" onClick={() => setActive(row, true)}>
                            {t("settings.inventory.warehouses.reactivate")}
                          </Button>
                        )}
                      </span>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}

          <form onSubmit={add} className="mt-3 flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
              {t("settings.inventory.warehouses.nameLabel")}
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="h-9 w-44"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
              {t("settings.inventory.warehouses.codeLabel")}
              <Input
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="h-9 w-44"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs font-semibold text-muted-foreground">
              {t("settings.inventory.warehouses.addressLabel")}
              <Input
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                className="h-9 w-56"
              />
            </label>
            <Button type="submit" disabled={saving || !name.trim()}>
              {t("settings.inventory.warehouses.addButton")}
            </Button>
          </form>
        </>
      )}

      <p className="mt-3 text-[12px] text-muted-foreground">
        {t("settings.inventory.warehouses.whereToEdit")}
      </p>
    </SettingCard>
  );
}
