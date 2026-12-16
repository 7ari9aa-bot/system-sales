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
 * One function, one page (2026-12-16): `section` picks the single
 * function this route renders — events, delivery channels, sounds,
 * quiet hours, or the test. The home page is links only.
 *
 * Deliberately NOT here (no backend key — a client-only toggle would be a
 * dead control): pause-all, "new customer message", "big return needing
 * approval". Those are gaps for the backend, recorded in the build log.
 */
import React from "react";
import { BellOff, Loader2, Mail, Smartphone, Sparkles } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell from "@/components/settings/SettingsShell";
import {
  SettingsFunctionBack,
  SettingsFunctionIndex,
} from "@/components/settings/redesign/SettingsFunctionIndex";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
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
  "notifications.low_stock_alert",
  "notifications.order_received",
  "notifications.digest_mode",
  "inventory.low_stock_threshold",
];

const DIGEST_OPTIONS = ["realtime", "hourly", "daily"];

/** One rail+card section — the same system as every settings page. */
function Card({ title, desc, "data-testid": testId, children }) {
  return (
    <SectionRail title={title} desc={desc} testId={testId}>
      <div className="rs-notif-card-body">{children}</div>
    </SectionRail>
  );
}

function SettingRow({ label, desc, children, last }) {
  return (
    <div className={`rs-dense-row ${last ? "border-b-0" : ""}`}>
      <div className="min-w-0">
        <div className="rs-dense-label">{label}</div>
        {desc && <div className="rs-dense-helper">{desc}</div>}
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function StateWord({ on }) {
  const t = useT();
  return <span className={`rs-state-txt ${on ? "on" : "off"}`}>{on ? t("settings.toggle.on", "مفعّل") : t("settings.toggle.off", "مقفول")}</span>;
}


/** Write the person's own notification settings. */
export async function saveNotificationPref(apiFn, body) {
  return apiFn("/users/me/notification-preferences", { method: "PUT", body });
}

/** Arabic piece count with agreement + space (D26: never "2قطعة").
 * 1 قطعة واحدة، 2 قطعتان، 3–10 قطع، 11+ قطعة. */
export function pieceCountLabel(n, isAr) {
  const count = Number(n) || 0;
  if (!isAr) return `${count} pcs`;
  if (count === 1) return "قطعة واحدة";
  if (count === 2) return "قطعتان";
  if (count >= 3 && count <= 10) return `${count} قطع`;
  return `${count} قطعة`;
}

/** Friendly Arabic/English name for the zone quiet hours are counted in. */
export function quietZoneLabel(zone, t) {
  if (zone === "Africa/Cairo") return t("rd.notif.quiet.zone.cairo");
  if (zone === "Asia/Riyadh") return t("rd.notif.quiet.zone.riyadh");
  if (!zone || zone === "UTC") return t("rd.notif.quiet.zone.utc");
  return zone;
}

/** "22:00" -> "10:00 مساءً" (D25: Arabic صباحًا/مساءً, never raw PM/AM). */
export function formatQuietTime(hhmm, isAr) {
  const match = /^(\d{1,2}):(\d{2})/.exec(String(hhmm || ""));
  if (!match) return "";
  const hour = Number(match[1]);
  const minute = match[2];
  const hour12 = hour % 12 === 0 ? 12 : hour % 12;
  if (!isAr) return `${hour12}:${minute} ${hour >= 12 ? "PM" : "AM"}`;
  const suffix = hour === 12 ? "ظهرًا" : hour >= 12 ? "مساءً" : "صباحًا";
  return `${hour12}:${minute} ${suffix}`;
}

export const NOTIFICATION_SECTIONS = ["index", "events", "delivery", "sounds", "quiet-hours", "test"];

export function NotificationsSettings({ section = "index" } = {}) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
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
      setError(isAr && failure?.message && !/[\u0600-\u06FF]/.test(failure.message) ? t("notif.saveFailed") : failure?.message || t("notif.saveFailed"));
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
      setError(isAr && failure?.message && !/[\u0600-\u06FF]/.test(failure.message) ? t("notif.saveFailed") : failure?.message || t("notif.saveFailed"));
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
    const raw = testNotificationContent(channel);
    const content = isAr ? raw : { title: raw.titleEn, body: raw.bodyEn };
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
      }
      // No permission prompt from a test button: the in-page banner +
      // tone are the test; system notifications only if already granted.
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

  const sectionTitle =
    section === "events"
      ? t("rd.notif.events.title")
      : section === "delivery"
        ? t("rd.notif.channels.title")
        : section === "sounds"
          ? t("rd.notif.sounds.title")
          : section === "quiet-hours"
            ? t("rd.notif.quiet.title")
            : section === "test"
              ? t("rd.notif.test.title")
              : t("rd.notif.title");
  const sectionDesc =
    section === "events"
      ? t("rd.notif.events.railDesc")
      : section === "delivery"
        ? t("rd.notif.channels.railDesc")
        : section === "sounds"
          ? t("rd.notif.sounds.railDesc")
          : section === "quiet-hours"
            ? t("rd.notif.quiet.railDesc")
            : section === "test"
              ? t("rd.notif.test.desc")
              : t("rd.notif.desc");

  return (
    <SettingsShell title={sectionTitle} subtitle={sectionDesc}>
      {section !== "index" && (
        <SettingsFunctionBack
          to="/settings/notifications"
          testId="rd-notif-back"
          label={t("rd.split.back", { title: t("rd.notif.title") })}
        />
      )}
      {section === "index" && (
        <SettingsFunctionIndex
          title={t("rd.notif.functions.title")}
          desc={t("rd.notif.functions.desc")}
          testId="rd-notif-functions"
          items={[
            { to: "/settings/notifications/events", testId: "rd-notif-link-events", label: t("rd.notif.events.title"), desc: t("rd.notif.events.railDesc") },
            { to: "/settings/notifications/delivery", testId: "rd-notif-link-delivery", label: t("rd.notif.channels.title"), desc: t("rd.notif.channels.railDesc") },
            { to: "/settings/notifications/sounds", testId: "rd-notif-link-sounds", label: t("rd.notif.sounds.title"), desc: t("rd.notif.sounds.railDesc") },
            { to: "/settings/notifications/quiet-hours", testId: "rd-notif-link-quiet", label: t("rd.notif.quiet.title"), desc: t("rd.notif.quiet.railDesc") },
            { to: "/settings/notifications/test", testId: "rd-notif-link-test", label: t("rd.notif.test.title"), desc: t("rd.notif.test.desc") },
          ]}
        />
      )}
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

      {section !== "index" && (store.loading || !store.loaded || (state === null && !error)) && (
        <p data-testid="rd-notif-loading" role="status" aria-live="polite" className="flex items-center gap-3 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.data.loading")}
        </p>
      )}
      {section !== "index" && store.error && !store.loaded && (
        <SettingsNotice tone="error">{t("rd.common.loadSettingsError", "تعذّر تحميل الإعدادات — الحفظ مقفل حتى يتم تحميلها.")}</SettingsNotice>
      )}
      {section === "events" && (
      <Card title={t("rd.notif.events.title")} desc={t("rd.notif.events.railDesc")} data-testid="rd-notif-card-events">
      <div>
        <SettingRow label={t("rd.notif.events.order")} desc={t("rd.notif.events.order.desc")}>
          <StateWord on={Boolean(store.values["notifications.order_received"] ?? true)} />
          <Switch
            aria-label={t("rd.notif.events.order")}
            data-testid="rd-notif-order_received"
            checked={Boolean(store.values["notifications.order_received"] ?? true)}
            disabled={!mayWrite || store.loading || !store.loaded || Boolean(store.savingKey)}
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
                disabled={!mayWrite || store.loading || !store.loaded}
                onClick={() => stepThreshold(-1)}
              >
                −
              </button>
              <span data-testid="rd-low-stock-threshold" className="min-w-12 text-center text-[13px] font-semibold">
                {pieceCountLabel(threshold, isAr)}
              </span>
              <button
                type="button"
                aria-label={t("rd.notif.events.lowStock.more")}
                data-testid="rd-low-stock-more"
                className="h-9 w-9 bg-muted text-[16px]"
                disabled={!mayWrite || store.loading || !store.loaded}
                onClick={() => stepThreshold(1)}
              >
                +
              </button>
            </span>
            <StateWord on={lowStockOn} />
            <Switch
              aria-label={t("rd.notif.events.lowStock")}
              data-testid="rd-notif-low_stock"
              checked={lowStockOn}
              disabled={!mayWrite || store.loading || !store.loaded || Boolean(store.savingKey)}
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
            disabled={!mayWrite || store.loading || !store.loaded}
            onChange={(event) => void saveStoreKey("notifications.digest_mode", event.target.value)}
            className="rs-inline-input"
          >
            {DIGEST_OPTIONS.map((option) => (
              <option key={option} value={option}>
                {t(`rd.notif.events.digest.${option}`, option)}
              </option>
            ))}
          </select>
        </SettingRow>
      </div>
      </Card>
      )}

      {/* D25: ONE channels section. The store master and the personal
          switch for the same channel live in the same row, labelled
          «للمحل بأكمله» / «لحسابي», so the two layers can never read as a
          contradiction (email on+disabled here, off over there). */}
      {section === "delivery" && (
      <Card title={t("rd.notif.channels.title")} desc={t("rd.notif.channels.railDesc")} data-testid="rd-notif-card-channels">
      <div>
        {channels.map((channel, index) => {
          const Icon = CHANNEL_ICON[channel.channel] || BellOff;
          // Push has no delivery path yet (no service worker / token
          // registration): no master switch to sell, personal switch
          // honest-disabled below with the reason in the row desc.
          const masterKey = channel.channel === "email" ? "notifications.email_enabled" : null;
          const masterOn = masterKey
            ? Boolean(store.values[masterKey] ?? workspace[channel.channel] ?? channel.channel === "push")
            : true;
          const silent = Boolean(masterKey) && !masterOn;
          return (
            <SettingRow
              key={channel.channel}
              label={t(channel.label_key)}
              desc={
                channel.channel === "push"
                  ? t("rd.notif.channels.pushUnavailable", "تنبيهات المتصفح غير متاحة بعد — لا يوجد تسجيل أجهزة يعمل حاليًا، فالمفتاح مقفل حتى يتم توصيله.")
                  : channel.locked
                    ? t("notif.channel.inApp.desc")
                    : silent
                      ? t("rd.notif.channels.storeOff")
                      : t(`notif.channel.${channel.channel}.desc`)
              }
              last={index === channels.length - 1}
            >
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <Icon className="h-4 w-4 text-muted-foreground" />
                {masterKey && (
                  <span className="flex items-center gap-2">
                    <span className="text-[12px] text-muted-foreground">
                      {t("rd.notif.channels.scopeStore")}
                    </span>
                    <StateWord on={masterOn} />
                    <Switch
                      aria-label={`${t(channel.label_key)} — ${t("rd.notif.channels.scopeStore")}`}
                      data-testid={`rd-notif-master-${channel.channel}`}
                      checked={masterOn}
                      disabled={!mayWrite || store.loading || !store.loaded || Boolean(store.savingKey)}
                      onCheckedChange={(value) => void saveStoreKey(masterKey, value)}
                    />
                  </span>
                )}
                <span className="flex items-center gap-2">
                  {!channel.locked && (
                    <span className="text-[12px] text-muted-foreground">
                      {t("rd.notif.channels.scopeMe")}
                    </span>
                  )}
                  {channel.channel === "push" ? <span className="rs-state-txt off">{t("rd.notif.channels.pushOff", "غير متاحة")}</span> : <StateWord on={channel.enabled} />}
                  <Switch
                    aria-label={`${t(channel.label_key)} — ${t("rd.notif.channels.scopeMe")}`}
                    data-testid={`rd-notif-${channel.channel}`}
                    checked={channel.channel === "push" ? false : channel.enabled}
                    disabled={channel.channel === "push" || channelSwitchDisabled({
                      locked: channel.locked,
                      silent,
                      busy: Boolean(busy),
                      loaded: state != null,
                    })}
                    onCheckedChange={(value) =>
                      void savePref(channel.channel, { [`${channel.channel}_enabled`]: value })
                    }
                  />
                </span>
              </div>
            </SettingRow>
          );
        })}
      </div>
      {!mayWrite && (
        <p className="rs-card-foot">{t("rd.notif.channels.readOnlyStore")}</p>
      )}
      </Card>
      )}

      {section === "sounds" && (
      <Card title={t("rd.notif.sounds.title")} desc={t("rd.notif.sounds.railDesc")} data-testid="rd-notif-card-sounds">
      <div data-testid="rd-sound-picker">
        <NotificationSoundPicker
          choices={sounds.prefs}
          onChoiceChange={(channel, toneId) => void saveSoundChoice(SOUND_KEYS[channel], toneId)}
        />
      </div>
      <p data-testid="rd-sounds-honest-note" className="rs-card-foot">
        {t("rd.notif.sounds.honest")}
      </p>
      </Card>
      )}

      {section === "quiet-hours" && (
      <Card title={t("rd.notif.quiet.title")} desc={t("rd.notif.quiet.railDesc")} data-testid="rd-notif-card-quiet">
      <div data-testid="rd-quiet-line" className="rs-row">
        <span className="rs-row-label">
          <span className="rs-row-label-text">{t("notif.quiet.enable")}</span>
          <span className="rs-row-helper">{t("notif.quiet.enable.desc")}</span>
        </span>
        <span className="flex items-center gap-2">
          <StateWord on={quietOn} />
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
        </span>
        <span className="flex items-center gap-2">
          <SettingsTextInput
            type="time"
            value={quiet.start || "22:00"}
            disabled={!quietOn || Boolean(busy)}
            onChange={(event) => void savePref("quiet-start", { quiet_start: event.target.value, quiet_end: quiet.end })}
            data-testid="rd-quiet-start"
            aria-label={t("notif.quiet.start")}
            dir="ltr"
            width="sm"
            className="rs-inline-input-sm"
          />
          <span aria-hidden="true" className="text-muted-foreground">–</span>
          <SettingsTextInput
            type="time"
            value={quiet.end || "07:00"}
            disabled={!quietOn || Boolean(busy)}
            onChange={(event) => void savePref("quiet-end", { quiet_start: quiet.start, quiet_end: event.target.value })}
            data-testid="rd-quiet-end"
            aria-label={t("notif.quiet.end")}
            dir="ltr"
            width="sm"
            className="rs-inline-input-sm"
          />
        </span>
        <span className="text-[12px] text-muted-foreground">
          {t("rd.notif.quiet.line", {
            start: formatQuietTime(quiet.start || "22:00", isAr),
            end: formatQuietTime(quiet.end || "07:00", isAr),
            zone: quietZoneLabel(state?.timezone, t),
          })}
        </span>
      </div>
            </Card>
      )}

      {section === "test" && (
      <Card title={t("rd.notif.test.title")} desc={t("rd.notif.test.desc")} data-testid="rd-notif-card-test">
      <div className="rs-row">
        <p className="min-w-0 flex-[1_1_220px] text-[12.5px] leading-relaxed text-muted-foreground">{t("rd.notif.test.desc")}</p>
        <button
          type="button"
          data-testid="rd-test-notif-wa"
          onClick={() => fireTestNotification("wa")}
          className="rs-btn rs-btn-primary"
        >
          {t("rd.notif.test.wa")}
        </button>
        <button
          type="button"
          data-testid="rd-test-notif-ms"
          onClick={() => fireTestNotification("ms")}
          className="rs-btn rs-btn-ghost"
        >
          {t("rd.notif.test.ms")}
        </button>
      </div>
      </Card>
      )}

      {section !== "index" && (
      <div className="mt-4 space-y-2">
        {busy && (
          <p className="inline-flex items-center gap-2 text-[12.5px] text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            {t("notif.saving")}
          </p>
        )}
        {quiet.active_now && (
          <SettingsNotice tone="info" data-testid="notif-quiet-active">
            <span className="inline-flex items-center gap-2">
              <BellOff className="h-3.5 w-3.5" />
              {t("notif.quiet.activeNow")}
            </span>
          </SettingsNotice>
        )}
        {error && <SettingsNotice tone="error">{error}</SettingsNotice>}
        {notice && !error && (
          <SettingsNotice tone="success" data-testid="notif-notice">
            <span className="inline-flex items-center gap-2">
              <Sparkles className="h-3.5 w-3.5" />
              {notice}
            </span>
          </SettingsNotice>
        )}
        <p className="text-[11.5px] leading-relaxed text-muted-foreground">{t("notif.footnote")}</p>
      </div>
      )}
    </SettingsShell>
  );
}

export default NotificationsSettings;
