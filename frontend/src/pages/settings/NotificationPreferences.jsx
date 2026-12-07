import React from "react";
import { BellOff, Loader2, Mail, Smartphone, Sparkles, Volume2 } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell, { SettingCard, SettingRow } from "@/components/settings/SettingsShell";
import { SettingsNotice, SettingsTextInput } from "@/components/settings/ui";
import { Switch } from "@/components/ui/switch";
import { useSettings } from "@/components/settings/useSettings";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { useNotificationSounds } from "@/hooks/useNotificationSounds";
import { SOUND_CHANNELS, SOUND_KEYS } from "@/lib/notificationSounds";

/** The one notifications page: my channels and quiet hours, and the store's side, together.
 *
 * There is no personal-vs-workspace split — not in the UI, not in the model. The person's
 * own switches (email/push, in-app locked) save immediately per switch; the store's keys
 * (channel masters, event rules, digest mode) save through one store Save button, gated
 * by the write grant. The delivery layering underneath is still three checks
 * (workspace master AND personal preference AND NOT quiet) — the page just presents
 * one list instead of two pages that disagreed about it.
 *
 * What is NOT here, on purpose: recipients, templates, escalation clocks and the
 * per-event channel matrix — the five deleted section-16 pages. The tenant quiet-hours
 * keys are not shown either: one quiet-hours control (the person's), not two; the
 * tenant keys stay enforced as a fallback.
 *
 * In-app is shown but not switchable. The bell row is the record of what happened;
 * turning it off would not stop the event, only the person's knowledge of it.
 *
 * Sounds are a personal preference too, on the same side: one tone per channel
 * (WhatsApp / Messenger / Instagram), each channel's own default pre-selected,
 * plus the shared quiet chime for events with no channel. Tapping a tone plays
 * it in place and saves it at once — like the personal switches above, not
 * through the store Save button. A preview is an explicit tap, so it plays
 * even when the master switch is off: otherwise the choice could never be heard.
 */
const CHANNEL_ICON = { in_app: BellOff, email: Mail, push: Smartphone };

/** The channels this product has, drawn before the request answers.
 *
 * The server's answer is the truth about the VALUES; this list is the truth about
 * which channels exist. Rendering from it means the screen does not flash an empty
 * card while the request is in flight, and the switches appear in a stable order.
 * Channels the deployment does not send (no SMS or WhatsApp provider is wired) are
 * simply not here: a switch that changes nothing is worse than no switch.
 */
const CHANNELS = [
  { channel: "in_app", label_key: "notif.channel.inApp", locked: true, enabled: true },
  { channel: "email", label_key: "notif.channel.email", locked: false, enabled: true },
  { channel: "push", label_key: "notif.channel.push", locked: false, enabled: false },
];

/** Whether a channel's own switch may move.
 *
 * A switch the workspace master turned off must not move: it would save a
 * value the server will never honour (Phase 2, D6). The in-app row is locked
 * for the same reason — the bell is the record, not a preference — so the
 * rule is one function, not two ad-hoc conditions.
 */
export function channelSwitchDisabled({ locked, silent, busy, loaded }) {
  return Boolean(locked || silent || busy || !loaded);
}

/** The store's notification keys, by their registry key. The masters decide whether a
 * channel may send at all; the event rules decide which events send; the digest decides
 * whether events arrive as they happen or batched. */
export const STORE_KEYS = Object.freeze({
  masterEmail: "notifications.email_enabled",
  masterPush: "notifications.push_enabled",
  lowStock: "notifications.low_stock_alert",
  orderReceived: "notifications.order_received",
  digest: "notifications.digest_mode",
});

const DIGEST_OPTIONS = ["realtime", "hourly", "daily"];

