/**
 * Channels & messages (القنوات والرسائل) — redesign.
 *
 * Dense rows, no cards. One row per channel: connection state (read-only
 * context, next to the action that decides it) + Connect/Disconnect. The
 * OAuth connect flow is exactly as-is (useChannelConnect); a Disconnect that
 * actually works is what makes a wrong early setup reversible (Meta's
 * failure mode was the opposite).
 *
 * The 5 DEAD manual credential fields are gone (Facebook Page ID + token,
 * Instagram account ID + token, Messenger token — the manual form could
 * never open for those channels; the OAuth button renders instead). The
 * manual form opens only for Telegram (bot token) and Webchat (read-only
 * public key + copy).
 *
 * Greeting: the ONLY greeting backend is Messenger's
 * (GET /messenger/profile + PUT /messenger/profile/greeting, Meta-first,
 * ≤160 chars). There is no general greeting, no away message and no stored
 * quick-replies list on the backend, so none of those is rendered — a row
 * with no reader would be a dead control.
 */
import React from "react";
import { Copy, LinkIcon, Loader2, ShieldCheck, Unplug } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { useRealChannels } from "@/hooks/useRealData";
import { useChannelConnect } from "@/pages/settings/channels/useChannelConnect";
import {
  ATTENTION_STATES,
  META_OAUTH_CHANNELS,
  connectingHint,
  friendlyChannelError,
  tokenExpiryRelative,
} from "@/pages/settings/channels/channelHelpers";
import ChannelDiagnostics from "@/pages/settings/ChannelDiagnostics";
import FacebookRelinkNotice, { facebookNeedsRelink } from "@/pages/settings/FacebookRelinkNotice";
import MetaPageChoiceDialog from "@/pages/settings/MetaPageChoiceDialog";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import { SettingsButton, SettingsTextInput, SettingsNotice, Field } from "@/components/settings/ui";
import ChannelIcon from "@/components/dashboard/ChannelIcon";
import { Badge } from "@/components/dashboard/ui";

/** Meta's stored greeting: the profile answer carries it as a one-item
 * [{locale, text}] list; tolerate the plain-object shape too. */
export async function loadMessengerGreeting(apiFn) {
  const res = await apiFn("/messenger/profile");
  const greeting = res?.settings?.greeting;
  if (Array.isArray(greeting)) return String(greeting[0]?.text || "");
  if (greeting && typeof greeting === "object") return String(greeting.text || "");
  return "";
}

/** Write the Messenger greeting (Meta answers first; the row changes only
 * after Meta accepts it). */
export async function saveMessengerGreeting(apiFn, text) {
  await apiFn("/messenger/profile/greeting", {
    method: "PUT",
    body: { text, locale: "default" },
  });
}

