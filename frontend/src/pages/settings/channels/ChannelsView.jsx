/**
 * The channels screen's markup: one row per channel, its connect state and the manual
 * credential form. Extracted from ChannelsSettings unchanged — the page owns state and
 * handlers, this file owns what the owner sees.
 */
import React from "react";
import { Copy, LinkIcon, Loader2, ShieldCheck, Unplug } from "lucide-react";
import { Link } from "react-router-dom";
import ChannelDiagnostics from "@/pages/settings/ChannelDiagnostics";
import FacebookRelinkNotice, { facebookNeedsRelink } from "@/pages/settings/FacebookRelinkNotice";
import MetaPageChoiceDialog from "@/pages/settings/MetaPageChoiceDialog";
import SettingsShell, { SettingCard } from "@/components/settings/SettingsShell";
import { SettingsButton, SettingsNotice, SettingsTextInput, Field } from "@/components/settings/ui";
import ChannelIcon from "@/components/dashboard/ChannelIcon";
import WhatsAppSyncCard from "@/components/settings/WhatsAppSyncCard";
import { Badge } from "@/components/dashboard/ui";
import {
  ATTENTION_STATES,
  CONNECTION_FIELDS,
  connectingHint,
  tokenExpiryRelative,
} from "@/pages/settings/channels/channelHelpers";

