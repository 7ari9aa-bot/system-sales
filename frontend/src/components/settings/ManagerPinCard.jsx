/** The manager's own PIN (D15, settings round 2).
 *
 * A manager sets a 4–8 digit PIN here so they can approve a cashier's
 * override at the till without signing in — the cashier asks, the manager
 * types the PIN, the approval lasts ten minutes. Only the hash is ever
 * stored; the digits are sent once and never shown again. Changing or
 * removing the PIN needs the current one, and trivial PINs (1111, 1234)
 * are refused by the backend.
 */
import React from "react";
import { useT } from "@/lib/i18n";
import { SettingCard } from "@/components/settings/SettingsShell";
import {
  Field,
  SettingsButton,
  SettingsNotice,
  SettingsTextInput,
} from "@/components/settings/ui";
import { managerPins } from "@/cashier/api/managerPins";

export default function ManagerPinCard() {
  const t = useT();
  const [loading, setLoading] = React.useState(true);
  const [hasPin, setHasPin] = React.useState(false);
  const [pin, setPin] = React.useState("");
  const [currentPin, setCurrentPin] = React.useState("");
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    let alive = true;
    managerPins
      .getMe()
      .then((res) => alive && setHasPin(Boolean(res?.has_pin)))
      .catch((e) => alive && setError(e?.message || t("settings.pos.managerPin.loadError")))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [t]);

  async function save(e) {
    e?.preventDefault?.();
    if (pin.length < 4 || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await managerPins.setPin({ pin, currentPin: hasPin ? currentPin : undefined });
      setPin("");
      setCurrentPin("");
      setHasPin(true);
      setNotice(t("settings.pos.managerPin.saved"));
    } catch (err) {
      setError(err?.message || t("settings.pos.managerPin.saveError"));
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (currentPin.length < 4 || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await managerPins.deletePin({ currentPin });
      setPin("");
      setCurrentPin("");
      setHasPin(false);
      setNotice(t("settings.pos.managerPin.removed"));
    } catch (err) {
      setError(err?.message || t("settings.pos.managerPin.saveError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <SettingCard
      title={t("settings.pos.managerPin.title")}
      desc={t("settings.pos.managerPin.desc")}
    >
      {loading ? (
        <p className="py-2 text-[13px] text-[var(--st-text-muted)]">
          {t("settings.pos.managerPin.loading")}
        </p>
      ) : (
        <form onSubmit={save} className="space-y-3">
          <p className="text-[13px] text-[var(--st-text-muted)]">
            {hasPin
              ? t("settings.pos.managerPin.hasPin")
              : t("settings.pos.managerPin.noPin")}
          </p>
          {hasPin ? (
            <Field label={t("settings.pos.managerPin.currentPin")} htmlFor="manager-pin-current">
              <SettingsTextInput
                id="manager-pin-current"
                type="password"
                inputMode="numeric"
                autoComplete="off"
                value={currentPin}
                onChange={(e) => setCurrentPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
                maxLength={8}
                width="sm"
                aria-label={t("settings.pos.managerPin.currentPin")}
              />
            </Field>
          ) : null}
          <Field
            label={hasPin ? t("settings.pos.managerPin.newPin") : t("settings.pos.managerPin.pin")}
            htmlFor="manager-pin-new"
          >
            <SettingsTextInput
              id="manager-pin-new"
              type="password"
              inputMode="numeric"
              autoComplete="off"
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
              maxLength={8}
              placeholder="••••"
              width="sm"
              // The label differs between set/change, but the control is the
              // same PIN box — the aria-label keeps one stable name for it.
              aria-label={t("settings.pos.managerPin.pin")}
            />
          </Field>
          {error ? <SettingsNotice tone="error">{error}</SettingsNotice> : null}
          {notice ? <SettingsNotice tone="success">{notice}</SettingsNotice> : null}
          <div className="flex gap-2">
            <SettingsButton
              type="submit"
              disabled={saving || pin.length < 4 || (hasPin && currentPin.length < 4)}
            >
              {hasPin ? t("settings.pos.managerPin.change") : t("settings.pos.managerPin.set")}
            </SettingsButton>
            {hasPin ? (
              <SettingsButton
                type="button"
                variant="secondary"
                onClick={remove}
                disabled={saving || currentPin.length < 4}
              >
                {t("settings.pos.managerPin.remove")}
              </SettingsButton>
            ) : null}
          </div>
        </form>
      )}
    </SettingCard>
  );
}
