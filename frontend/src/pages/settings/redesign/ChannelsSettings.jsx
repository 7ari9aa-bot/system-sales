/**
 * Channels & messages (القنوات والرسائل) — settings redesign v2.
 *
 * White bordered cards on the neutral canvas, dense ~46px rows, controls
 * next to their labels, rare things folded. SIX real channels, compact:
 * icon + name + one-line explanation + status + connect, close together.
 *
 * Honesty rules (completeness audit 2026-12-08):
 * - Facebook is the Page channel: posts/comments/mentions, NOT DMs. The
 *   Page's private messages are Messenger (meta_page_events routes them
 *   there), so the row says so instead of promising Page messages.
 * - Web chat creation works from here: POST /integrations/connect with
 *   provider "webchat" mints the public key, and the hosted embed widget
 *   (frontend/public/webchat-widget.html) is shown with its real snippet
 *   once a key exists.
 * - Manual Meta credentials (Facebook/Messenger/Instagram) live on their
 *   own page (/settings/channels/manual-connect) — the backend specs
 *   verify them. WhatsApp has no manual door (Embedded Signup only).
 * - Messenger profile extras are real backend: greeting, Get Started,
 *   ice breakers, persistent menu (GET/PUT/DELETE /messenger/profile*).
 * - Instagram ice breakers link to their existing home /instagram/settings.
 * - WhatsApp templates are managed here (draft, submit to Meta, sync,
 *   archive — WhatsAppTemplatesManager); Flows stay a read-only list.
 * - Saved replies, greeting/away + business hours and the reply-team
 *   report live in the inbox-tools section (InboxToolsSettings).
 *
 * One function, one page (2026-12-16): `section` picks the single
 * function this route renders — the channel list, Messenger profile,
 * WhatsApp templates/flows, or manual connect. The list page carries
 * only the channels and links to the function pages.
 */
import React from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { Copy, Facebook, Globe, Instagram, LinkIcon, Loader2, Lock, MessageCircle, MessagesSquare, Send, ShieldCheck, Unplug } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { useRealChannels } from "@/hooks/useRealData";
import { channelPlanGate } from "@/lib/planGate";
import { useChannelConnect } from "@/pages/settings/channels/useChannelConnect";
import WhatsAppMethodDialog from "@/pages/settings/channels/WhatsAppMethodDialog";
import {
  ATTENTION_STATES,
  CONNECTION_FIELDS,
  META_OAUTH_CHANNELS,
  connectingHint,
  friendlyChannelError,
  tokenExpiryRelative,
} from "@/pages/settings/channels/channelHelpers";
import ChannelDiagnostics from "@/pages/settings/ChannelDiagnostics";
import FacebookRelinkNotice, { facebookNeedsRelink } from "@/pages/settings/FacebookRelinkNotice";
import MetaPageChoiceDialog from "@/pages/settings/MetaPageChoiceDialog";
import SettingsShell from "@/components/settings/SettingsShell";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import {
  SettingsFunctionBack,
  SettingsFunctionIndex,
} from "@/components/settings/redesign/SettingsFunctionIndex";
import { SettingsButton, SettingsTextInput, SettingsNotice, Field } from "@/components/settings/ui";
import { Switch } from "@/components/ui/switch";
import WhatsAppTemplatesManager from "./WhatsAppTemplatesManager";
import InboxToolsSettings from "./InboxToolsSettings";

/** The six channels, in the order HAMED named them. */
export const CHANNEL_ORDER = ["facebook", "messenger", "whatsapp", "instagram", "telegram", "webchat"];
const MANUAL_CHANNELS = ["facebook", "messenger", "instagram"];
const CHANNEL_TILE_CLASS = { facebook: "rs-ic-fb", messenger: "rs-ic-ms", whatsapp: "rs-ic-wa", instagram: "rs-ic-ig", telegram: "rs-ic-tg", webchat: "rs-ic-web" };
const CHANNEL_TILE_ICONS = { facebook: Facebook, messenger: MessagesSquare, whatsapp: MessageCircle, instagram: Instagram, telegram: Send, webchat: Globe };

/** Meta's stored greeting: the profile answer carries it as a one-item
 * [{locale, text}] list; tolerate the plain-object shape too. */
export function parseMessengerProfile(res) {
  const settings = res?.settings || {};
  const greeting = settings.greeting;
  const greetingText = Array.isArray(greeting)
    ? String(greeting[0]?.text || "")
    : greeting && typeof greeting === "object"
      ? String(greeting.text || "")
      : "";
  const ice = Array.isArray(settings.ice_breakers) ? settings.ice_breakers[0]?.call_to_actions : null;
  const menu = Array.isArray(settings.persistent_menu)
    ? settings.persistent_menu[0]?.call_to_actions
    : null;
  return {
    greeting: greetingText,
    getStarted: Boolean(settings.get_started?.payload),
    iceBreakers: Array.isArray(ice) ? ice.map((q) => String(q?.question || "")).filter(Boolean) : [],
    menuTitles: Array.isArray(menu) ? menu.map((m) => String(m?.title || "")).filter(Boolean) : [],
  };
}

export async function loadMessengerGreeting(apiFn) {
  return parseMessengerProfile(await apiFn("/messenger/profile")).greeting;
}

/** Write the Messenger greeting (Meta answers first; the row changes only
 * after Meta accepts it). */
export async function saveMessengerGreeting(apiFn, text) {
  await apiFn("/messenger/profile/greeting", {
    method: "PUT",
    body: { text, locale: "default" },
  });
}

