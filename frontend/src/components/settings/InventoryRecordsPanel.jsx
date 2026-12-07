/** A read-only list of inventory records that the inventory module already owns.
 *
 * Warehouses, transfers and stocktakes are places and documents, not settings: you do not
 * configure them on a settings page. But the settings that govern them are meaningless without
 * seeing what they apply to, so each page shows the real rows the module reports, says where the
 * records are actually created and changed, and leaves the switches to the registry.
 *
 * A refusal that names a gate reason ("not_entitled") is a locked feature, not
 * a failed read, and renders as one (see below); anything else keeps the
 * error banner.
 */
import React from "react";
import { Loader2, Lock } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { Badge } from "@/components/dashboard/ui";
import { EmptyState, SettingsNotice, gateReasonLabel, isKnownGateReason } from "@/components/settings/ui";
import { humanizeValue } from "@/components/settings/ui/humanize";

export default function InventoryRecordsPanel({
  endpoint,
  titleKey,
  descKey,
  emptyKey,
  loadingKey,
  loadErrorKey,
  footerKey,
  columns = [],
  filter,
}) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [loading, setLoading] = React.useState(true);
  // The refusal itself, not its message: a gate refusal arrives with the
  // reason as the message ("not_entitled"), and the panel must tell a locked
  // feature from a failed read instead of printing the code.
  const [error, setError] = React.useState(null);
  const [rows, setRows] = React.useState([]);

  React.useEffect(() => {
    let alive = true;
    api(endpoint)
      // Modules answer either a bare list or the {items, count} envelope; both are one page.
      .then((res) => {
        if (!alive) return;
        const list = Array.isArray(res) ? res : (res?.items ?? []);
        // A page that governs one agent kind shows that kind, not every row the module has.
        setRows(filter ? list.filter(filter) : list);
      })
      .catch((e) => alive && setError(e || null))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [endpoint, loadErrorKey, t, filter]);

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-6 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> {t(loadingKey)}
      </div>
    );
  }

  // A gate refusal is a LOCKED feature, not a failed read: the gate is
  // correct (segments genuinely need growth.marketing, which Starter does
  // not include), so the page says why in the screen's language, with a
  // lock, the way the workspace applications card renders a closed gate —
  // never the raw code in an error banner. Any other refusal renders
  // exactly as before.
  const gateReason = error?.message && isKnownGateReason(error.message, t)
    ? gateReasonLabel(error.message, t)
    : "";

  return (
    <SettingCard title={t(titleKey)} desc={t(descKey)}>
      {error ? (
        gateReason ? (
          <p className="inline-flex items-center gap-1.5 py-2 text-[12px] text-muted-foreground">
            <Lock className="h-3.5 w-3.5" />
            {gateReason}
          </p>
        ) : (
          <SettingsNotice tone="error">{error.message || t(loadErrorKey)}</SettingsNotice>
        )
      ) : rows.length === 0 ? (
        <EmptyState title={t(emptyKey)} />
      ) : (
        <ul className="divide-y divide-border">
          {rows.map((row, i) => (
            <li key={row.id || i} className="flex flex-wrap items-center gap-2 py-2 text-[13px]">
              {columns.map((c) =>
                c.kind === "badge" ? (
                  <Badge key={c.key} tone="muted">
                    {/* Badges hold server codes ("confirmed", "customer", true);
                        the person reads words (see humanize.js). */}
                    {humanizeValue(row[c.key], isAr)}
                  </Badge>
                ) : (
                  <span
                    key={c.key}
                    className={
                      c.kind === "num" ? "num text-muted-foreground" : "text-muted-foreground"
                    }
                  >
                    {row[c.key] ?? "—"}
                  </span>
                ),
              )}
            </li>
          ))}
        </ul>
      )}

      <p className="mt-3 text-[12px] text-muted-foreground">{t(footerKey)}</p>
    </SettingCard>
  );
}
