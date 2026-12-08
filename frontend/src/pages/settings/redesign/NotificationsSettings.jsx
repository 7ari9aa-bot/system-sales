/**
 * Notifications (التنبيهات) — redesign.
 *
 * Built on current main's NotificationPreferences + the prototype's sound
 * picker design. Grouped by EVENT, not by channel (second research §4.1):
 * a new WhatsApp order, a size about to run out, the end-of-day summary.
 *
 * Only controls with a backend are rendered:
 * - new WhatsApp order: notifications.order_received
 * - low-stock alert + threshold stepper: notifications.low_stock_alert +
 *   inventory.low_stock_threshold
 * - digest (realtime / hourly / daily summary): notifications.digest_mode
 * - personal channels (email/push) + quiet hours from–to:
 *   PUT /users/me/notification-preferences
 * - store channel masters: notifications.email_enabled / push_enabled
 * - per-channel sounds: NotificationSoundPicker (own component; the
 *   choices are the person's `notifications.sound.*` keys, user scope,
 *   read through `useNotificationSounds` and saved one key at a time)
 * - test buttons that show a real notification (in-page banner + the
 *   channel's tone; the system Notification API when permitted)
 *
 * Deliberately NOT here (no backend key — a client-only toggle would be a
 * dead control): pause-all, "new customer message", "big return needing
 * approval". Those are gaps for the backend, recorded in the build log.
 */
import React from "react";
import { BellOff, Loader2, Mail, Smartphone, Sparkles } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import { SettingsNotice, SettingsTextInput } from "@/components/settings/ui";
import { Switch } from "@/components/ui/switch";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { channelSwitchDisabled } from "@/pages/settings/NotificationPreferences";
import { useRegistryAutosave } from "./useRegistryAutosave";
import { useNotificationSounds } from "@/hooks/useNotificationSounds";
import { SOUND_KEYS } from "@/lib/notificationSounds";
import NotificationSoundPicker, { testNotificationContent } from "./NotificationSoundPicker";

const CHANNEL_ICON = { in_app: BellOff, email: Mail, push: Smartphone };

const CHANNELS = [
  { channel: "in_app", label_key: "notif.channel.inApp", locked: true, enabled: true },
  { channel: "email", label_key: "notif.channel.email", locked: false, enabled: true },
  { channel: "push", label_key: "notif.channel.push", locked: false, enabled: false },
];

const STORE_KEYS = [
  "notifications.email_enabled",
  "notifications.push_enabled",
  "notifications.low_stock_alert",
  "notifications.order_received",
  "notifications.digest_mode",
  "inventory.low_stock_threshold",
];

const DIGEST_OPTIONS = ["realtime", "hourly", "daily"];

/** Write the person's own notification settings. */
export async function saveNotificationPref(apiFn, body) {
  return apiFn("/users/me/notification-preferences", { method: "PUT", body });
}

