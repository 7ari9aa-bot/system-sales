import React from "react";
import { useParams } from "react-router-dom";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { useRealChannels } from "@/hooks/useRealData";
import ChannelsView from "@/pages/settings/channels/ChannelsView";
import { useChannelConnect } from "@/pages/settings/channels/useChannelConnect";
import {
  ATTENTION_STATES,
  CONNECTING_HINT_AFTER_MS,
  CONNECTION_FIELDS,
  META_OAUTH_CHANNELS,
  SIGNUP_REPORT_WAIT_MS,
  SIGNUP_WINDOW_MS,
  connectingHint,
  extractWhatsAppSignupIds,
  facebookSdkUrl,
  friendlyChannelError,
  friendlyMetaError,
  isMetaOAuthPopupMessage,
  isMetaSdkOrigin,
  isMetaSignupMessage,
  loadFacebookSdk,
  metaOauthProvider,
  signupCodeExpiredError,
  whatsappConnectedNotice,
  whatsappLoginOutcome,
  whatsappSignupInterruption,
} from "@/pages/settings/channels/channelHelpers";

export { CONNECTING_HINT_AFTER_MS };
export { SIGNUP_REPORT_WAIT_MS };
export { SIGNUP_WINDOW_MS };
export { connectingHint };
export { extractWhatsAppSignupIds };
export { facebookSdkUrl };
export { friendlyMetaError };
export { isMetaOAuthPopupMessage };
export { isMetaSdkOrigin };
export { isMetaSignupMessage };
export { loadFacebookSdk };
export { metaOauthProvider };
export { signupCodeExpiredError };
export { whatsappConnectedNotice };
export { whatsappLoginOutcome };
export { whatsappSignupInterruption };

export default function ChannelsSettings() {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  // كل قناة ليها صفحتها: /settings/channels/<id>. الصفحة الأم بتعرض القنوات كلها،
  // وصفحة القناة بتعرض قناتها بس — نفس المكوّن ونفس الحالة، فالسلوك ما اتغيّرش.
  const { channel: channelId } = useParams();
  const { channels: allChannels, loading, error, reload } = useRealChannels();
  const channels = channelId ? allChannels.filter((c) => c.id === channelId) : allChannels;
  const unknownChannel = Boolean(channelId) && !loading && allChannels.length > 0 && channels.length === 0;
  const {
    metaConnecting,
    cancelWhatsAppConnect,
    whatsappConnectFailed,
    instagramMethod,
    setInstagramMethod,
    whatsappMethod,
    setWhatsappMethod,
    connectingMs,
    whatsappSdkLoading,
    pageChoice,
    pageChoiceBusy,
    pageChoiceError,
    notice,
    setNotice,
    formError,
    setFormError,
    choosePage,
    cancelPageChoice,
    handleConnect,
  } = useChannelConnect({ isAr, reload });
  const [editingId, setEditingId] = React.useState("");
  const [values, setValues] = React.useState({});
  const [saving, setSaving] = React.useState(false);
  const [verifyingId, setVerifyingId] = React.useState("");
  const [copiedTarget, setCopiedTarget] = React.useState("");

  const editing = channels.find((channel) => channel.id === editingId) || null;



  function openConnection(channel) {
    setFormError("");
    setNotice("");
    setCopiedTarget("");
    setEditingId(channel.id);
    setValues(channel.id === "webchat"
      ? { public_key: channel.publicKey || "" }
      : {});
  }

  function closeConnection() {
    if (saving) return;
    setEditingId("");
    setValues({});
    setFormError("");
  }

  async function saveConnection(event) {
    event.preventDefault();
    if (!editing || !CONNECTION_FIELDS[editing.id] || editing.status === "disabled") return;
    setSaving(true);
    setFormError("");
    setNotice("");

    const channelConfig = {};
    const credentials = {};
    if (editing.id === "facebook") {
      channelConfig.page_id = String(values.page_id || "").trim();
      credentials.page_access_token = String(values.page_access_token || "").trim();
    } else if (editing.id === "instagram") {
      channelConfig.account_id = String(values.account_id || "").trim();
      credentials.api_key = String(values.api_key || "").trim();
    } else if (editing.id === "messenger") {
      credentials.api_key = String(values.api_key || "").trim();
    } else if (editing.id === "telegram") {
      credentials.bot_token = String(values.bot_token || "").trim();
    }

    try {
      await api("/integrations/connect", {
        method: "POST",
        body: { provider: editing.id, credentials, config: channelConfig },
      });
    } catch (saveError) {
      setSaving(false);
      setFormError(friendlyChannelError(saveError?.message, isAr) || t("channels.saveFailed"));
      void reload().catch(() => {});
      return;
    }

    setEditingId("");
    setValues({});
    try {
      await reload();
      setNotice(t("channels.saved"));
    } catch {
      setNotice(t("channels.savedStale"));
    } finally {
      setSaving(false);
    }
  }

  async function disconnectConnection(channel) {
    if (!channel.integrationId || saving) return;
    const confirmMessage = t("channels.disconnectConfirm", { channel: t(`channel.${channel.id}`) });
    if (!window.confirm(confirmMessage)) return;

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
      setNotice(result.credentials_verified
        ? t("channels.verifyOk")
        : (result.message || t("channels.verifyRejected")));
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
    if (channel.integrationId && ["active", "connected"].includes(channel.status) && !channel.credentialsVerified) {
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

  /** Whether the channel can be connected via a single-click flow (Meta popup or WA SDK). */
  function hasOneClickConnect(channel) {
    return channel.id === "whatsapp" || META_OAUTH_CHANNELS.has(channel.id);
  }

  return (
    <ChannelsView
      s={{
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
        cancelWhatsAppConnect,
        whatsappConnectFailed,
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
      }}
    />
  );
}