export default function NotificationPreferences() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [state, setState] = React.useState(null);
  const [busy, setBusy] = React.useState("");
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  const store = useSettings({ domain: "notifications" });
  const { canWrite } = useSettingsAccess();
  const mayWrite = canWrite !== false;
  const sounds = useNotificationSounds();

  /** One sound key, saved at once — the personal pattern, not the store Save button. */
  async function saveSoundChoice(key, value) {
    setError("");
    setNotice("");
    const ok = await sounds.saveSound(key, value);
    if (ok) setNotice(t("notif.saved"));
    else setError(t("notif.sound.saveFailed"));
  }

  /** Tap a tone: hear it now, and make it the channel's tone (unless it already is). */
  function chooseTone(channel, tone) {
    sounds.preview(tone.id);
    if (sounds.prefs[channel] !== tone.id) {
      void saveSoundChoice(SOUND_KEYS[channel], tone.id);
    }
  }

  React.useEffect(() => {
    let alive = true;
    api("/users/me/notification-preferences")
      .then((data) => {
        if (alive) setState(data);
      })
      .catch(() => {
        if (alive) setError(t("notif.loadFailed"));
      });
    return () => {
      alive = false;
    };
  }, [t]);

  async function save(field, body) {
    if (busy) return;
    setBusy(field);
    setError("");
    setNotice("");
    try {
      const next = await api("/users/me/notification-preferences", {
        method: "PUT",
        body,
      });
      setState(next);
      setNotice(t("notif.saved"));
    } catch (failure) {
      setError(failure?.message || t("notif.saveFailed"));
    } finally {
      setBusy("");
    }
  }

  const serverChannels = state?.channels || [];
  const channels = CHANNELS.map((local) => {
    const remote = serverChannels.find((item) => item.channel === local.channel);
    return {
      ...local,
      label_key: remote?.label_key || local.label_key,
      enabled: remote ? remote.enabled : local.enabled,
      locked: remote ? remote.locked : local.locked,
    };
  });
  const quiet = state?.quiet_hours || { start: null, end: null, active_now: false };
  const workspace = state?.workspace || {};
  const quietOn = Boolean(quiet.start && quiet.end);

  const storeDef = (key) => (store.defs ?? []).find((def) => def.key === key);
  const storeLabel = (key) => {
    const def = storeDef(key);
    if (!def) return key;
    return (isAr ? def.label_ar : def.label_en) || key;
  };
  const storeDesc = (key) => {
    const def = storeDef(key);
    if (!def) return "";
    return (isAr ? def.description_ar : def.description_en) || "";
  };
  const storeValue = (key, fallback) => store.values?.[key] ?? fallback;

  return (
    <SettingsShell title={t("settings.notifications")} subtitle={t("settings.notifications.desc")}>
      <div className="grid grid-cols-1 items-start gap-x-10 gap-y-6 xl:grid-cols-2">
        <div className="space-y-6">
          <SettingCard title={t("notif.channels.title")} desc={t("notif.channels.desc")}>
            {channels.map((channel, index) => {
              const Icon = CHANNEL_ICON[channel.channel] || BellOff;
              const silent = channel.channel !== "in_app" && workspace[channel.channel] === false;
              return (
                <SettingRow
                  key={channel.channel}
                  label={t(channel.label_key)}
                  desc={
                    channel.locked
                      ? t("notif.channel.inApp.desc")
                      : silent
                        ? t("notif.channel.workspaceOff")
                        : t(`notif.channel.${channel.channel}.desc`)
                  }
                  last={index === channels.length - 1}
                >
                  <div className="flex items-center gap-2">
                    <Icon className="h-4 w-4 text-muted-foreground" />
                    <Switch
                      aria-label={t(channel.label_key)}
                      data-testid={`notif-${channel.channel}`}
                      checked={channel.enabled}
                      disabled={channelSwitchDisabled({
                        locked: channel.locked,
                        silent,
                        busy: Boolean(busy),
                        loaded: state != null,
                      })}
                      onCheckedChange={(value) => save(channel.channel, { [`${channel.channel}_enabled`]: value })}
                    />
                  </div>
                </SettingRow>
              );
            })}
          </SettingCard>

          <SettingCard title={t("notif.quiet.title")} desc={t("notif.quiet.desc")}>
            <SettingRow label={t("notif.quiet.enable")} desc={t("notif.quiet.enable.desc")}>
              <Switch
                aria-label={t("notif.quiet.enable")}
                data-testid="notif-quiet-toggle"
                checked={quietOn}
                disabled={Boolean(busy) || state == null}
                onCheckedChange={(value) =>
                  save(
                    "quiet",
                    value
                      ? { quiet_start: "22:00", quiet_end: "07:00" }
                      : { quiet_start: "", quiet_end: "" }
                  )
                }
              />
            </SettingRow>
            <SettingRow label={t("notif.quiet.start")} desc={t("notif.quiet.start.desc")}>
              <SettingsTextInput
                type="time"
                value={quiet.start || "22:00"}
                disabled={!quietOn || Boolean(busy)}
                onChange={(event) =>
                  save("quiet-start", { quiet_start: event.target.value, quiet_end: quiet.end })
                }
                data-testid="notif-quiet-start"
                aria-label={t("notif.quiet.start")}
                dir="ltr"
                width="sm"
              />
            </SettingRow>
            <SettingRow
              label={t("notif.quiet.end")}
              desc={t("notif.quiet.timezone", { zone: state?.timezone || "UTC" })}
              last
            >
              <SettingsTextInput
                type="time"
                value={quiet.end || "07:00"}
                disabled={!quietOn || Boolean(busy)}
                onChange={(event) =>
                  save("quiet-end", { quiet_start: quiet.start, quiet_end: event.target.value })
                }
                data-testid="notif-quiet-end"
                aria-label={t("notif.quiet.end")}
                dir="ltr"
                width="sm"
              />
            </SettingRow>
          </SettingCard>

          <SettingCard title={t("notif.sound.title")} desc={t("notif.sound.desc")}>
            <SettingRow label={t("notif.sound.enabled")} desc={t("notif.sound.enabled.desc")}>
              <Switch
                aria-label={t("notif.sound.enabled")}
                data-testid="notif-sound-enabled"
                checked={sounds.prefs.enabled}
                disabled={sounds.loading || sounds.saving}
                onCheckedChange={(value) => void saveSoundChoice(SOUND_KEYS.enabled, value)}
              />
            </SettingRow>
            <SettingRow label={t("notif.sound.repeat")} desc={t("notif.sound.repeat.desc")} last>
              <Switch
                aria-label={t("notif.sound.repeat")}
                data-testid="notif-sound-repeat_urgent"
                checked={sounds.prefs.repeatUrgent}
                disabled={sounds.loading || sounds.saving}
                onCheckedChange={(value) => void saveSoundChoice(SOUND_KEYS.repeatUrgent, value)}
              />
            </SettingRow>
            {SOUND_CHANNELS.map((channel) => (
              <div key={channel} className="border-t border-[var(--st-border)] pt-3">
                <div className="text-[13px] font-medium leading-5 text-[var(--st-text)]">
                  {t(`notif.sound.channel.${channel}`)}
                </div>
                <div role="radiogroup" aria-label={t(`notif.sound.channel.${channel}`)} className="mt-1">
                  {(sounds.tonesByChannel[channel] || []).map((tone) => {
                    const selected = sounds.prefs[channel] === tone.id;
                    return (
                      <button
                        key={tone.id}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        aria-label={(isAr ? tone.name_ar : tone.name_en) || tone.id}
                        data-testid={`notif-sound-${channel}-${tone.id}`}
                        disabled={sounds.loading || sounds.saving}
                        onClick={() => chooseTone(channel, tone)}
                        className="flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-surface disabled:opacity-50"
                      >
                        <Volume2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                        <span className="min-w-0 flex-1 text-[13px] leading-5">
                          {(isAr ? tone.name_ar : tone.name_en) || tone.id}
                          {tone.default && (
                            <span className="text-muted-foreground">
                              {" ★ "}
                              {t("notif.sound.isDefault", { channel: t(`notif.sound.channel.${channel}`) })}
                            </span>
                          )}
                        </span>
                        <span
                          className={
                            selected
                              ? "h-2 w-2 shrink-0 rounded-full bg-primary"
                              : "h-2 w-2 shrink-0 rounded-full border border-muted-foreground/40"
                          }
                        />
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
            <div className="border-t border-[var(--st-border)] pt-3">
              <div className="text-[13px] font-medium leading-5 text-[var(--st-text)]">
                {t("notif.sound.channel.shared")}
              </div>
              <div className="mt-0.5 text-[12px] leading-relaxed text-[var(--st-text-muted)]">
                {t("notif.sound.shared.desc")}
              </div>
              {(sounds.tonesByChannel.shared || []).map((tone) => (
                <button
                  key={tone.id}
                  type="button"
                  aria-label={(isAr ? tone.name_ar : tone.name_en) || tone.id}
                  data-testid={`notif-sound-shared-${tone.id}`}
                  disabled={sounds.loading || sounds.saving}
                  onClick={() => sounds.preview(tone.id)}
                  className="mt-1 flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-surface disabled:opacity-50"
                >
                  <Volume2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 text-[13px] leading-5">
                    {(isAr ? tone.name_ar : tone.name_en) || tone.id}
                  </span>
                </button>
              ))}
            </div>
          </SettingCard>
        </div>

        <div className="space-y-6">
          <SettingCard title={t("notif.store.masters.title")} desc={t("notif.store.masters.desc")}>
            <fieldset disabled={!mayWrite}>
              <SettingRow
                label={storeLabel(STORE_KEYS.masterEmail)}
                desc={storeDesc(STORE_KEYS.masterEmail)}
              >
                <Switch
                  aria-label={storeLabel(STORE_KEYS.masterEmail)}
                  data-testid="notif-master-email"
                  checked={Boolean(storeValue(STORE_KEYS.masterEmail, false))}
                  disabled={store.loading}
                  onCheckedChange={(value) => store.setValue(STORE_KEYS.masterEmail, value)}
                />
              </SettingRow>
              <SettingRow
                label={storeLabel(STORE_KEYS.masterPush)}
                desc={storeDesc(STORE_KEYS.masterPush)}
                last
              >
                <Switch
                  aria-label={storeLabel(STORE_KEYS.masterPush)}
                  data-testid="notif-master-push"
                  checked={Boolean(storeValue(STORE_KEYS.masterPush, true))}
                  disabled={store.loading}
                  onCheckedChange={(value) => store.setValue(STORE_KEYS.masterPush, value)}
                />
              </SettingRow>
            </fieldset>
          </SettingCard>

          <SettingCard title={t("notif.store.events.title")} desc={t("notif.store.events.desc")}>
            <fieldset disabled={!mayWrite}>
              <SettingRow
                label={storeLabel(STORE_KEYS.lowStock)}
                desc={storeDesc(STORE_KEYS.lowStock)}
              >
                <Switch
                  aria-label={storeLabel(STORE_KEYS.lowStock)}
                  data-testid="notif-event-low_stock"
                  checked={Boolean(storeValue(STORE_KEYS.lowStock, true))}
                  disabled={store.loading}
                  onCheckedChange={(value) => store.setValue(STORE_KEYS.lowStock, value)}
                />
              </SettingRow>
              <SettingRow
                label={storeLabel(STORE_KEYS.orderReceived)}
                desc={storeDesc(STORE_KEYS.orderReceived)}
                last
              >
                <Switch
                  aria-label={storeLabel(STORE_KEYS.orderReceived)}
                  data-testid="notif-event-order_received"
                  checked={Boolean(storeValue(STORE_KEYS.orderReceived, true))}
                  disabled={store.loading}
                  onCheckedChange={(value) => store.setValue(STORE_KEYS.orderReceived, value)}
                />
              </SettingRow>
            </fieldset>
          </SettingCard>

          <SettingCard title={t("notif.store.digest.title")} desc={t("notif.store.digest.desc")}>
            <fieldset disabled={!mayWrite}>
              <SettingRow label={storeLabel(STORE_KEYS.digest)} desc={storeDesc(STORE_KEYS.digest)} last>
                <select
                  aria-label={storeLabel(STORE_KEYS.digest)}
                  data-testid="notif-digest"
                  value={storeValue(STORE_KEYS.digest, "realtime")}
                  disabled={store.loading}
                  onChange={(event) => store.setValue(STORE_KEYS.digest, event.target.value)}
                  className="rounded-lg border border-border bg-surface px-3 py-1.5 text-[13px]"
                >
                  {DIGEST_OPTIONS.map((option) => (
                    <option key={option} value={option}>
                      {t(`notif.store.digest.${option}`, option)}
                    </option>
                  ))}
                </select>
              </SettingRow>
            </fieldset>
          </SettingCard>

          <div className="flex items-center gap-3">
            <button
              type="button"
              data-testid="notification-store-save"
              disabled={!mayWrite || store.loading || store.saving}
              onClick={() => store.save()}
              className="rounded-lg bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground transition-opacity disabled:opacity-50"
            >
              {t("notif.store.save")}
            </button>
            {!mayWrite ? (
              <p className="text-[12.5px] text-muted-foreground">{t("settings.access.readOnly")}</p>
            ) : null}
            {store.error ? (
              <p role="alert" className="text-[12.5px] text-destructive">
                {store.error}
              </p>
            ) : null}
          </div>
        </div>
      </div>

      <div className="mt-6 space-y-2">
        {busy && (
          <p className="inline-flex items-center gap-2 text-[12.5px] text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            {t("notif.saving")}
          </p>
        )}
        {quiet.active_now && (
          <SettingsNotice tone="info" testId="notif-quiet-active">
            <span className="inline-flex items-center gap-2">
              <BellOff className="h-3.5 w-3.5" />
              {t("notif.quiet.activeNow")}
            </span>
          </SettingsNotice>
        )}
        {error && (
          <SettingsNotice tone="error">{error}</SettingsNotice>
        )}
        {notice && !error && (
          <SettingsNotice tone="success" testId="notif-notice">
            <span className="inline-flex items-center gap-2">
              <Sparkles className="h-3.5 w-3.5" />
              {notice}
            </span>
          </SettingsNotice>
        )}
        <p className="text-[11.5px] leading-relaxed text-muted-foreground">{t("notif.footnote")}</p>
      </div>
    </SettingsShell>
  );
}