export function NotificationsSettings() {
  const t = useT();
  const [state, setState] = React.useState(null);
  const [busy, setBusy] = React.useState("");
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [demo, setDemo] = React.useState(null);

  const store = useRegistryAutosave(STORE_KEYS);
  const { canWrite } = useSettingsAccess();
  const mayWrite = canWrite !== false;
  // The person's sound choices: the `notifications.sound.*` keys, user
  // scope — the same hook the live bell uses, so the page and the bell can
  // never disagree about which tone a channel plays.
  const sounds = useNotificationSounds();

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

  async function savePref(field, body) {
    if (busy) return;
    setBusy(field);
    setError("");
    setNotice("");
    try {
      const next = await saveNotificationPref(api, body);
      setState(next);
      setNotice(t("notif.saved"));
    } catch (failure) {
      setError(failure?.message || t("notif.saveFailed"));
    } finally {
      setBusy("");
    }
  }

  async function saveStoreKey(key, value) {
    setError("");
    try {
      await store.saveKey(key, value);
      setNotice(t("notif.saved"));
    } catch (failure) {
      setError(failure?.message || t("notif.saveFailed"));
    }
  }

  /** One sound key, saved at once — the personal pattern, not the store Save button. */
  async function saveSoundChoice(key, value) {
    setError("");
    const ok = await sounds.saveSound(key, value);
    if (ok) setNotice(t("notif.saved"));
    else setError(t("notif.sound.saveFailed"));
  }

  function fireTestNotification(channel) {
    const content = testNotificationContent(channel);
    // The test plays the channel's CURRENT tone — the saved server choice,
    // not a device-local one.
    const source = channel === "ms" ? "messenger" : "whatsapp";
    sounds.preview(sounds.prefs[source]);
    setDemo({ channel, ...content });
    try {
      if (
        typeof window !== "undefined" &&
        typeof window.Notification !== "undefined" &&
        window.Notification.permission === "granted"
      ) {
        new window.Notification(content.title, { body: content.body });
      } else if (
        typeof window !== "undefined" &&
        typeof window.Notification !== "undefined" &&
        window.Notification.permission !== "denied"
      ) {
        void window.Notification.requestPermission().then((perm) => {
          if (perm === "granted") new window.Notification(content.title, { body: content.body });
        });
      }
    } catch {
      // The in-page banner below is the proof the notification arrived;
      // the system Notification is a bonus, never a crash.
    }
    window.setTimeout(() => setDemo((current) => (current?.channel === channel ? null : current)), 5000);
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
  const threshold = Number(store.values["inventory.low_stock_threshold"] ?? 2);
  const lowStockOn = Boolean(store.values["notifications.low_stock_alert"] ?? true);

  function stepThreshold(delta) {
    const next = Math.min(10000, Math.max(0, threshold + delta));
    if (next !== threshold) void saveStoreKey("inventory.low_stock_threshold", next);
  }

  return (
    <SettingsShell title={t("rd.notif.title")} subtitle={t("rd.notif.desc")}>
      {demo && (
        <div
          role="status"
          data-testid="rd-test-notif-banner"
          className="mb-4 flex items-start gap-3 rounded-xl border border-border bg-surface p-3 shadow-sm"
        >
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-primary text-primary-foreground">
            {demo.channel === "ms" ? "M" : "W"}
          </span>
          <span className="min-w-0">
            <span className="block text-[13.5px] font-semibold">{demo.title}</span>
            <span className="block text-[12.5px] text-muted-foreground">{demo.body}</span>
          </span>
          <button
            type="button"
            aria-label={t("ls.close")}
            className="ms-auto grid min-h-11 min-w-11 place-items-center text-muted-foreground"
            onClick={() => setDemo(null)}
          >
            ✕
          </button>
        </div>
      )}

      <div className="mb-1 text-[13px] font-semibold">{t("rd.notif.events.title")}</div>
      <div className="grid border-b border-border xl:grid-cols-2 xl:gap-x-8">
        <SettingRow label={t("rd.notif.events.order")} desc={t("rd.notif.events.order.desc")}>
          <Switch
            aria-label={t("rd.notif.events.order")}
            data-testid="rd-notif-order_received"
            checked={Boolean(store.values["notifications.order_received"] ?? true)}
            disabled={!mayWrite || store.loading || Boolean(store.savingKey)}
            onCheckedChange={(value) => void saveStoreKey("notifications.order_received", value)}
          />
        </SettingRow>
        <SettingRow
          label={t("rd.notif.events.lowStock")}
          desc={t("rd.notif.events.lowStock.desc")}
        >
          <span className="flex items-center gap-2">
            <span className="inline-flex items-center overflow-hidden rounded-lg border border-border">
              <button
                type="button"
                aria-label={t("rd.notif.events.lowStock.less")}
                data-testid="rd-low-stock-less"
                className="h-9 w-9 bg-muted text-[16px]"
                disabled={!mayWrite || store.loading}
                onClick={() => stepThreshold(-1)}
              >
                −
              </button>
              <span data-testid="rd-low-stock-threshold" className="min-w-12 text-center text-[13px] font-semibold">
                {threshold} <small className="font-normal text-muted-foreground">{t("rd.notif.events.lowStock.unit")}</small>
              </span>
              <button
                type="button"
                aria-label={t("rd.notif.events.lowStock.more")}
                data-testid="rd-low-stock-more"
                className="h-9 w-9 bg-muted text-[16px]"
                disabled={!mayWrite || store.loading}
                onClick={() => stepThreshold(1)}
              >
                +
              </button>
            </span>
            <Switch
              aria-label={t("rd.notif.events.lowStock")}
              data-testid="rd-notif-low_stock"
              checked={lowStockOn}
              disabled={!mayWrite || store.loading || Boolean(store.savingKey)}
              onCheckedChange={(value) => void saveStoreKey("notifications.low_stock_alert", value)}
            />
          </span>
        </SettingRow>
        <SettingRow
          label={t("rd.notif.events.digest")}
          desc={t("rd.notif.events.digest.desc")}
          last
        >
          <select
            aria-label={t("rd.notif.events.digest")}
            data-testid="rd-notif-digest"
            value={store.values["notifications.digest_mode"] || "realtime"}
            disabled={!mayWrite || store.loading}
            onChange={(event) => void saveStoreKey("notifications.digest_mode", event.target.value)}
            className="rounded-lg border border-border bg-surface px-3 py-1.5 text-[13px]"
          >
            {DIGEST_OPTIONS.map((option) => (
              <option key={option} value={option}>
                {t(`rd.notif.events.digest.${option}`, option)}
              </option>
            ))}
          </select>
        </SettingRow>
      </div>

      <div className="mb-1 mt-4 text-[13px] font-semibold">{t("rd.notif.channels.title")}</div>
      <div className="grid border-b border-border xl:grid-cols-2 xl:gap-x-8">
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
                  data-testid={`rd-notif-${channel.channel}`}
                  checked={channel.enabled}
                  disabled={channelSwitchDisabled({
                    locked: channel.locked,
                    silent,
                    busy: Boolean(busy),
                    loaded: state != null,
                  })}
                  onCheckedChange={(value) =>
                    void savePref(channel.channel, { [`${channel.channel}_enabled`]: value })
                  }
                />
              </div>
            </SettingRow>
          );
        })}
      </div>

      <div className="mb-1 mt-4 text-[13px] font-semibold">{t("rd.notif.masters.title")}</div>
      <div className="grid border-b border-border xl:grid-cols-2 xl:gap-x-8">
        <SettingRow label={t("rd.notif.masters.email")} desc={t("rd.notif.masters.email.desc")}>
          <Switch
            aria-label={t("rd.notif.masters.email")}
            data-testid="rd-notif-master-email"
            checked={Boolean(store.values["notifications.email_enabled"] ?? false)}
            disabled={!mayWrite || store.loading}
            onCheckedChange={(value) => void saveStoreKey("notifications.email_enabled", value)}
          />
        </SettingRow>
        <SettingRow label={t("rd.notif.masters.push")} desc={t("rd.notif.masters.push.desc")} last>
          <Switch
            aria-label={t("rd.notif.masters.push")}
            data-testid="rd-notif-master-push"
            checked={Boolean(store.values["notifications.push_enabled"] ?? true)}
            disabled={!mayWrite || store.loading}
            onCheckedChange={(value) => void saveStoreKey("notifications.push_enabled", value)}
          />
        </SettingRow>
      </div>
      {!mayWrite && (
        <p className="mt-2 text-[12.5px] text-muted-foreground">{t("settings.access.readOnly")}</p>
      )}

      <div className="mb-1 mt-4 text-[13px] font-semibold">{t("rd.notif.sounds.title")}</div>
      <div data-testid="rd-sound-picker">
        <NotificationSoundPicker
          choices={sounds.prefs}
          onChoiceChange={(channel, toneId) => void saveSoundChoice(SOUND_KEYS[channel], toneId)}
        />
      </div>

      <div className="mb-1 mt-4 text-[13px] font-semibold">{t("rd.notif.quiet.title")}</div>
      <div className="grid border-b border-border xl:grid-cols-2 xl:gap-x-8">
        <SettingRow label={t("notif.quiet.enable")} desc={t("notif.quiet.enable.desc")}>
          <Switch
            aria-label={t("notif.quiet.enable")}
            data-testid="rd-quiet-toggle"
            checked={quietOn}
            disabled={Boolean(busy) || state == null}
            onCheckedChange={(value) =>
              void savePref(
                "quiet",
                value ? { quiet_start: "22:00", quiet_end: "07:00" } : { quiet_start: "", quiet_end: "" }
              )
            }
          />
        </SettingRow>
        <SettingRow label={t("notif.quiet.start")} desc={t("notif.quiet.start.desc")}>
          <SettingsTextInput
            type="time"
            value={quiet.start || "22:00"}
            disabled={!quietOn || Boolean(busy)}
            onChange={(event) => void savePref("quiet-start", { quiet_start: event.target.value, quiet_end: quiet.end })}
            data-testid="rd-quiet-start"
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
            onChange={(event) => void savePref("quiet-end", { quiet_start: quiet.start, quiet_end: event.target.value })}
            data-testid="rd-quiet-end"
            aria-label={t("notif.quiet.end")}
            dir="ltr"
            width="sm"
          />
        </SettingRow>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          data-testid="rd-test-notif-wa"
          onClick={() => fireTestNotification("wa")}
          className="rounded-lg bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground"
        >
          {t("rd.notif.test.wa")}
        </button>
        <button
          type="button"
          data-testid="rd-test-notif-ms"
          onClick={() => fireTestNotification("ms")}
          className="rounded-lg border border-border bg-surface px-4 py-2 text-[13px] font-medium"
        >
          {t("rd.notif.test.ms")}
        </button>
      </div>

      <div className="mt-4 space-y-2">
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
        {error && <SettingsNotice tone="error">{error}</SettingsNotice>}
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

export default NotificationsSettings;