/** The body each Messenger-profile PUT takes (router-validated shapes). */
export function messengerProfilePayload(setting, value) {
  if (setting === "get_started") return { payload: "GET_STARTED" };
  if (setting === "ice_breakers") {
    return {
      questions: value.map((question, i) => ({ question, payload: `ICE_${i + 1}` })),
      locale: "default",
    };
  }
  if (setting === "persistent_menu") {
    return {
      items: value.map((title, i) => ({ type: "postback", title, payload: `MENU_${i + 1}` })),
      locale: "default",
      composer_input_disabled: false,
    };
  }
  return null;
}

/** Create the web-chat channel: the backend mints the public key. */
export async function createWebchatChannel(apiFn) {
  return apiFn("/integrations/connect", {
    method: "POST",
    body: { provider: "webchat", credentials: {}, config: {} },
  });
}

/** Manual Meta connect body per channel spec; null where no manual door
 * exists (WhatsApp is Embedded-Signup-only, Telegram/webchat are not Meta). */
export function manualConnectPayload(channelId, values = {}) {
  const clean = (v) => String(v || "").trim();
  if (channelId === "facebook") {
    return {
      provider: "facebook",
      credentials: { page_access_token: clean(values.page_access_token) },
      config: { page_id: clean(values.page_id) },
    };
  }
  if (channelId === "messenger") {
    return { provider: "messenger", credentials: { api_key: clean(values.api_key) }, config: {} };
  }
  if (channelId === "instagram") {
    return {
      provider: "instagram",
      credentials: { api_key: clean(values.api_key) },
      config: { account_id: clean(values.account_id) },
    };
  }
  return null;
}

function Card({ title, desc, "data-testid": testId, pad = false, children }) {
  return (
    <SectionRail title={title} desc={desc} testId={testId}>
      {pad ? <div className="rs-card-pad">{children}</div> : children}
    </SectionRail>
  );
}