export default function ChannelsView({ s }) {
  const {
    t,
    isAr,
    channelId,
    channels,
    loading,
    error,
    unknownChannel,
    pageChoice,
    pageChoiceBusy,
    pageChoiceError,
    choosePage,
    cancelPageChoice,
    formError,
    notice,
    metaConnecting,
    connectingMs,
    editingId,
    editing,
    values,
    setValues,
    saving,
    verifyingId,
    instagramMethod,
    setInstagramMethod,
    whatsappMethod,
    setWhatsappMethod,
    statusFor,
    webhookStatusFor,
    hasOneClickConnect,
    handleConnect,
    openConnection,
    closeConnection,
    saveConnection,
    disconnectConnection,
    verifyConnection,
    copyValue,
    copiedTarget,
    whatsappSdkLoading,
  } = s;

  return (
    <SettingsShell title={t("channels.title")} subtitle={t("channels.subtitle")}>
      {pageChoice ? (
        <MetaPageChoiceDialog
          choice={pageChoice}
          busy={pageChoiceBusy}
          error={pageChoiceError}
          onChoose={choosePage}
          onCancel={cancelPageChoice}
        />
      ) : null}
      <SettingCard>
        {channelId && (
          <Link
            to="/settings/channels"
            className="mb-3 inline-flex items-center gap-1 text-[12px] font-medium text-primary hover:underline"
          >
            {t("channels.all")}
          </Link>
        )}
        {unknownChannel && (
          <SettingsNotice tone="error" className="mb-3">
            {t("channels.unknown")}
          </SettingsNotice>
        )}
        {error && <SettingsNotice tone="error" className="mb-3">{error}</SettingsNotice>}
        {formError && !editingId && <SettingsNotice tone="error" className="mb-3">{formError}</SettingsNotice>}
        {notice && <SettingsNotice tone="success" className="mb-3">{notice}</SettingsNotice>}
        {metaConnecting && <SettingsNotice tone="info" className="mb-3">
          <span className="flex items-start gap-2">
            <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
            <span>{t("channels.metaConnecting", { channel: t(`channel.${metaConnecting}`) })}
              {connectingHint(connectingMs, metaConnecting, isAr) && <span className="mt-1 block text-[var(--st-warning)]" data-testid="connecting-hint">{connectingHint(connectingMs, metaConnecting, isAr)}</span>}</span>
          </span>
        </SettingsNotice>}

        {loading && channels.length === 0 ? (
          <div className="py-8 text-center text-[13px] text-muted-foreground">{t("channels.loading")}</div>
        ) : (
          <div className="divide-y divide-border">
            {channels.map((channel) => {
              const status = statusFor(channel);
              const needsAttention = ATTENTION_STATES.has(channel.status);
              const needsVerification = channel.integrationId && ["active", "connected"].includes(channel.status) && !channel.credentialsVerified;
              const needsRelink = facebookNeedsRelink(channel);
              const terminal = channel.status === "disabled";
              const fields = CONNECTION_FIELDS[channel.id];
              const isConnected = channel.connected || channel.webhookStatus === "receiving";
              const isConnecting = metaConnecting === channel.id;
              const localizedChannelName = t(`channel.${channel.id}`);
              const displayName = channel.id === "webchat" && channel.displayName?.trim().toLowerCase() === "website chat"
                ? localizedChannelName
                : channel.displayName?.trim();

              return (
                <div key={channel.id} data-testid={`channel-${channel.id}`} className="py-3.5 first:pt-1 last:pb-1">
                  {/* Main channel row — RTL aligned */}
                  <div className="flex flex-wrap items-center gap-3" style={{ direction: isAr ? "rtl" : "ltr" }}>
                    <ChannelIcon channel={channel.id} />
                    <div className="min-w-0 flex-1">
                      <div className="text-[13.5px] font-medium">
                        {channelId ? (
                          localizedChannelName
                        ) : (
                          <Link to={`/settings/channels/${channel.id}`} className="hover:underline">
                            {localizedChannelName}
                          </Link>
                        )}
                      </div>
                      <div className="text-[12px] text-muted-foreground">{status}</div>
                      {displayName && displayName !== localizedChannelName && <div className="text-[11px] text-muted-foreground">{displayName}</div>}
                      {/* A dying provider token is the one failure the owner can
                          still prevent: Meta's long-lived tokens last ~60 days,
                          and the first sign used to be a failed send. */}
                      {(channel.tokenState === "expiring_soon" || channel.tokenState === "expired") && (
                        <div
                          data-testid={`token-expiry-${channel.id}`}
                          className={`mt-1 text-[11px] font-medium ${channel.tokenState === "expired" ? "text-destructive" : "text-[var(--st-warning)]"}`}
                        >
                          {channel.tokenState === "expired"
                            ? t("channels.tokenExpired")
                            : t("channels.tokenExpiringSoon")}
                          {channel.tokenExpiresAt && ` · ${tokenExpiryRelative(channel.tokenExpiresAt, isAr)} (${new Intl.DateTimeFormat(isAr ? "ar-EG" : "en", { dateStyle: "medium" }).format(new Date(channel.tokenExpiresAt))})`}
                        </div>
                      )}
                      <FacebookRelinkNotice channel={channel} />
                      <ChannelDiagnostics channel={channel} isAr={isAr} />
                      {channel.integrationId && (
                        <div className="mt-1 text-[11px] text-muted-foreground">
                          {webhookStatusFor(channel)}
                          {channel.lastWebhookAt && ` · ${new Intl.DateTimeFormat(isAr ? "ar-EG" : "en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(channel.lastWebhookAt))}`}
                        </div>
                      )}
                    </div>

                    <Badge tone={needsRelink ? "warning" : isConnected ? "success" : needsAttention || needsVerification ? "warning" : "muted"}>{needsRelink ? t("channels.needsPermissions") : status}</Badge>

                    {/* Action buttons */}
                    {terminal ? (
                      <span className="text-[11px] text-muted-foreground">
                        {t("channels.terminal")}
                      </span>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2">
                        {/* Verify button — only when connected */}
                        {channel.integrationId && (
                          <SettingsButton
                            type="button"
                            variant="secondary"
                            size="sm"
                            onClick={() => verifyConnection(channel)}
                            disabled={saving || Boolean(verifyingId)}
                          >
                            {verifyingId === channel.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
                            {t("channels.verify")}
                          </SettingsButton>
                        )}

                        {/* Copy webhook/widget key */}
                        {(channel.publicKey || channel.webhookUrl) && (
                          <SettingsButton
                            type="button"
                            variant="secondary"
                            size="sm"
                            onClick={() => copyValue(channel.webhookUrl || channel.publicKey, channel.id)}
                          >
                            <Copy className="h-3.5 w-3.5" />
                            {copiedTarget === channel.id
                              ? t("channels.copied")
                              : channel.webhookUrl
                                ? t("channels.copyWebhook")
                                : t("channels.copyWidgetKey")}
                          </SettingsButton>
                        )}

                        {/* Disconnect button */}
                        {channel.integrationId && channel.status !== "disconnected" && (
                          <SettingsButton
                            type="button"
                            variant="danger"
                            size="sm"
                            onClick={() => disconnectConnection(channel)}
                            disabled={saving}
                            title={t("channels.disconnect")}
                          >
                            <Unplug className="h-3.5 w-3.5" />
                            {t("channels.disconnect")}
                          </SettingsButton>
                        )}

                        {/* Two journeys, the merchant's number decides: the existing WhatsApp
                            Business app number in coexistence, or a new/API-only number on the
                            standard Cloud API path. The note under the choice says what Meta
                            does on that path, so the difference is clear before the popup. */}
                        {channel.id === "whatsapp" && !isConnected && (
                          <fieldset
                            className="flex max-w-md flex-col gap-1 text-[11px] text-[var(--st-text-muted)]"
                            data-testid="whatsapp-method"
                          >
                            <legend className="sr-only">{t("channels.whatsapp.method")}</legend>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="radio"
                                name="whatsapp-method"
                                value="coexistence"
                                checked={whatsappMethod === "coexistence"}
                                onChange={() => setWhatsappMethod("coexistence")}
                              />
                              <span className="font-medium">{t("channels.whatsapp.methodCoexistence")}</span>
                            </label>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="radio"
                                name="whatsapp-method"
                                value="cloud_api"
                                checked={whatsappMethod === "cloud_api"}
                                onChange={() => setWhatsappMethod("cloud_api")}
                              />
                              <span className="font-medium">{t("channels.whatsapp.methodCloudApi")}</span>
                            </label>
                            {whatsappMethod === "cloud_api" ? (
                              <p className="leading-5" data-testid="whatsapp-cloud-api-note">
                                {t("channels.whatsapp.cloudApi")}
                              </p>
                            ) : (
                              <p className="leading-5" data-testid="whatsapp-coexistence-note">
                                {t("channels.whatsapp.coexistence")}
                              </p>
                            )}
                          </fieldset>
                        )}

                        {/* The live half of the link: what Meta is still sending, a reservation it
                            never answered, and how close the number is to its 20/s cap. Read from
                            the status endpoint, not from the state captured at link time. */}
                        {channel.id === "whatsapp" && isConnected && (
                          <WhatsAppSyncCard lang={isAr ? "ar" : "en"} />
                        )}

                        {/* Instagram can be linked two ways and the merchant's account decides which
                            one works, so it is an explicit choice rather than a silent default. */}
                        {channel.id === "instagram" && !isConnected && (
                          <fieldset
                            className="flex flex-col gap-1 text-[11px] text-[var(--st-text-muted)]"
                            data-testid="instagram-method"
                          >
                            <legend className="sr-only">
                              {t("channels.instagram.method")}
                            </legend>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="radio"
                                name="instagram-method"
                                value="login"
                                checked={instagramMethod === "login"}
                                onChange={() => setInstagramMethod("login")}
                              />
                              {t("channels.instagram.login")}
                            </label>
                            <label className="flex items-center gap-1.5">
                              <input
                                type="radio"
                                name="instagram-method"
                                value="facebook"
                                checked={instagramMethod === "facebook"}
                                onChange={() => setInstagramMethod("facebook")}
                              />
                              {t("channels.instagram.facebook")}
                            </label>
                          </fieldset>
                        )}

                        {/* ═══ Single "ربط" / "Connect" button ═══ */}
                        {hasOneClickConnect(channel) ? (
                          /* Meta OAuth / WhatsApp Embedded Signup — popup flow */
                          <SettingsButton
                            type="button"
                            variant="primary"
                            size="sm"
                            onClick={() => handleConnect(channel)}
                            disabled={saving || Boolean(metaConnecting) || (channel.id === "whatsapp" && whatsappSdkLoading)}
                          >
                            {isConnecting || (channel.id === "whatsapp" && whatsappSdkLoading)
                              ? <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              : <LinkIcon className="h-3.5 w-3.5" />}
                            {isConnecting
                              ? t("channels.connecting")
                              : channel.id === "whatsapp" && whatsappSdkLoading
                              ? t("channels.preparingWhatsapp")
                              : channel.connected || needsAttention || needsVerification || needsRelink
                              ? t("channels.reconnect")
                              : t("channels.connect")}
                          </SettingsButton>
                        ) : (
                          /* Manual credential channels (Telegram, Webchat) — opens form */
                          <SettingsButton
                            type="button"
                            variant="primary"
                            size="sm"
                            onClick={() => editingId === channel.id ? closeConnection() : openConnection(channel)}
                            disabled={saving || !fields}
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

                  {/* Manual credential form (Telegram, Webchat) */}
                  {editingId === channel.id && fields && (
                    <form onSubmit={saveConnection} className="mt-3 grid gap-3 border-t border-[var(--st-border)] pt-3 sm:grid-cols-2" style={{ direction: isAr ? "rtl" : "ltr" }}>
                      {channel.id === "webchat" ? (
                        <div className="sm:col-span-2">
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
                                <Copy className="h-3.5 w-3.5" />{copiedTarget === "webchat-form" ? t("channels.copied") : t("channels.copy")}
                              </SettingsButton>
                            </div>
                          </Field>
                          <p className="mt-1.5 text-[11px] leading-relaxed text-[var(--st-text-muted)]">
                            {t("channels.webchatKey.desc")}
                          </p>
                          <p className="mt-1.5 text-[11px] leading-relaxed text-[var(--st-text-muted)]">
                            {t("rd.channels.webchat.widgetNote")}
                          </p>
                        </div>
                      ) : fields.map((field) => (
                        <Field key={field.name} label={isAr ? field.label[0] : field.label[1]} htmlFor={field.name}>
                          <SettingsTextInput
                            id={field.name}
                            name={field.name}
                            type={field.type}
                            required
                            autoComplete="new-password"
                            value={values[field.name] || ""}
                            onChange={(event) => setValues((current) => ({ ...current, [field.name]: event.target.value }))}
                            dir="ltr"
                          />
                        </Field>
                      ))}

                      <div className="flex items-start gap-2 text-[11px] leading-relaxed text-[var(--st-text-muted)] sm:col-span-2">
                        <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--st-accent)]" />
                        <span>
                          {channel.id === "webchat"
                            ? (isAr ? "المفتاح العام فقط هو الذي يعود للمتصفح؛ أسرار مزودي القنوات لا تُقرأ من الـAPI." : "Only the public widget key is returned to the browser; provider secrets are not readable through the API.")
                            : t("channels.credentialsNote")}
                        </span>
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
                </div>
              );
            })}
          </div>
        )}

        <p className="mt-3 border-t border-[var(--st-border)] pt-3 text-[11.5px] leading-relaxed text-[var(--st-text-muted)]">
          {t("channels.footer")}
        </p>
      </SettingCard>
    </SettingsShell>
  );

}
