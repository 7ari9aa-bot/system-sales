/** The hardware one till talks to (section 08, Peripherals).
 *
 * Why this is not a set of switches
 * ---------------------------------
 * A printer is not a shop-wide preference: two tills can share a profile and still sit on
 * different counters with a different printer each. So the row hangs off the REGISTER, and the
 * page asks which till before it shows anything. The `print.*` keys in section 08 still decide
 * what a receipt SAYS; this decides where the paper comes from.
 *
 * What the page refuses to imply
 * ------------------------------
 * The receipt path reads the register's default active printer through
 * `PeripheralService.print_targets`. When a shop configured nothing, that answer is the
 * browser's own print dialog — a real answer, so the page states it in words instead of leaving
 * an empty list to be interpreted. It also names the connection the address has to match: a
 * `network` device is `host:port`, a `usb`/`serial`/`bluetooth` device is a device path, and
 * `browser` stores no address at all, because it means the dialog rather than a device.
 */
import React from "react";
import { Loader2, Plus, Printer, Trash2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { Badge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

/** The closed vocabulary the backend enforces, mirrored so the picker cannot offer a kind the
 * service would refuse. Kept in step with `PERIPHERAL_KINDS` in pos/models.py. */
export const KINDS = [
  "receipt_printer",
  "cash_drawer",
  "barcode_scanner",
  "customer_display",
  "scale",
  "card_terminal",
];

export const CONNECTIONS = ["browser", "network", "usb", "serial", "bluetooth"];

/** The two kinds the receipt path actually reads. The others are recorded for support, not
 * consumed by the till yet, and the page says so rather than implying they are wired. */
export const RECEIPT_KINDS = ["receipt_printer", "cash_drawer"];

const EMPTY_FORM = {
  kind: "receipt_printer",
  name: "",
  connection: "network",
  address: "",
  is_default: false,
  notes: "",
};

/** What the till will do with this list, in one sentence the merchant can act on. */
export function printSource(list, t) {
  const printer = list.find((p) => p.kind === "receipt_printer" && p.is_default && p.is_active);
  if (printer) {
    return t("settings.pos.peripherals.sourceDevice", {
      name: printer.name,
      address: printer.address || "",
    });
  }
  const drawer = list.find((p) => p.kind === "cash_drawer" && p.is_default && p.is_active);
  if (drawer) {
    return t("settings.pos.peripherals.sourceDrawer", { name: drawer.name });
  }
  return t("settings.pos.peripherals.sourceBrowser");
}

function rowsOf(res) {
  if (Array.isArray(res)) return res;
  if (Array.isArray(res?.items)) return res.items;
  return [];
}

export default function PeripheralsPanel() {
  const t = useT();
  const [registers, setRegisters] = React.useState([]);
  const [registerId, setRegisterId] = React.useState("");
  const [items, setItems] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [form, setForm] = React.useState(EMPTY_FORM);
  const [adding, setAdding] = React.useState(false);

  const load = React.useCallback(
    async (id) => {
      if (!id) {
        setItems([]);
        setLoading(false);
        return;
      }
      setLoading(true);
      try {
        const res = await api(`/pos/registers/${id}/peripherals`);
        setItems(rowsOf(res));
        setError("");
      } catch (e) {
        setError(e?.message || t("settings.pos.peripherals.loadError"));
        setItems([]);
      } finally {
        setLoading(false);
      }
    },
    [t]
  );

  React.useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = await api("/pos/registers");
        const rows = rowsOf(res);
        if (!alive) return;
        setRegisters(rows);
        const first = rows[0]?.id || "";
        setRegisterId(first);
        if (!first) setLoading(false);
        else await load(first);
      } catch (e) {
        if (alive) {
          setError(e?.message || t("settings.pos.peripherals.loadError"));
          setLoading(false);
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, [load, t]);

  const chooseRegister = async (id) => {
    setRegisterId(id);
    setNotice("");
    setAdding(false);
    await load(id);
  };

  const run = async (work, message) => {
    setBusy(true);
    setError("");
    try {
      await work();
      setNotice(message);
      await load(registerId);
    } catch (e) {
      setError(e?.message || t("settings.pos.peripherals.saveError"));
    } finally {
      setBusy(false);
    }
  };

  const add = async () => {
    const body = {
      kind: form.kind,
      name: form.name.trim(),
      connection: form.connection,
      address: form.connection === "browser" ? null : form.address.trim() || null,
      is_default: form.is_default,
      notes: form.notes.trim() || null,
    };
    await run(async () => {
      await api(`/pos/registers/${registerId}/peripherals`, { method: "POST", body });
      setForm(EMPTY_FORM);
      setAdding(false);
    }, t("settings.pos.peripherals.added"));
  };

  const patch = (id, body, message) =>
    run(() => api(`/pos/peripherals/${id}`, { method: "PATCH", body }), message);

  const remove = (row) =>
    run(
      () => api(`/pos/peripherals/${row.id}`, { method: "DELETE" }),
      t("settings.pos.peripherals.deleted")
    );

  const noRegister = !loading && registers.length === 0;

  return (
    <div className="space-y-4">
      <SettingCard
        title={t("settings.pos.peripherals.title")}
        desc={t("settings.pos.peripherals.desc")}
      >
        {noRegister ? (
          <p className="py-3 text-[13px] text-muted-foreground">
            {t("settings.pos.peripherals.noRegister")}
          </p>
        ) : (
          <label className="flex flex-wrap items-center gap-2 py-2 text-[13px]">
            <span className="text-muted-foreground">{t("settings.pos.peripherals.whichTill")}</span>
            <select
              className="rounded-md border border-border bg-background px-2 py-1 text-[13px]"
              value={registerId}
              onChange={(e) => chooseRegister(e.target.value)}
            >
              {registers.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                  {r.code ? ` · ${r.code}` : ""}
                </option>
              ))}
            </select>
          </label>
        )}

        {error && (
          <p role="alert" className="py-2 text-[13px] text-destructive">
            {error}
          </p>
        )}
        {notice && (
          <p role="status" className="py-2 text-[13px] text-emerald-600">
            {notice}
          </p>
        )}

        {loading ? (
          <div className="flex items-center gap-2 py-6 text-[13px] text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.pos.peripherals.loading")}
          </div>
        ) : (
          !noRegister && (
            <>
              <p className="flex items-start gap-2 py-2 text-[12.5px] text-muted-foreground">
                <Printer className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{printSource(items, t)}</span>
              </p>

              {items.length === 0 ? (
                <p className="py-3 text-[13px] text-muted-foreground">
                  {t("settings.pos.peripherals.empty")}
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {items.map((row) => (
                    <li
                      key={row.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 text-[13px] font-medium">
                          <span className="truncate">{row.name}</span>
                          {row.is_default && (
                            <Badge variant="secondary">
                              {t("settings.pos.peripherals.default")}
                            </Badge>
                          )}
                          {!row.is_active && (
                            <Badge variant="outline">
                              {t("settings.pos.peripherals.disabled")}
                            </Badge>
                          )}
                        </div>
                        <div className="mt-0.5 text-[12px] text-muted-foreground">
                          {t(`settings.pos.peripherals.kinds.${row.kind}`)} ·{" "}
                          {t(`settings.pos.peripherals.connections.${row.connection}`)}
                          {row.address ? ` · ${row.address}` : ""}
                        </div>
                        {!RECEIPT_KINDS.includes(row.kind) && (
                          <div className="mt-0.5 text-[11.5px] text-muted-foreground">
                            {t("settings.pos.peripherals.notReadYet")}
                          </div>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5">
                        {row.is_active && !row.is_default && (
                          <Button
                            type="button"
                            variant="ghost"
                            size="sm"
                            disabled={busy}
                            onClick={() =>
                              patch(
                                row.id,
                                { is_default: true },
                                t("settings.pos.peripherals.madeDefault")
                              )
                            }
                          >
                            {t("settings.pos.peripherals.makeDefault")}
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={busy}
                          onClick={() =>
                            patch(
                              row.id,
                              { is_active: !row.is_active },
                              row.is_active
                                ? t("settings.pos.peripherals.turnedOff")
                                : t("settings.pos.peripherals.turnedOn")
                            )
                          }
                        >
                          {row.is_active
                            ? t("settings.pos.peripherals.disable")
                            : t("settings.pos.peripherals.enable")}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          aria-label={t("settings.pos.peripherals.delete")}
                          disabled={busy}
                          onClick={() => remove(row)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              {!adding ? (
                <div className="pt-2">
                  <Button type="button" variant="outline" size="sm" onClick={() => setAdding(true)}>
                    <Plus className="me-1 h-4 w-4" /> {t("settings.pos.peripherals.add")}
                  </Button>
                </div>
              ) : (
                <div className="mt-2 space-y-2 rounded-md border border-border p-3">
                  <div className="grid gap-2 sm:grid-cols-2">
                    <label className="text-[12.5px]">
                      <span className="text-muted-foreground">
                        {t("settings.pos.peripherals.kind")}
                      </span>
                      <select
                        className="mt-1 w-full rounded-md border border-border bg-background px-2 py-1 text-[13px]"
                        value={form.kind}
                        onChange={(e) => setForm({ ...form, kind: e.target.value })}
                      >
                        {KINDS.map((k) => (
                          <option key={k} value={k}>
                            {t(`settings.pos.peripherals.kinds.${k}`)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="text-[12.5px]">
                      <span className="text-muted-foreground">
                        {t("settings.pos.peripherals.name")}
                      </span>
                      <Input
                        className="mt-1"
                        value={form.name}
                        maxLength={63}
                        onChange={(e) => setForm({ ...form, name: e.target.value })}
                      />
                    </label>
                    <label className="text-[12.5px]">
                      <span className="text-muted-foreground">
                        {t("settings.pos.peripherals.connection")}
                      </span>
                      <select
                        className="mt-1 w-full rounded-md border border-border bg-background px-2 py-1 text-[13px]"
                        value={form.connection}
                        onChange={(e) =>
                          setForm({
                            ...form,
                            connection: e.target.value,
                            address: e.target.value === "browser" ? "" : form.address,
                          })
                        }
                      >
                        {CONNECTIONS.map((c) => (
                          <option key={c} value={c}>
                            {t(`settings.pos.peripherals.connections.${c}`)}
                          </option>
                        ))}
                      </select>
                    </label>
                    {form.connection !== "browser" && (
                      <label className="text-[12.5px]">
                        <span className="text-muted-foreground">
                          {t("settings.pos.peripherals.address")}
                        </span>
                        <Input
                          className="mt-1"
                          value={form.address}
                          maxLength={127}
                          placeholder={
                            form.connection === "network" ? "192.168.1.50:9100" : "/dev/ttyUSB0"
                          }
                          onChange={(e) => setForm({ ...form, address: e.target.value })}
                        />
                        <span className="mt-1 block text-[11.5px] text-muted-foreground">
                          {t(`settings.pos.peripherals.addressHint.${form.connection}`)}
                        </span>
                      </label>
                    )}
                  </div>
                  <label className="flex items-center gap-2 text-[12.5px]">
                    <input
                      type="checkbox"
                      checked={form.is_default}
                      onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
                    />
                    <span>{t("settings.pos.peripherals.setDefault")}</span>
                  </label>
                  <div className="flex items-center gap-2 pt-1">
                    <Button
                      type="button"
                      size="sm"
                      disabled={busy || !form.name.trim()}
                      onClick={add}
                    >
                      {t("settings.pos.peripherals.save")}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => {
                        setAdding(false);
                        setForm(EMPTY_FORM);
                      }}
                    >
                      {t("settings.pos.peripherals.cancel")}
                    </Button>
                  </div>
                </div>
              )}
            </>
          )
        )}
      </SettingCard>
    </div>
  );
}