export function ChannelsSettings({ openChannel } = {}) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { channels, loading, error, reload } = useRealChannels();
  const {
    metaConnecting,
    instagramMethod,
    setInstagramMethod,
    connectingMs,
    whatsappSdkLoading,
    pageChoice,
    pageChoiceBusy,
    pageChoiceError,
    choosePage,
    cancelPageChoice,
    notice,
    setNotice,
    formError,
    setFormError,
    handleConnect,
  } = useChannelConnect({ isAr, reload });

  const [editingId, setEditingId] = React.useState(openChannel || "");
  const [values, setValues] = React.useState({});
  const [saving, setSaving] = React.useState(false);
  const [verifyingId, setVerifyingId] = React.useState("");
  const [copiedTarget, setCopiedTarget] = React.useState("");

  // Messenger greeting (the only real greeting).
  const messenger = channels.find((c) => c.id === "messenger");
  const [greeting, setGreeting] = React.useState("");
  const [greetingLoaded, setGreetingLoaded] = React.useState(false);
  const [greetingError, setGreetingError] = React.useState("");
  const [greetingSaving, setGreetingSaving] = React.useState(false);
  const [greetingSaved, setGreetingSaved] = React.useState(false);

  const messengerConnected = Boolean(messenger?.connected);
  React.useEffect(() => {
    // D23: never ask the backend for a greeting we know cannot exist — that
    // is where the red English "Messenger is not connected" came from. The
    // section below explains in Arabic what to do instead.
    if (!messengerConnected) {
      setGreetingLoaded(true);
      setGreetingError("");
      return undefined;
    }
    let alive = true;
    loadMessengerGreeting(api)
      .then((text) => {
        if (alive) {
          setGreeting(text);
          setGreetingLoaded(true);
        }
      })
      .catch((err) => {
        if (alive) {
          setGreetingError(friendlyChannelError(err?.message, isAr));
          setGreetingLoaded(true);
        }
      });
    return () => {
      alive = false;
    };
  }, [messengerConnected, isAr]);

  async function saveGreeting() {
    if (greetingSaving || !greetingLoaded || !messenger?.connected) return;
    setGreetingSaving(true);
    setGreetingError("");
    setGreetingSaved(false);
    try {
      await saveMessengerGreeting(api, greeting);
      setGreetingSaved(true);
    } catch (err) {
      setGreetingError(friendlyChannelError(err?.message, isAr) || t("channels.saveFailed"));
    } finally {
      setGreetingSaving(false);
    }
  }

  function openConnection(channel) {
    setFormError("");
    setNotice("");
    setCopiedTarget("");
    setEditingId(channel.id);
    setValues(channel.id === "webchat" ? { public_key: channel.publicKey || "" } : {});
  }

  function closeConnection() {
    if (saving) return;
    setEditingId("");
    setValues({});
    setFormError("");
  }

  /** The manual form exists only for Telegram. Webchat's key is read-only;
   * Facebook / Instagram / Messenger never open this form (OAuth instead). */
  async function saveConnection(event) {
    event.preventDefault();
    const editing = channels.find((c) => c.id === editingId);
    if (!editing || editing.id !== "telegram" || editing.status === "disabled") return;
    const botToken = String(values.bot_token || "").trim();
    if (!botToken) {
      setFormError(t("channels.saveFailed"));
      return;
    }
    setSaving(true);
    setFormError("");
    setNotice("");
    try {
      await api("/integrations/connect", {
        method: "POST",
        body: { provider: "telegram", credentials: { bot_token: botToken }, config: {} },
      });
      setEditingId("");
      setValues({});
      await reload();
      setNotice(t("channels.saved"));
    } catch (saveError) {
      setFormError(friendlyChannelError(saveError?.message, isAr) || t("channels.saveFailed"));
      void reload().catch(() => {});
    } finally {
      setSaving(false);
    }
  }

  async function disconnectConnection(channel) {
    if (!channel.integrationId || saving) return;
    if (!window.confirm(t("channels.disconnectConfirm", { channel: t(`channel.${channel.id}`) }))) return;
    setSaving(true);
    setFormError("");
    setNotice("");
    try {
      await api(`/integrations/${encodeURIComponent(channel.integrationId)}/disconnect`, {
        method: "POST",
        body: { confirm: true },
      });
      await reload();
      setNotice(t("channels.disconnected"));
    } catch (err) {
      setFormError(friendlyChannelError(err?.message, isAr) || t("channels.disconnectFailed"));
    } finally {
      setSaving(false);
    }
  }

  async function verifyConnection(channel) {
    if (!channel.integrationId || verifyingId) return;
    setVerifyingId(channel.id);
    setFormError("");
    setNotice("");
    try {
      const result = await api(`/integrations/${encodeURIComponent(channel.integrationId)}/verify`, {
        method: "POST",
      });
      await reload();
      setNotice(
        result.credentials_verified
          ? t("channels.verifyOk")
          : friendlyChannelError(result.message, isAr) || t("channels.verifyRejected")
      );
    } catch (verifyError) {
      setFormError(friendlyChannelError(verifyError?.message, isAr) || t("channels.verifyFailed"));
    } finally {
      setVerifyingId("");
    }
  }

  async function copyValue(value, target) {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopiedTarget(target);
      setFormError("");
    } catch {
      setFormError(t("channels.copyFailed"));
    }
  }

  function statusFor(channel) {
    if (channel.connected) return t("channels.connected");
    if (
      channel.integrationId &&
      ["active", "connected"].includes(channel.status) &&
      !channel.credentialsVerified
    ) {
      return t("channels.status.verificationRequired");
    }
    if (["pending", "connecting"].includes(channel.status)) return t("channels.status.connecting");
    if (ATTENTION_STATES.has(channel.status)) return t("channels.needsAttention");
    if (channel.status === "disabled") return t("channels.status.disabled");
    return t("channels.notConnected");
  }

  function webhookStatusFor(channel) {
    const statuses = {
      ready: t("channels.webhook.ready"),
      receiving: t("channels.webhook.receiving"),
      awaiting_first_event: t("channels.webhook.awaitingFirst"),
      server_setup_required: t("channels.webhook.serverSetup"),
    };
    return statuses[channel.webhookStatus] || "";
  }

  function hasOneClickConnect(channel) {
    return channel.id === "whatsapp" || META_OAUTH_CHANNELS.has(channel.id);
  }

  const editing = channels.find((channel) => channel.id === editingId) || null;

  return (
    <SettingsShell title={t("rd.channels.title")} subtitle={t("rd.channels.desc")}>
      {pageChoice ? (
        <MetaPageChoiceDialog
          choice={pageChoice}
          busy={pageChoiceBusy}
          error={pageChoiceError}
          onChoose={choosePage}
          onCancel={cancelPageChoice}
        />
      ) : null}
      {error && <SettingsNotice tone="error" className="mb-3">{friendlyChannelError(error, isAr)}</SettingsNotice>}
      {formError && !editingId && <SettingsNotice tone="error" className="mb-3">{formError}</SettingsNotice>}
      {notice && <SettingsNotice tone="success" className="mb-3">{notice}</SettingsNotice>}
      {metaConnecting && (
        <SettingsNotice tone="info" className="mb-3">
          <span className="flex items-start gap-2">
            <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
            <span>
              {t("channels.metaConnecting", { channel: t(`channel.${metaConnecting}`) })}
              {connectingHint(connectingMs, metaConnecting, isAr) && (
                <span className="mt-1 block text-[var(--st-warning)]" data-testid="connecting-hint">
                  {connectingHint(connectingMs, metaConnecting, isAr)}
                </span>
              )}
            </span>
          </span>
        </SettingsNotice>
      )}

      {loading && channels.length === 0 ? (
        <div className="py-8 text-center text-[13px] text-muted-foreground">{t("channels.loading")}</div>
      ) : (
        <div className="divide-y divide-border border-b border-border">
          {channels.map((channel) => {
            const status = statusFor(channel);
            const needsAttention = ATTENTION_STATES.has(channel.status);
            const needsVerification =
              channel.integrationId &&
              ["active", "connected"].includes(channel.status) &&
              !channel.credentialsVerified;
            const needsRelink = facebookNeedsRelink(channel);
            const terminal = channel.status === "disabled";
            const isConnected = channel.connected || channel.webhookStatus === "receiving";
            const isConnecting = metaConnecting === channel.id;
            const localizedChannelName = t(`channel.${channel.id}`);
            return (
              <div key={channel.id} data-testid={`rd-channel-${channel.id}`} className="py-3.5 first:pt-1 last:pb-1">
                <div className="flex flex-wrap items-center gap-3" style={{ direction: isAr ? "rtl" : "ltr" }}>
                  <ChannelIcon channel={channel.id} />
                  <div className="min-w-0 flex-1">
                    <div className="text-[13.5px] font-medium">{localizedChannelName}</div>
                    <div className="text-[12px] text-muted-foreground">
                      {t(`rd.channels.explain.${channel.id}`, "")}
                    </div>
                    {channel.displayName && channel.displayName !== localizedChannelName && (
                      <div className="text-[11px] text-muted-foreground">{channel.displayName}</div>
                    )}
                    {(channel.tokenState === "expiring_soon" || channel.tokenState === "expired") && (
                      <div
                        data-testid={`token-expiry-${channel.id}`}
                        className={`mt-1 text-[11px] font-medium ${channel.tokenState === "expired" ? "text-destructive" : "text-[var(--st-warning)]"}`}
                      >
                        {channel.tokenState === "expired"
                          ? t("channels.tokenExpired")
                          : t("channels.tokenExpiringSoon")}
                        {channel.tokenExpiresAt &&
                          ` · ${tokenExpiryRelative(channel.tokenExpiresAt, isAr)} (${new Intl.DateTimeFormat(isAr ? "ar-EG" : "en", { dateStyle: "medium" }).format(new Date(channel.tokenExpiresAt))})`}
                      </div>
                    )}
                    <FacebookRelinkNotice channel={channel} />
                    <ChannelDiagnostics channel={channel} isAr={isAr} />
                    {channel.integrationId && (
                      <div className="mt-1 text-[11px] text-muted-foreground">
                        {webhookStatusFor(channel)}
                        {channel.lastWebhookAt &&
                          ` · ${new Intl.DateTimeFormat(isAr ? "ar-EG" : "en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(channel.lastWebhookAt))}`}
                      </div>
                    )}
                  </div>
                  <Badge tone={needsRelink ? "warning" : isConnected ? "success" : needsAttention || needsVerification ? "warning" : "muted"}>
                    {needsRelink ? t("channels.needsPermissions") : status}
                  </Badge>
                  {terminal ? (
                    <span className="text-[11px] text-muted-foreground">{t("channels.terminal")}</span>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2">
                      {channel.integrationId && (
                        <SettingsButton
                          type="button"
                          variant="secondary"
                          size="sm"
                          onClick={() => verifyConnection(channel)}
                          disabled={saving || Boolean(verifyingId)}
                        >
                          {verifyingId === channel.id ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <ShieldCheck className="h-3.5 w-3.5" />
                          )}
                          {t("channels.verify")}
                        </SettingsButton>
                      )}
                      {channel.publicKey && (
                        <SettingsButton
                          type="button"
                          variant="secondary"
                          size="sm"
                          onClick={() => copyValue(channel.publicKey, channel.id)}
                        >
                          <Copy className="h-3.5 w-3.5" />
                          {copiedTarget === channel.id
                            ? t("channels.copied")
                            : t("channels.copyWidgetKey")}
                        </SettingsButton>
                      )}
                      {channel.integrationId && channel.status !== "disconnected" && (
                        <SettingsButton
                          type="button"
                          variant="danger"
                          size="sm"
                          data-testid={`rd-disconnect-${channel.id}`}
                          onClick={() => disconnectConnection(channel)}
                          disabled={saving}
                          title={t("channels.disconnect")}
                        >
                          <Unplug className="h-3.5 w-3.5" />
                          {t("channels.disconnect")}
                        </SettingsButton>
                      )}
                      {channel.id === "whatsapp" && !isConnected && (
                        <p className="max-w-md text-[11px] leading-5 text-[var(--st-text-muted)]" data-testid="whatsapp-coexistence-note">
                          {t("channels.whatsapp.coexistence")}
                        </p>
                      )}
                      {channel.id === "instagram" && !isConnected && (
                        <fieldset className="flex flex-col gap-1 text-[11px] text-[var(--st-text-muted)]" data-testid="instagram-method">
                          <legend className="sr-only">{t("channels.instagram.method")}</legend>
                          <label className="flex items-center gap-1.5">
                            <input type="radio" name="instagram-method" value="login" checked={instagramMethod === "login"} onChange={() => setInstagramMethod("login")} />
                            {t("channels.instagram.login")}
                          </label>
                          <label className="flex items-center gap-1.5">
                            <input type="radio" name="instagram-method" value="facebook" checked={instagramMethod === "facebook"} onChange={() => setInstagramMethod("facebook")} />
                            {t("channels.instagram.facebook")}
                          </label>
                        </fieldset>
                      )}
                      {hasOneClickConnect(channel) ? (
                        <SettingsButton
                          type="button"
                          variant="primary"
                          size="sm"
                          data-testid={`rd-connect-${channel.id}`}
                          onClick={() => handleConnect(channel)}
                          disabled={saving || Boolean(metaConnecting) || (channel.id === "whatsapp" && whatsappSdkLoading)}
                        >
                          {isConnecting || (channel.id === "whatsapp" && whatsappSdkLoading) ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <LinkIcon className="h-3.5 w-3.5" />
                          )}
                          {isConnecting
                            ? t("channels.connecting")
                            : channel.id === "whatsapp" && whatsappSdkLoading
                              ? t("channels.preparingWhatsapp")
                              : channel.connected || needsAttention || needsVerification || needsRelink
                                ? t("channels.reconnect")
                                : t("channels.connect")}
                        </SettingsButton>
                      ) : (
                        <SettingsButton
                          type="button"
                          variant="primary"
                          size="sm"
                          data-testid={`rd-connect-${channel.id}`}
                          onClick={() => (editingId === channel.id ? closeConnection() : openConnection(channel))}
                          disabled={saving}
                        >
                          {editingId === channel.id ? <Unplug className="h-3.5 w-3.5" /> : <LinkIcon className="h-3.5 w-3.5" />}
                          {editingId === channel.id
                            ? t("ls.cancel")
                            : channel.connected || needsAttention || needsVerification
                              ? t("channels.reconnect")
                              : t("channels.connect")}
                        </SettingsButton>
                      )}
                    </div>
                  )}
                </div>

                {editingId === channel.id && channel.id === "telegram" && (
                  <form onSubmit={saveConnection} className="mt-3 grid gap-3 border-t border-[var(--st-border)] pt-3 sm:grid-cols-2" style={{ direction: isAr ? "rtl" : "ltr" }}>
                    <Field label={t("rd.channels.telegramToken")} htmlFor="bot_token">
                      <SettingsTextInput
                        id="bot_token"
                        name="bot_token"
                        type="password"
                        required
                        autoComplete="new-password"
                        value={values.bot_token || ""}
                        onChange={(event) => setValues((current) => ({ ...current, bot_token: event.target.value }))}
                        dir="ltr"
                      />
                    </Field>
                    <div className="flex items-start gap-2 text-[11px] leading-relaxed text-[var(--st-text-muted)] sm:col-span-2">
                      <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--st-accent)]" />
                      <span>{t("channels.credentialsNote")}</span>
                    </div>
                    {formError && <SettingsNotice tone="error" className="sm:col-span-2">{formError}</SettingsNotice>}
                    <div className="flex justify-end gap-2 sm:col-span-2">
                      <SettingsButton type="button" variant="secondary" size="sm" onClick={closeConnection} disabled={saving}>
                        {t("ls.cancel")}
                      </SettingsButton>
                      <SettingsButton type="submit" variant="primary" size="sm" disabled={saving}>
                        {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                        {saving ? t("channels.saving") : t("channels.saveConnect")}
                      </SettingsButton>
                    </div>
                  </form>
                )}

                {editingId === channel.id && channel.id === "webchat" && (
                  <div className="mt-3 border-t border-[var(--st-border)] pt-3" style={{ direction: isAr ? "rtl" : "ltr" }}>
                    <Field label={t("channels.webchatKey")} htmlFor="webchat-public-key">
                      <div className="flex gap-2">
                        <SettingsTextInput
                          id="webchat-public-key"
                          value={values.public_key || editing.publicKey || ""}
                          readOnly
                          dir="ltr"
                          className="min-w-0 flex-1 font-mono text-[12px]"
                        />
                        <SettingsButton type="button" variant="secondary" size="sm" onClick={() => copyValue(values.public_key || editing.publicKey, "webchat-form")} disabled={!values.public_key && !editing.publicKey}>
                          <Copy className="h-3.5 w-3.5" />
                          {copiedTarget === "webchat-form" ? t("channels.copied") : t("channels.copy")}
                        </SettingsButton>
                      </div>
                    </Field>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-[var(--st-text-muted)]">
                      {t("channels.webchatKey.desc")}
                    </p>
                    <div className="mt-2 flex justify-end">
                      <SettingsButton type="button" variant="secondary" size="sm" onClick={closeConnection}>
                        {t("ls.cancel")}
                      </SettingsButton>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <p className="mt-3 text-[11.5px] leading-relaxed text-[var(--st-text-muted)]">{t("channels.footer")}</p>

      <div className="mt-6 border-t border-border pt-5">
        <div className="mb-2 text-[13px] font-semibold">{t("rd.channels.greeting.title")}</div>
        <SettingRow
          label={t("rd.channels.greeting.label")}
          desc={t("rd.channels.greeting.desc")}
          last
        >
          <div className="flex w-full flex-col gap-2 sm:w-auto">
            <textarea
              aria-label={t("rd.channels.greeting.label")}
              data-testid="rd-greeting-text"
              value={greeting}
              maxLength={160}
              rows={3}
              disabled={!greetingLoaded || greetingSaving || !messenger?.connected}
              onChange={(event) => {
                setGreeting(event.target.value);
                setGreetingSaved(false);
              }}
              onBlur={() => void saveGreeting()}
              placeholder={t("rd.channels.greeting.placeholder")}
              className="min-h-16 w-full min-w-64 rounded-lg border border-border bg-surface px-3 py-2 text-[13px] placeholder:italic placeholder:text-muted-foreground/70 sm:w-80"
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-muted-foreground">
                {greeting.length}/160
              </span>
              {greetingSaved && (
                <span className="text-[12px] font-medium text-[var(--st-success)]">✓ {t("rd.saved")}</span>
              )}
              {greetingSaving && (
                <span className="text-[12px] text-muted-foreground">{t("notif.saving")}</span>
              )}
            </div>
            {greetingError && (
              <SettingsNotice tone="error">{greetingError}</SettingsNotice>
            )}
            {!messenger?.connected && (
              <p className="text-[12px] leading-relaxed text-muted-foreground">
                {t("rd.channels.greeting.needsMessenger")}
              </p>
            )}
          </div>
        </SettingRow>
        {/* The greeting autosaves on blur (quiet "✓ تم الحفظ") — no save
            button: a text field that needs a button is the pattern the
            research rejects for low-stakes text. */}
      </div>

      {/* D24: no stored quick-replies backend exists (only per-message
          quick-reply buttons in the inbox), so no fake management UI —
          an honest note the settings search can land on. */}
      <div className="mt-6 border-t border-border pt-5" data-testid="rd-quick-replies-note">
        <div className="mb-2 text-[13px] font-semibold">{t("rd.channels.quickReplies.title")}</div>
        <p className="text-[12.5px] leading-relaxed text-muted-foreground">
          {t("rd.channels.quickReplies.desc")}
        </p>
      </div>
    </SettingsShell>
  );
}

export default ChannelsSettings;