function lines(text, max) {
  return String(text || "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(0, max);
}

/** The hosted website-chat embed: an iframe bubble served by FIHRIST. */
export function webchatSnippet(publicKey, lang = "ar") {
  const origin = typeof window !== "undefined" ? window.location.origin : "https://fihrist.world";
  const src = `${origin}/webchat-widget.html?key=${encodeURIComponent(publicKey)}&lang=${lang === "en" ? "en" : "ar"}`;
  return `<iframe src="${src}" title="FIHRIST chat" style="position:fixed;bottom:0;inset-inline-end:0;width:392px;max-width:100vw;height:620px;max-height:100vh;border:0;background:transparent;z-index:2147483000" loading="lazy"></iframe>`;
}

export const CHANNEL_SECTIONS = ["list", "messenger", "whatsapp-templates", "manual", "inbox-tools"];

export function ChannelsSettings({ openChannel, subscription: subscriptionProp = null, section: sectionProp = "list" } = {}) {
  const section = CHANNEL_SECTIONS.includes(sectionProp) ? sectionProp : "list";
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const { channels: rawChannels, loading, error, reload } = useRealChannels();
  const channels = [...rawChannels].sort((a, b) => {
    const ia = CHANNEL_ORDER.indexOf(a.id), ib = CHANNEL_ORDER.indexOf(b.id);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });
  const {
    metaConnecting,
    cancelWhatsAppConnect,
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

  const { channel: channelParam } = useParams();
  const deepLinkChannel = CHANNEL_ORDER.includes(channelParam) ? channelParam : "";
  const [editingId, setEditingId] = React.useState(openChannel || deepLinkChannel || "");
  // Deep link /settings/channels/<id> (from the inbox rail) must land ON
  // that channel: open its panel and scroll it into view, not dump the
  // owner on the generic list with WhatsApp expanded.
  React.useEffect(() => {
    if (!deepLinkChannel) return;
    setEditingId(deepLinkChannel);
    const node = document.getElementById(`rd-channel-${deepLinkChannel}`);
    node?.scrollIntoView?.({ block: "center", behavior: "smooth" });
  }, [deepLinkChannel, loading]);
  const [manageId, setManageId] = React.useState("");
  const [whatsappChoice, setWhatsappChoice] = React.useState(null);
  const [values, setValues] = React.useState({});
  const [saving, setSaving] = React.useState(false);
  const [verifyingId, setVerifyingId] = React.useState("");
  const [copiedTarget, setCopiedTarget] = React.useState("");
  // Which credential field is shown in plain text ("" = all masked). A long
  // token pasted blind is the top cause of a failed manual connect.
  const [shownSecret, setShownSecret] = React.useState("");
  const navigate = useNavigate();
  // Plan gating: locked channels show lock + required plan name/colour and
  // their connect button redirects to plans/billing (HAMED 2026-12-09).
  const [subscription, setSubscription] = React.useState(subscriptionProp);
  React.useEffect(() => {
    if (section !== "list" && section !== "manual") return undefined;
    let alive = true;
    api("/billing/subscription")
      .then((res) => { if (alive) setSubscription(res); })
      .catch(() => {});
    return () => { alive = false; };
  }, [section]);

  // Manual Meta connect (folded advanced).
  const [manualChannel, setManualChannel] = React.useState("facebook");
  const [manualValues, setManualValues] = React.useState({});
  const [manualSaving, setManualSaving] = React.useState(false);
  const [manualError, setManualError] = React.useState("");

  // Messenger profile (greeting + extras), one read.
  const messenger = channels.find((c) => c.id === "messenger");
  const whatsapp = channels.find((c) => c.id === "whatsapp");
  const [greeting, setGreeting] = React.useState("");
  const [greetingLoaded, setGreetingLoaded] = React.useState(false);
  const [greetingError, setGreetingError] = React.useState("");
  const [greetingSaving, setGreetingSaving] = React.useState(false);
  const [greetingSaved, setGreetingSaved] = React.useState(false);
  const greetingLoadedRef = React.useRef(null);
  const [getStarted, setGetStarted] = React.useState(false);
  const [iceText, setIceText] = React.useState("");
  const [menuText, setMenuText] = React.useState("");
  const [extrasBusy, setExtrasBusy] = React.useState("");
  const [extrasSaved, setExtrasSaved] = React.useState("");

  // WhatsApp Flows (read-only list, loaded on demand). Templates manage
  // themselves in WhatsAppTemplatesManager.
  const [waFlows, setWaFlows] = React.useState(null);
  const [waLoading, setWaLoading] = React.useState(false);
  const [waError, setWaError] = React.useState("");

  const messengerConnected = Boolean(messenger?.connected);
  React.useEffect(() => {
    // Never ask the backend for a profile we know cannot exist — that is
    // where the red English "Messenger is not connected" came from.
    if (section !== "messenger" || !messengerConnected) {
      setGreetingLoaded(true);
      setGreetingError("");
      return undefined;
    }
    let alive = true;
    api("/messenger/profile")
      .then((res) => {
        if (!alive) return;
        const parsed = parseMessengerProfile(res);
        setGreeting(parsed.greeting);
        greetingLoadedRef.current = parsed.greeting;
        setGetStarted(parsed.getStarted);
        setIceText(parsed.iceBreakers.join("\n"));
        setMenuText(parsed.menuTitles.join("\n"));
        setGreetingLoaded(true);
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
  }, [messengerConnected, isAr, section]);

  async function saveGreeting() {
    if (greetingSaving || !greetingLoaded || !messenger?.connected) return;
    if (greeting === greetingLoadedRef.current) return; // blur, unchanged
    if (!greeting.trim() && greetingLoadedRef.current) {
      setGreetingError(t("rd.channels.greetingEmpty", "لا يمكن أن تكون رسالة الترحيب فارغة — اكتب نصًا أو اتركها كما هي."));
      setGreeting(greetingLoadedRef.current);
      return;
    }
    setGreetingSaving(true);
    setGreetingError("");
    setGreetingSaved(false);
    try {
      await saveMessengerGreeting(api, greeting);
      greetingLoadedRef.current = greeting;
      setGreetingSaved(true);
    } catch (err) {
      setGreetingError(friendlyChannelError(err?.message, isAr) || t("channels.saveFailed"));
    } finally {
      setGreetingSaving(false);
    }
  }

  async function saveMessengerExtra(setting, value) {
    if (extrasBusy || !messenger?.connected) return;
    setExtrasBusy(setting);
    setExtrasSaved("");
    setGreetingError("");
    try {
      const empty = Array.isArray(value) && value.length === 0;
      if (setting === "get_started" && !value) {
        await api("/messenger/profile/get_started", { method: "DELETE" });
      } else if (empty) {
        await api(`/messenger/profile/${setting}`, { method: "DELETE" });
      } else {
        await api(`/messenger/profile/${setting}`, {
          method: "PUT",
          body: messengerProfilePayload(setting, value),
        });
      }
      if (setting === "get_started") setGetStarted(Boolean(value));
      setExtrasSaved(setting);
    } catch (err) {
      setGreetingError(friendlyChannelError(err?.message, isAr) || t("channels.saveFailed"));
    } finally {
      setExtrasBusy("");
    }
  }

  async function loadWhatsappFlows(force = false) {
    if (waLoading || (waFlows && !force)) return;
    setWaLoading(true);
    setWaError("");
    try {
      const res = await api("/whatsapp/flows");
      setWaFlows(res?.items || []);
    } catch (err) {
      setWaFlows([]);
      setWaError(friendlyChannelError(err?.message, isAr) || t("channels.saveFailed"));
    } finally {
      setWaLoading(false);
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

  async function createWebchat() {
    if (saving) return;
    setSaving(true);
    setFormError("");
    setNotice("");
    try {
      await createWebchatChannel(api);
      await reload();
      setNotice(t("rd.channels.webchat.created"));
    } catch (err) {
      setFormError(friendlyChannelError(err?.message, isAr) || t("channels.saveFailed"));
    } finally {
      setSaving(false);
    }
  }

  async function saveManual(event) {
    event.preventDefault();
    const payload = manualConnectPayload(manualChannel, manualValues);
    if (!payload || manualSaving) return;
    setManualSaving(true);
    setManualError("");
    setNotice("");
    try {
      await api("/integrations/connect", { method: "POST", body: payload });
      setManualValues({});
      await reload();
      setNotice(t("channels.saved"));
    } catch (err) {
      setManualError(friendlyChannelError(err?.message, isAr) || t("channels.saveFailed"));
      void reload().catch(() => {});
    } finally {
      setManualSaving(false);
    }
  }

  /** Telegram's bot-token form (the only inline credential form). */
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
    if (channel.id === "webchat" && (channel.integrationId || channel.publicKey)) {
      return t("rd.channels.webchat.keyReady");
    }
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

  const editing = channels.find((channel) => channel.id === editingId) || null;
  const textareaClass =
    "min-h-16 w-full min-w-0 placeholder:italic placeholder:text-muted-foreground/70";
  const secretToggle = (fieldId) => (
    <SettingsButton
      type="button"
      variant="secondary"
      size="sm"
      aria-label={shownSecret === fieldId ? t("rd.channels.hideSecret") : t("rd.channels.showSecret")}
      aria-pressed={shownSecret === fieldId}
      onClick={() => setShownSecret((cur) => (cur === fieldId ? "" : fieldId))}
    >
      {shownSecret === fieldId ? t("rd.channels.hideSecret") : t("rd.channels.showSecret")}
    </SettingsButton>
  );
  // Meta template/flow states in the shop's language, never raw English.
  const templateStatus = (status) =>
    t(`rd.channels.whatsapp.templates.status.${String(status || "").toLowerCase()}`, status || "");

  if (channelParam && section === "list" && !deepLinkChannel) {
    return <Navigate to="/settings/channels" replace />;
  }

  return (
    <SettingsShell title={t("rd.channels.title")} subtitle={t("rd.channels.desc")}>
      {section !== "list" && (
        <SettingsFunctionBack
          to="/settings/channels"
          testId="rd-channels-back"
          label={t("rd.split.back", { title: t("rd.channels.title") })}
        />
      )}
      {pageChoice ? (
        <MetaPageChoiceDialog
          choice={pageChoice}
          busy={pageChoiceBusy}
          error={pageChoiceError}
          onChoose={choosePage}
          onCancel={cancelPageChoice}
        />
      ) : null}
      {error && (
        <SettingsNotice tone="error">
          {friendlyChannelError(error, isAr)}{" "}
          <button type="button" className="font-semibold underline" onClick={() => void reload()}>
            {t("common.retry", "حاول مرة أخرى")}
          </button>
        </SettingsNotice>
      )}
      {formError && !editingId && <SettingsNotice tone="error">{formError}</SettingsNotice>}
      {notice && <SettingsNotice tone="success">{notice}</SettingsNotice>}
      {metaConnecting && (
        <SettingsNotice tone="info">
          <span className="flex items-start gap-2">
            <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin" />
            <span>
              {t("channels.metaConnecting", { channel: t(`channel.${metaConnecting}`) })}
              {connectingHint(connectingMs, metaConnecting, isAr) && (
                <span className="mt-1 block text-[var(--st-warning)]" data-testid="connecting-hint">
                  {connectingHint(connectingMs, metaConnecting, isAr)}
                </span>
              )}
              {metaConnecting === "whatsapp" && (
                <button type="button" data-testid="cancel-whatsapp-connect" className="mt-2 block font-semibold underline" onClick={cancelWhatsAppConnect}>
                  {isAr ? "إلغاء الربط وإعادة المحاولة" : "Cancel connect and retry"}
                </button>
              )}
            </span>
          </span>
        </SettingsNotice>
      )}

      {section === "list" && (
      <Card title={t("rd.channels.list.title")} desc={t("rd.channels.list.desc")} data-testid="rd-channels-card">
        {loading && channels.length === 0 ? (
          <div role="status" className="space-y-2 py-1">
            <span className="sr-only">{t("channels.loading")}</span>
            {[0, 1, 2, 3, 4, 5].map((row) => (
              <div key={row} aria-hidden="true" className="h-[46px] animate-pulse rounded-lg bg-muted/60" />
            ))}
          </div>
        ) : (
          <div>
            {channels.map((channel) => {
              const status = statusFor(channel);
              const needsAttention = ATTENTION_STATES.has(channel.status);
              const needsVerification =
                channel.integrationId &&
                ["active", "connected"].includes(channel.status) &&
                !channel.credentialsVerified;
              const needsRelink = facebookNeedsRelink(channel);
              const terminal = channel.status === "disabled";
              const isConnected = channel.id !== "webchat" && (channel.connected || channel.webhookStatus === "receiving");
              const isConnecting = metaConnecting === channel.id;
              const localizedChannelName = t(`channel.${channel.id}`);
              const oneClick = channel.id === "whatsapp" || META_OAUTH_CHANNELS.has(channel.id);
              const TileIcon = CHANNEL_TILE_ICONS[channel.id] || Globe;
              const manageOpen = manageId === channel.id;
              const hasManage = Boolean(isConnected || channel.publicKey || (channel.integrationId && channel.status !== "disconnected"));
              const gate = channelPlanGate(subscription, channel.id, lang);
              const planLocked = gate.locked && !channel.integrationId && !channel.connected;
              const connectButton = planLocked ? (
                <SettingsButton
                  type="button"
                  variant="primary"
                  size="sm"
                  data-testid={`rd-connect-${channel.id}`}
                  data-plan-locked={gate.requiredPlan?.code || ""}
                  onClick={() => navigate(gate.billingUrl)}
                  style={{ background: gate.color.bg, color: gate.color.fg, border: `1px solid ${gate.color.border}` }}
                >
                  <Lock className="h-3.5 w-3.5" />
                  {t("channels.connect")}
                </SettingsButton>
              ) : oneClick ? (
                <>
                <SettingsButton
                  type="button"
                  variant="primary"
                  size="sm"
                  data-testid={`rd-connect-${channel.id}`}
                  onClick={() => (channel.id === "whatsapp" && !isConnected && !planLocked ? setWhatsappChoice(channel) : handleConnect(channel))}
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
                {channel.id === "whatsapp" && isConnecting && (
                  <SettingsButton type="button" variant="secondary" size="sm" data-testid="cancel-whatsapp-connect-row" onClick={cancelWhatsAppConnect}>
                    {isAr ? "إلغاء الربط وإعادة المحاولة" : "Cancel connect and retry"}
                  </SettingsButton>
                )}
                </>
              ) : channel.id === "webchat" && !channel.integrationId && !channel.publicKey ? (
                <SettingsButton type="button" variant="primary" size="sm" data-testid="rd-connect-webchat" onClick={createWebchat} disabled={saving}>
                  {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <LinkIcon className="h-3.5 w-3.5" />}
                  {t("rd.channels.webchat.create")}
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
              );
              return (
                <div key={channel.id} id={`rd-channel-${channel.id}`} data-testid={`rd-channel-${channel.id}`} className={deepLinkChannel === channel.id ? "rounded-xl ring-2 ring-primary/50" : undefined}>
                  <div className="rs-row">
                    <span className={`rs-chan-ic ${CHANNEL_TILE_CLASS[channel.id] || "rs-ic-web"}`} aria-hidden="true">
                      <TileIcon />
                    </span>
                    <div className="rs-row-label">
                      <span className="rs-row-label-text">{localizedChannelName}</span>
                      <span className="rs-row-helper">{t(`rd.channels.explain.${channel.id}`, "")}</span>
                      {channel.displayName && channel.displayName !== localizedChannelName && (
                        <span className="rs-row-helper">{channel.displayName}</span>
                      )}
                      {(channel.tokenState === "expiring_soon" || channel.tokenState === "expired") && (
                        <span
                          data-testid={`token-expiry-${channel.id}`}
                          className={`mt-1 block text-[12px] font-medium ${channel.tokenState === "expired" ? "text-destructive" : "text-[var(--st-warning)]"}`}
                        >
                          {channel.tokenState === "expired"
                            ? t("channels.tokenExpired")
                            : t("channels.tokenExpiringSoon")}
                          {channel.tokenExpiresAt &&
                            ` · ${tokenExpiryRelative(channel.tokenExpiresAt, isAr)} (${new Intl.DateTimeFormat(isAr ? "ar-EG-u-nu-latn" : "en", { dateStyle: "medium" }).format(new Date(channel.tokenExpiresAt))})`}
                        </span>
                      )}
                      <FacebookRelinkNotice channel={channel} />
                    </div>
                    {planLocked ? (
                      <span
                        className="rs-pill"
                        data-testid={`rd-plan-lock-${channel.id}`}
                        title={t("channels.planLockedHint")}
                        style={{ background: gate.color.bg, color: gate.color.fg, border: `1px solid ${gate.color.border}`, gap: 4 }}
                      >
                        <Lock className="h-3 w-3" aria-hidden="true" />
                        {t("channels.planLocked", { plan: gate.label })}
                      </span>
                    ) : (
                      <span className={`rs-pill ${needsRelink ? "rs-pill-amber" : isConnected ? "rs-pill-green" : needsAttention || needsVerification ? "rs-pill-amber" : "rs-pill-grey"}`}>
                        {needsRelink ? t("channels.needsPermissions") : status}
                      </span>
                    )}
                    {terminal ? (
                      <span className="text-[12px] text-muted-foreground">{t("channels.terminal")}</span>
                    ) : channel.id === "whatsapp" && isConnecting ? (
                      connectButton
                    ) : hasManage ? (
                      <SettingsButton
                        type="button"
                        variant="quiet"
                        aria-expanded={manageOpen}
                        data-testid={`rd-manage-${channel.id}`}
                        onClick={() => setManageId(manageOpen ? "" : channel.id)}
                      >
                        {t("settings.manage", "إدارة")}
                      </SettingsButton>
                    ) : (
                      connectButton
                    )}
                  </div>

                  {manageOpen && !terminal && (
                    <div className="rs-channel-panel">
                      <ChannelDiagnostics channel={channel} isAr={isAr} />
                      {channel.integrationId && webhookStatusFor(channel) && (
                        <p className="mb-2 text-[12px] text-muted-foreground">
                          {webhookStatusFor(channel)}
                          {channel.lastWebhookAt &&
                            ` · ${new Intl.DateTimeFormat(isAr ? "ar-EG-u-nu-latn" : "en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(channel.lastWebhookAt))}`}
                        </p>
                      )}
                      {channel.id === "webchat" && channel.publicKey && (
                        <div data-testid="rd-webchat-snippet" className="mb-3 rounded-2xl border border-[var(--warm-border)] bg-[var(--warm-bg-soft)] p-3 dark:border-border dark:bg-card">
                          <p className="text-[13px] font-bold">{t("inboxTools.webchat.snippet")}</p>
                          <p className="mt-0.5 text-[12px] leading-5 text-muted-foreground">{t("inboxTools.webchat.snippetDesc")}</p>
                          <pre dir="ltr" className="scrollbar-thin mt-2 overflow-x-auto rounded-xl bg-[var(--warm-ink)] p-3 text-start text-[11px] leading-5 text-[var(--warm-ink-text)]">{webchatSnippet(channel.publicKey, lang)}</pre>
                          <SettingsButton type="button" variant="secondary" size="sm" className="mt-2" onClick={() => copyValue(webchatSnippet(channel.publicKey, lang), "webchat-snippet")}>
                            <Copy className="h-3.5 w-3.5" />
                            {copiedTarget === "webchat-snippet" ? t("channels.copied") : t("inboxTools.webchat.snippet")}
                          </SettingsButton>
                        </div>
                      )}
                      {channel.id === "webchat" && !channel.publicKey && (
                        <p data-testid="rd-webchat-widget-note" className="mb-2 text-[12px] leading-5 text-muted-foreground">
                          {t("rd.channels.webchat.widgetNote")}
                        </p>
                      )}
                      <div className="flex flex-wrap items-center gap-2">
                        {channel.integrationId && (
                          <SettingsButton type="button" variant="secondary" size="sm" onClick={() => verifyConnection(channel)} disabled={saving || Boolean(verifyingId)}>
                            {verifyingId === channel.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
                            {t("channels.verify")}
                          </SettingsButton>
                        )}
                        {channel.publicKey && (
                          <SettingsButton type="button" variant="secondary" size="sm" onClick={() => copyValue(channel.publicKey, channel.id)}>
                            <Copy className="h-3.5 w-3.5" />
                            {copiedTarget === channel.id ? t("channels.copied") : t("channels.copyWidgetKey")}
                          </SettingsButton>
                        )}
                        {channel.integrationId && channel.status !== "disconnected" && (
                          <SettingsButton type="button" variant="danger" size="sm" data-testid={`rd-disconnect-${channel.id}`} onClick={() => disconnectConnection(channel)} disabled={saving} title={t("channels.disconnect")}>
                            <Unplug className="h-3.5 w-3.5" />
                            {t("channels.disconnect")}
                          </SettingsButton>
                        )}
                        {!(channel.id === "whatsapp" && isConnecting) && connectButton}
                      </div>
                    </div>
                  )}

                  {channel.id === "webchat" && !channel.publicKey && !manageOpen && (
                    <p className="rs-channel-panel text-[12px] leading-5 text-[var(--st-text-muted)]" data-testid="rd-webchat-widget-note">
                      {t("rd.channels.webchat.widgetNote")}
                    </p>
                  )}
                  {channel.id === "instagram" && !isConnected && !planLocked && (
                    <fieldset className="rs-channel-panel flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-[var(--st-text-muted)]" data-testid="instagram-method">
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

                  {editingId === channel.id && channel.id === "telegram" && (
                    <form onSubmit={saveConnection} className="rs-channel-panel grid gap-3">
                      <Field label={t("rd.channels.telegramToken")} htmlFor="bot_token">
                        <div className="flex gap-2">
                          <SettingsTextInput
                            id="bot_token"
                            name="bot_token"
                            type={shownSecret === "bot_token" ? "text" : "password"}
                            className="min-w-0 flex-1"
                            required
                            autoComplete="new-password"
                            value={values.bot_token || ""}
                            onChange={(event) => setValues((current) => ({ ...current, bot_token: event.target.value }))}
                            dir="ltr"
                          />
                          {secretToggle("bot_token")}
                        </div>
                      </Field>
                      <div className="flex items-start gap-2 text-[12px] leading-relaxed text-[var(--st-text-muted)]">
                        <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--st-accent)]" />
                        <span>{t("channels.credentialsNote")}</span>
                      </div>
                      {formError && <SettingsNotice tone="error">{formError}</SettingsNotice>}
                      <div className="flex gap-2">
                        <SettingsButton type="submit" variant="primary" size="sm" disabled={saving}>
                          {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          {saving ? t("channels.saving") : t("channels.saveConnect")}
                        </SettingsButton>
                        <SettingsButton type="button" variant="secondary" size="sm" onClick={closeConnection} disabled={saving}>
                          {t("ls.cancel")}
                        </SettingsButton>
                      </div>
                    </form>
                  )}

                  {editingId === channel.id && channel.id === "webchat" && (
                    <div className="rs-channel-panel">
                      <Field label={t("channels.webchatKey")} htmlFor="webchat-public-key">
                        <div className="flex gap-2">
                          <SettingsTextInput id="webchat-public-key" value={values.public_key || editing.publicKey || ""} readOnly dir="ltr" className="min-w-0 flex-1 font-mono text-[12px]" />
                          <SettingsButton type="button" variant="secondary" size="sm" onClick={() => copyValue(values.public_key || editing.publicKey, "webchat-form")} disabled={!values.public_key && !editing.publicKey}>
                            <Copy className="h-3.5 w-3.5" />
                            {copiedTarget === "webchat-form" ? t("channels.copied") : t("channels.copy")}
                          </SettingsButton>
                        </div>
                      </Field>
                      <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--st-text-muted)]">{t("channels.webchatKey.desc")}</p>
                      {(values.public_key || editing.publicKey) && (
                        <Field label={isAr ? "رابط محادثة الموقع" : "Web chat URL"} htmlFor="webchat-url">
                          <div className="flex gap-2">
                            <SettingsTextInput id="webchat-url" data-testid="rd-webchat-url" value={`${window.location.origin}/api/v1/webchat/${values.public_key || editing.publicKey}/messages`} readOnly dir="ltr" className="min-w-0 flex-1 font-mono text-[12px]" />
                            <SettingsButton type="button" variant="secondary" size="sm" onClick={() => copyValue(`${window.location.origin}/api/v1/webchat/${values.public_key || editing.publicKey}/messages`, "webchat-url")}>
                              <Copy className="h-3.5 w-3.5" />
                              {copiedTarget === "webchat-url" ? t("channels.copied") : t("channels.copy")}
                            </SettingsButton>
                          </div>
                        </Field>
                      )}
                      <div className="mt-2">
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
        <p className="rs-card-foot">{t("channels.footer")}</p>
      </Card>
      )}
      {section === "list" && (
        <SettingsFunctionIndex
          title={t("rd.channels.functions.title")}
          testId="rd-channels-functions"
          items={[
            {
              to: "/settings/channels/messenger-profile",
              testId: "rd-channels-link-messenger",
              label: t("rd.channels.messenger.title"),
              desc: t("rd.channels.messenger.desc"),
            },
            {
              to: "/settings/channels/whatsapp-templates",
              testId: "rd-channels-link-whatsapp-templates",
              label: t("rd.channels.whatsapp.templates.title"),
              desc: t("rd.channels.whatsapp.templates.desc"),
            },
            {
              to: "/instagram/settings",
              testId: "rd-channels-link-instagram-ice",
              label: t("rd.channels.instagram.ice"),
              desc: t("rd.channels.instagram.ice.desc"),
            },
            {
              to: "/settings/channels/inbox-tools",
              testId: "rd-channels-link-inbox-tools",
              label: t("inboxTools.title"),
              desc: t("inboxTools.desc"),
            },
            {
              to: "/settings/channels/manual-connect",
              testId: "rd-channels-link-manual",
              label: t("rd.channels.manual.title"),
              desc: t("rd.channels.manual.desc"),
            },
          ]}
        />
      )}

      {section === "inbox-tools" && <InboxToolsSettings lang={lang} />}

      {section === "messenger" && (
      <Card title={t("rd.channels.messenger.title")} desc={t("rd.channels.messenger.desc")} data-testid="rd-messenger-extras" pad>
        {!messenger?.connected && (
          <p className="text-[12px] leading-relaxed text-muted-foreground">{t("rd.channels.messenger.needs")}</p>
        )}
        <div className="grid gap-4">
          <div>
            <div className="text-[13px] font-medium">{t("rd.channels.greeting.label")}</div>
            <p className="mb-1.5 text-[12px] text-muted-foreground">{t("rd.channels.greeting.desc")}</p>
            <textarea
              aria-label={t("rd.channels.greeting.label")}
              data-testid="rd-greeting-text"
              value={greeting}
              maxLength={160}
              rows={2}
              disabled={!greetingLoaded || greetingSaving || !messenger?.connected}
              onChange={(event) => {
                setGreeting(event.target.value);
                setGreetingSaved(false);
              }}
              onBlur={() => void saveGreeting()}
              placeholder={t("rd.channels.greeting.placeholder")}
              className={textareaClass}
            />
            <div className="mt-1 flex items-center gap-3">
              <span className="text-[12px] text-muted-foreground">{greeting.length}/160</span>
              {greetingSaved && <span className="text-[12px] font-medium text-[var(--st-success)]">✓ {t("rd.saved")}</span>}
              {greetingSaving && <span className="text-[12px] text-muted-foreground">{t("notif.saving")}</span>}
            </div>
          </div>

          <div className="rs-row">
            <div className="min-w-0 flex-1">
              <div className="text-[13px] font-medium">{t("rd.channels.messenger.getStarted")}</div>
              <div className="text-[12px] text-muted-foreground">{t("rd.channels.messenger.getStarted.desc")}</div>
            </div>
            <span className={`rs-state-txt ${getStarted ? "on" : "off"}`}>{getStarted ? t("settings.toggle.on", "مفعّل") : t("settings.toggle.off", "معطّل")}</span>
            <Switch
              aria-label={t("rd.channels.messenger.getStarted")}
              data-testid="rd-ms-get-started"
              checked={getStarted}
              disabled={!messenger?.connected || Boolean(extrasBusy)}
              onCheckedChange={(value) => void saveMessengerExtra("get_started", value)}
            />
            {extrasSaved === "get_started" && <span className="text-[12px] font-medium text-[var(--st-success)]">{t("rd.channels.messenger.saved")}</span>}
          </div>

          <div>
            <div className="text-[13px] font-medium">{t("rd.channels.messenger.ice")}</div>
            <p className="mb-1.5 text-[12px] text-muted-foreground">{t("rd.channels.messenger.ice.desc")}</p>
            <textarea
              aria-label={t("rd.channels.messenger.ice")}
              data-testid="rd-ms-ice-breakers"
              value={iceText}
              rows={3}
              disabled={!messenger?.connected || Boolean(extrasBusy)}
              onChange={(event) => setIceText(event.target.value)}
              className={textareaClass}
            />
            <div className="mt-1.5 flex items-center gap-3">
              <SettingsButton type="button" variant="secondary" size="sm" disabled={!messenger?.connected || Boolean(extrasBusy)} onClick={() => { if (lines(iceText, 99).length > 3) { setGreetingError(t("rd.channels.iceLimit", "أسئلة البداية 3 كحد أقصى — احذف ما زاد عن ذلك ثم احفظ.")); return; } void saveMessengerExtra("ice_breakers", lines(iceText, 3)); }}>
                {t("rd.channels.messenger.save")}
              </SettingsButton>
              {extrasSaved === "ice_breakers" && <span className="text-[12px] font-medium text-[var(--st-success)]">{t("rd.channels.messenger.saved")}</span>}
            </div>
          </div>

          <div>
            <div className="text-[13px] font-medium">{t("rd.channels.messenger.menu")}</div>
            <p className="mb-1.5 text-[12px] text-muted-foreground">{t("rd.channels.messenger.menu.desc")}</p>
            <textarea
              aria-label={t("rd.channels.messenger.menu")}
              data-testid="rd-ms-menu"
              value={menuText}
              rows={3}
              disabled={!messenger?.connected || Boolean(extrasBusy)}
              onChange={(event) => setMenuText(event.target.value)}
              className={textareaClass}
            />
            <div className="mt-1.5 flex items-center gap-3">
              <SettingsButton type="button" variant="secondary" size="sm" disabled={!messenger?.connected || Boolean(extrasBusy)} onClick={() => { if (lines(menuText, 99).length > 5) { setGreetingError(t("rd.channels.menuLimit", "عناصر القائمة 5 كحد أقصى — احذف ما زاد عن ذلك ثم احفظ.")); return; } void saveMessengerExtra("persistent_menu", lines(menuText, 5)); }}>
                {t("rd.channels.messenger.save")}
              </SettingsButton>
              {extrasSaved === "persistent_menu" && <span className="text-[12px] font-medium text-[var(--st-success)]">{t("rd.channels.messenger.saved")}</span>}
            </div>
          </div>
          {greetingError && <SettingsNotice tone="error">{greetingError}</SettingsNotice>}
        </div>
      </Card>
      )}

      {section === "whatsapp-templates" && (
      <Card title={t("rd.channels.whatsapp.templates.title")} desc={t("rd.channels.whatsapp.templates.desc")} data-testid="rd-wa-templates-flows" pad>
        <WhatsAppTemplatesManager whatsappConnected={Boolean(whatsapp?.connected)} />
        <div className="mt-4 border-t border-border/60 pt-3">
          <h3 className="mb-2 text-[13px] font-semibold">{t("rd.channels.whatsapp.templates.flows")}</h3>
          {!whatsapp?.connected ? (
            <p className="text-[12px] text-muted-foreground">{t("rd.channels.whatsapp.templates.needs")}</p>
          ) : !waFlows ? (
            <SettingsButton type="button" variant="secondary" size="sm" onClick={() => void loadWhatsappFlows()} disabled={waLoading}>
              {waLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {t("rd.channels.whatsapp.templates.flowsLoad")}
            </SettingsButton>
          ) : waFlows.length === 0 ? (
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-[12.5px] text-muted-foreground">{t("rd.channels.whatsapp.templates.flowsEmpty")}</p>
              <SettingsButton type="button" variant="secondary" size="sm" onClick={() => void loadWhatsappFlows(true)} disabled={waLoading}>
                {waLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {t("rd.channels.whatsapp.templates.refresh")}
              </SettingsButton>
            </div>
          ) : (
            <div className="grid gap-1 text-[12.5px]">
              <p>
                <SettingsButton type="button" variant="secondary" size="sm" onClick={() => void loadWhatsappFlows(true)} disabled={waLoading}>
                  {waLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {t("rd.channels.whatsapp.templates.refresh")}
                </SettingsButton>
              </p>
              {waFlows.map((flow) => (
                <div key={flow.id || flow.name} className="flex flex-wrap gap-x-3">
                  <span>{flow.name}</span>
                  <span className="text-muted-foreground">{templateStatus(flow.status)}</span>
                </div>
              ))}
            </div>
          )}
          {waError && <SettingsNotice tone="error" className="mt-2">{waError}</SettingsNotice>}
        </div>
      </Card>
      )}

      {/* Manual connect is its own page now — no fold to open first. */}
      {section === "manual" && (
      <Card title={t("rd.channels.manual.title")} desc={t("rd.channels.manual.desc")} data-testid="rd-manual-meta">
          <form onSubmit={saveManual} className="rs-card-pad grid gap-3">
            <Field label={t("rd.channels.manual.channel")} htmlFor="manual-channel">
              <select
                id="manual-channel"
                data-testid="rd-manual-channel"
                value={manualChannel}
                onChange={(event) => {
                  setManualChannel(event.target.value);
                  setManualValues({});
                  setManualError("");
                }}
                className="w-full"
              >
                {MANUAL_CHANNELS.map((id) => (
                  <option key={id} value={id}>
                    {t(`channel.${id}`)}
                  </option>
                ))}
              </select>
            </Field>
            {channelPlanGate(subscription, manualChannel, lang).locked && (
              <SettingsNotice tone="info">
                <span className="flex items-center gap-2">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  {t("channels.planLocked", { plan: channelPlanGate(subscription, manualChannel, lang).label })}{" "}
                  <Link className="font-semibold underline" to={channelPlanGate(subscription, manualChannel, lang).billingUrl}>
                    {t("channels.connect")}
                  </Link>
                </span>
              </SettingsNotice>
            )}
            {(CONNECTION_FIELDS[manualChannel] || []).map((field) => (
              <Field key={field.name} label={isAr ? field.label[0] : field.label[1]} htmlFor={`manual-${field.name}`}>
                <div className="flex gap-2">
                  <SettingsTextInput
                    id={`manual-${field.name}`}
                    name={field.name}
                    type={field.type === "password" && shownSecret === `manual-${field.name}` ? "text" : field.type}
                    required
                    disabled={channelPlanGate(subscription, manualChannel, lang).locked}
                    autoComplete="new-password"
                    value={manualValues[field.name] || ""}
                    onChange={(event) => setManualValues((cur) => ({ ...cur, [field.name]: event.target.value }))}
                    dir="ltr"
                    className="min-w-0 flex-1"
                  />
                  {field.type === "password" && secretToggle(`manual-${field.name}`)}
                </div>
              </Field>
            ))}
            <div className="flex items-start gap-2 text-[12px] leading-relaxed text-[var(--st-text-muted)]">
              <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--st-accent)]" />
              <span>{t("channels.credentialsNote")}</span>
            </div>
            {manualError && <SettingsNotice tone="error">{manualError}</SettingsNotice>}
            <div>
              <SettingsButton type="submit" variant="primary" size="sm" disabled={manualSaving || channelPlanGate(subscription, manualChannel, lang).locked}>
                {manualSaving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {manualSaving ? t("channels.saving") : t("channels.saveConnect")}
              </SettingsButton>
            </div>
          </form>
      </Card>
      )}
      {whatsappChoice && (
        <WhatsAppMethodDialog
          t={t}
          isAr={isAr}
          onCancel={() => setWhatsappChoice(null)}
          onChoose={(method) => { const c = whatsappChoice; setWhatsappChoice(null); handleConnect(c, method); }}
        />
      )}
    </SettingsShell>
  );
}

export default ChannelsSettings;
