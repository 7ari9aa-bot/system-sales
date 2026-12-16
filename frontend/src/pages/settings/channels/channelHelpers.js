/**
 * Channel settings helpers: field definitions, Meta's OAuth handshake and the error
 * wording the owner reads. Extracted from ChannelsSettings so the page keeps the screen
 * and this file keeps the protocol. Nothing was rewritten in the move.
 */
// WhatsApp is deliberately absent: it has no credential form, because a pasted token cannot
// create a working WhatsApp channel. Meta's Embedded Signup is the only door, and the backend
// refuses WhatsApp on the generic connect route for the same reason.
export const CONNECTION_FIELDS = {
  facebook: [
    { name: "page_id", type: "text", label: ["معرّف الصفحة", "Page ID"] },
    { name: "page_access_token", type: "password", label: ["رمز وصول الصفحة", "Page access token"] },
  ],
  instagram: [
    { name: "account_id", type: "text", label: ["معرّف الحساب", "Account ID"] },
    { name: "api_key", type: "password", label: ["رمز وصول الحساب", "Account access token"] },
  ],
  messenger: [
    { name: "api_key", type: "password", label: ["رمز وصول صفحة فيسبوك", "Facebook Page access token"] },
  ],
  telegram: [
    { name: "bot_token", type: "password", label: ["رمز البوت", "Bot token"] },
  ],
  webchat: [],
};

export const ATTENTION_STATES = new Set(["reauth_required", "restricted", "disconnected", "degraded", "error"]);

/** Channels that use Meta OAuth popup flow (Instagram, Messenger, Facebook). */
export const META_OAUTH_CHANNELS = new Set(["messenger", "instagram", "facebook"]);

/**
 * The `provider` the server's Meta OAuth start route expects for a channel.
 *
 * Instagram has two separate grants and the merchant's account decides which one works:
 * - "instagram_login": Instagram Login. No Facebook Page needed, its own Graph host. This is the
 *   default because most shops only have an Instagram professional account.
 * - "instagram": Facebook Login. The account must be linked to a Facebook Page.
 * Every other channel sends its own id unchanged.
 */
export function metaOauthProvider(channelId, instagramMethod) {
  if (channelId === "instagram" && instagramMethod !== "facebook") return "instagram_login";
  return channelId;
}

/** WhatsApp Embedded Signup event type from Meta's JS SDK. */
export const WA_SIGNUP_EVENT = "WA_EMBEDDED_SIGNUP";

/** Meta OAuth popup result event type (sent by our callback page). */
export const META_OAUTH_RESULT = "META_OAUTH_RESULT";

/**
 * The Facebook SDK script address, in the owner's language.
 *
 * The locale used to be fixed to en_US, so an Arabic-speaking owner pressed a Connect button in
 * Arabic and then met Meta's login and permission dialogs in English, in the one window where they
 * decide what to grant. The SDK takes the dialog language from the script it was loaded from, so a
 * language switched after the SDK has loaded applies from the next page load.
 */
export function facebookSdkUrl(isAr) {
  return `https://connect.facebook.net/${isAr ? "ar_AR" : "en_US"}/sdk.js`;
}

export function loadFacebookSdk(appId, version, isAr) {
  return new Promise((resolve, reject) => {
    const configKey = `${appId}:${version}`;
    const init = () => {
      if (!window.FB) {
        reject(new Error(isAr ? "لم تكتمل تهيئة Facebook SDK." : "Facebook SDK did not initialize."));
        return;
      }
      if (window.__fihristMetaSdkConfig !== configKey) {
        try {
          window.FB.init({ appId, cookie: true, xfbml: true, version });
          window.__fihristMetaSdkConfig = configKey;
        } catch {
          reject(new Error(isAr ? "تعذرت تهيئة Facebook SDK." : "Could not initialize Facebook SDK."));
          return;
        }
      }
      resolve(window.FB);
    };

    if (window.FB) {
      init();
      return;
    }

    const script = document.querySelector?.("script[data-fihrist-meta-sdk]") || document.createElement("script");
    const setTimer = window.setTimeout?.bind(window) || setTimeout;
    const clearTimer = window.clearTimeout?.bind(window) || clearTimeout;
    const timer = setTimer(() => {
      reject(new Error(isAr ? "انتهت مهلة تحميل Facebook SDK. أعد المحاولة." : "Facebook SDK timed out. Try again."));
    }, 15_000);
    window.fbAsyncInit = () => {
      clearTimer(timer);
      init();
    };
    script.onerror = () => {
      clearTimer(timer);
      reject(
        new Error(
          isAr
            ? "تعذر تحميل Facebook SDK — إذا كنت تستخدم مانع إعلانات (AdBlocker) يرجى إيقافه مؤقتًا لهذه الصفحة ثم إعادة المحاولة."
            : "Could not load the Facebook SDK — if using an AdBlocker, please disable it for this page and retry."
        )
      )
    };
    if (!script.src) {
      script.src = facebookSdkUrl(isAr);
      script.async = true;
      script.defer = true;
      script.crossOrigin = "anonymous";
      if (script.dataset) script.dataset.fihristMetaSdk = "true";
      document.body.appendChild(script);
    }
  });
}

export function isMetaSdkOrigin(origin) {
  try {
    const { protocol, hostname } = new URL(origin);
    return (
      protocol === "https:" &&
      (hostname === "facebook.com" ||
        hostname.endsWith(".facebook.com") ||
        hostname === "fb.com" ||
        hostname.endsWith(".fb.com"))
    );
  } catch {
    return false;
  }
}

/**
 * A WhatsApp Embedded Signup message we may act on (W11).
 *
 * `isMetaSdkOrigin` alone let any frame that can name a Meta origin talk this page into accepting a
 * code. The signup itself runs in a popup the SDK opens, so the message must come FROM another
 * browsing context: a message with no source, or one this page posted to itself, is not the popup.
 * The host set stays Meta-owned on purpose — a `*.facebook.com` name cannot be registered by anyone
 * else, so it is the source check, not the host list, that is the gate here.
 */
export function isMetaSignupMessage(event) {
  if (!event || !isMetaSdkOrigin(event.origin)) return false;
  const source = event.source;
  if (!source) return false;
  const self = typeof window === "undefined" ? null : window;
  return self === null || source !== self;
}

/** Server-configuration diagnostics (env var names, internal docs paths,
 *  console setup instructions) are operator text. They reached the owner's
 *  banner verbatim ("set META_WHATSAPP_CONFIG_ID (see docs/META_SETUP.md)"),
 *  so any error carrying them becomes one plain unavailable sentence here,
 *  at the display boundary, whatever server version sent it. */
export function isInternalConfigError(detail) {
  // Case-sensitive on purpose: the lowercase meta_unavailable/meta_exchange_failed
  // markers are a deliberate contract with friendlyMetaError, not a leak.
  return /META_[A-Z_]+|INSTAGRAM_APP_|API_PUBLIC_BASE_URL|docs\/META_SETUP|[Nn]ot (?:fully )?configured on this server|[Vv]alid OAuth Redirect|instagram_basic|developers\.facebook\.com/.test(
    String(detail || "")
  );
}

export function channelUnavailableError(isAr) {
  return isAr
    ? "ربط القناة غير متاح حاليًا — ليست هذه مشكلة في حسابك. حاول مرة أخرى لاحقًا، وإن تكررت فتواصل مع الدعم."
    : "Channel connection is not available right now — this is not your account. Try again later, and contact support if it repeats.";
}

/** Map channel connect or OAuth error strings to actionable sentences.
 *
 * Settings-quality D23: the owner must never read raw backend English
 * ("Messenger is not connected" in red). Known states get their own Arabic
 * sentence; Arabic backend wording passes through; anything else in an
 * Arabic UI becomes one honest generic sentence instead of leaking English.
 * The 24-hour-window and token-expiry wordings match friendlySendError. */
export function friendlyChannelError(raw, isAr) {
  const detail = String(raw || "");
  if (isInternalConfigError(detail)) return channelUnavailableError(isAr);
  if (/is not connected|not connected|no .* integration/i.test(detail)) {
    return isAr
      ? "هذه القناة غير مربوطة بعد — اربطها أولًا من الزر أعلاه، ثم عد وعدّل هنا."
      : "This channel is not connected yet — connect it first, then come back to edit this.";
  }
  if (/\b190\b|token.*expir|expir.*token|session has expired/i.test(detail)) {
    return isAr
      ? "انتهت صلاحية الاتصال بالقناة — أعد الربط من الإعدادات ثم أعد المحاولة."
      : "The channel connection expired — reconnect it in Settings, then retry.";
  }
  if (/24.?hour|outside.*window|131047|131030/i.test(detail)) {
    return isAr
      ? "مرّت أكثر من ٢٤ ساعة على آخر رسالة من العميل — أرسل قالبًا معتمدًا بدل الرسالة العادية."
      : "More than 24 hours passed since the customer's last message — send an approved template instead.";
  }
  if (detail.includes("plan does not include") || detail.includes("لا تشمل قناة")) {
    return isAr
      ? "باقتك الحالية لا تشمل هذه القناة، فلم يبدأ الربط أصلًا. رقِّ باقتك من الإعدادات ← الخطة والفوترة، ثم ارجع واربط القناة."
      : "Your current plan does not include this channel, so linking never started. Upgrade in Settings → Billing, then come back and connect it.";
  }
  if (detail.includes("Telegram rejected this bot token") || detail.includes("rejected these credentials")) {
    return isAr
      ? "رمز البوت غير صحيح أو تم رفضه من قِبل المزود. تأكد من نسخ الرمز بالكامل وبدقة من @BotFather."
      : "The bot token was rejected by the provider. Please verify and copy the complete token.";
  }
  if (detail.includes("Telegram webhook security is not configured")) {
    return isAr
      ? "إعداد أمان ويبهوك تيليجرام غير مكتمل على الخادم."
      : "Telegram webhook security is not configured on the server.";
  }
  if (detail.includes("Could not reach Telegram")) {
    return isAr
      ? "تعذر الاتصال بخوادم تيليجرام للتحقق من الاتصال. يرجى إعادة المحاولة."
      : "Could not reach Telegram to verify the connection. Please try again.";
  }
  const mapped = friendlyMetaError(detail, isAr);
  if (isAr && mapped === detail && detail && !/[\u0600-\u06FF]/.test(detail)) {
    return "حصلت مشكلة في القناة — أعد المحاولة، وإن تكررت تواصل مع الدعم.";
  }
  return mapped;
}

export function isMetaOAuthPopupMessage(event, popup, origin) {
  return event?.origin === origin && event?.source === popup;
}

/**
 * Embedded Signup launch extras, pinned to v4.
 *
 * On v5 WhatsApp Business app onboarding (coexistence) is ON by default, so even the
 * standard new-number journey was routed into the app-onboarding flow, which Meta
 * refuses for this app ("Fihrist cannot onboard customers yet") before any number
 * step. On v4 the flow is plain Embedded Signup unless `featureType` asks for app
 * onboarding, so coexistence is opt-in per journey and the standard path stays
 * standard. Do not send the legacy `sessionInfoVersion` (a v2 callback input).
 */
export function whatsappSignupExtras(method) {
  return {
    setup: {},
    version: "v4",
    ...(method === "coexistence"
      ? { featureType: "whatsapp_business_app_onboarding" }
      : {}),
  };
}

export function extractWhatsAppSignupIds(session) {
  const messagingAccountIds = Array.isArray(session?.messaging_account_ids)
    ? session.messaging_account_ids
    : [];
  return {
    wabaId: String(session?.waba_id || session?.wabaId || messagingAccountIds[0] || ""),
    phoneNumberId: String(session?.phone_number_id || session?.phoneNumberId || ""),
  };
}

/** What to tell the shop after a WhatsApp connect, from what Meta said about the number.
 *
 * The server decides `onboarding_mode` from `is_on_biz_app` + `platform_type`; this only turns that
 * answer into one honest sentence. `not_on_business_app` is NOT an error — the channel is connected
 * and works — but the shop has to know that replies typed in the phone app will not appear here,
 * because that is the one promise coexistence makes and Cloud API alone cannot keep.
 */
export function whatsappConnectedNotice(result, isAr) {
  const mode = String(result?.onboarding_mode || "");
  const status = String(result?.coexistence_status || "");
  if (mode === "coexistence" || status === "verified") {
    return isAr
      ? "تم ربط رقم واتساب. التطبيق على الهاتف يعمل كما هو، وردودك من الهاتف ستظهر هنا كرسائل بشرية."
      : "The WhatsApp number is connected. The phone app keeps working, and replies you type there appear here as human messages.";
  }
  if (status === "not_on_business_app") {
    return isAr
      ? "تم ربط الرقم عبر Cloud API. وتفيد Meta أن الرقم غير مسجل على تطبيق WhatsApp Business، فلن تظهر هنا ردود من الهاتف — اربط الرقم من تطبيق WhatsApp Business إن أردت الجمع بينهما."
      : "The number is connected over the Cloud API. Meta reports it is not on the WhatsApp Business app, so replies from the phone will not appear here. Link it from the WhatsApp Business app if you want both together.";
  }
  return isAr ? "تم ربط رقم واتساب بنجاح." : "The WhatsApp number is connected.";
}

/** Map the marker the OAuth callback appended onto a sentence the operator can act on. */
export function friendlyMetaError(raw, isAr) {
  const detail = String(raw || "");
  if (isInternalConfigError(detail)) return channelUnavailableError(isAr);
  if (/invalid platform app/i.test(detail)) {
    return isAr
      ? "إعداد تطبيق Meta عندنا غير مكتمل لهذه القناة (منتج/صلاحيات إنستجرام أو بيانات التطبيق). ليست هذه مشكلة في حسابك — أعد المحاولة لاحقًا، وإن تكررت تواصل مع الدعم واذكر اسم القناة."
      : "Our Meta app setup is incomplete for this channel (Instagram product/permissions or app credentials). This is not your account — retry later, and if it repeats contact support naming the channel.";
  }
  if (detail.includes("plan does not include") || detail.includes("لا تشمل قناة")) {
    return friendlyChannelError(detail, isAr);
  }
  if (detail.includes("Invalid Scopes")) {
    return channelUnavailableError(isAr);
  }
  if (detail.includes("No messaging-capable page") || detail.includes("لم يتم العثور على أي صفحة")) {
    return isAr
      ? "لم يتم العثور على أي صفحة فيسبوك تدعم المراسلة في حسابك، أو لم يتم تحديد الصفحة أثناء منح الصلاحيات."
      : "No messaging-capable Facebook page was authorized on your account.";
  }
  if (detail.includes("غير مرتبطة بحساب إنستجرام") || detail.includes("No Instagram professional account")) {
    return isAr
      ? "صفحة فيسبوك غير مرتبطة بحساب إنستجرام احترافي — يرجى ربط حساب إنستجرام بالصفحة أولاً من Meta Business Suite."
      : "No Instagram professional account is linked to the authorized Facebook page.";
  }
  if (detail.startsWith("access_denied")) {
    return isAr
      ? "لم تُمنح صلاحيات فيسبوك: إما أن الموافقة أُلغيت، أو التطبيق في وضع التطوير وحسابك ليس Tester أو Admin عليه. أضف الحساب من Meta Developer Console ثم أعد المحاولة."
      : "Meta did not grant the permissions: either the consent was cancelled, or the app is in development mode and your account is not a tester or admin of it. Add the account in the Meta Developer Console, then retry.";
  }
  if (detail.includes("redirect_uri")) {
    return channelUnavailableError(isAr);
  }
  if (detail === "invalid_state") {
    return isAr
      ? "انتهت صلاحية نافذة ربط فيسبوك (عشر دقائق). أعد المحاولة من الزر."
      : "The Facebook connect window (10 minutes) expired. Press connect again.";
  }
  if (detail === "missing_code_or_state" || detail === "invalid_provider") {
    return isAr
      ? "أُلغيت العملية أو عاد ربط فيسبوك بلا بيانات مكتملة. أعد المحاولة."
      : "The Facebook connect returned without a complete response. Retry.";
  }
  if (detail.startsWith("meta_unavailable")) {
    // Meta (or the path to it) was down or rate limiting. Nothing is wrong with the setup.
    return isAr
      ? "خوادم فيسبوك لا تستجيب الآن. هذه ليست مشكلة في الإعدادات، أعد المحاولة بعد دقيقة."
      : "Meta is not responding right now. This is not a setup problem. Try again in a minute.";
  }
  if (detail.startsWith("meta_exchange_failed")) {
    return isAr
      ? "فشل تبادل رمز التفويض مع خوادم فيسبوك. تحقق من إعدادات التطبيق ثم أعد المحاولة."
      : "The authorization code could not be exchanged with Meta. Check the app settings, then retry.";
  }
  if (isAr && detail && !/[\u0600-\u06FF]/.test(detail)) {
    return "حصلت مشكلة أثناء الربط — أعد المحاولة، وإن تكررت تواصل مع الدعم.";
  }
  return detail;
}

/** Map a failed SEND to a sentence the shop owner can act on (UX B1).
 *
 * The worker stores the provider's refusal verbatim (`whatsapp send failed:
 * 400 {"error": {"code": 131030, ...}}`), which is support evidence, not
 * something to print under a bubble. The code meanings follow the backend
 * catalog in `app/core/meta_diagnostics.py` (`_GRAPH_RULES`); the visible
 * line is always one of these sentences, and the raw text stays in the
 * `title` attribute for support. A failure the server wrote itself
 * ("blocked by messaging policy: ...") carries no code and no JSON, so it is
 * already human-readable and is shown as-is. Anything unclassifiable gets
 * the generic sentence, never the raw JSON.
 */
export function friendlySendError(raw, errorCode, isAr) {
  const detail = String(raw || "");
  // Number(null) is 0, and 0 is an integer — so a missing errorCode must be
  // detected BEFORE the conversion, or the regex recovery below never runs
  // and every code-less failure falls through to the generic sentence.
  const parsed = errorCode === null || errorCode === undefined || errorCode === "" ? NaN : Number(errorCode);
  let code = Number.isInteger(parsed) && parsed !== 0 ? parsed : NaN;
  if (!Number.isInteger(code)) {
    const found = detail.match(/"code"\s*:\s*(-?\d+)/);
    code = found ? Number(found[1]) : NaN;
  }
  const rateLimited = new Set([4, 17, 32, 613, 80007, 130429]);
  if (Number.isInteger(code) && rateLimited.has(code)) {
    return isAr
      ? "فيسبوك يحدّ من الإرسال مؤقتًا — انتظر قليلًا ثم أعد المحاولة"
      : "Meta is rate-limiting sends for now — wait a moment, then retry";
  }
  const byCode = {
    131030: isAr
      ? "العميل لم يراسلك منذ أكثر من ٢٤ ساعة — أرسل قالبًا معتمدًا"
      : "The customer hasn't messaged you in over 24 hours — send an approved template",
    131047: isAr
      ? "مرّت أكثر من ٢٤ ساعة على آخر رسالة من العميل — أرسل قالبًا معتمدًا بدل الرسالة العادية"
      : "More than 24 hours passed since the customer's last message — send an approved template instead of a plain message",
    131026: isAr
      ? "تعذّر الوصول إلى هذا العميل — تأكد من الرقم وحاول مجددًا"
      : "This customer could not be reached — check the number and try again",
    190: isAr
      ? "انتهت صلاحية الاتصال بالقناة — أعد الربط من الإعدادات ثم أعد الإرسال"
      : "The channel connection expired — reconnect it in Settings, then retry",
    131052: isAr
      ? "تعذّر إرسال الوسائط — جرّب ملفًا آخر أو أعد المحاولة"
      : "The media could not be sent — try a different file or retry",
    131053: isAr
      ? "تعذّر إرسال الوسائط — جرّب ملفًا آخر أو أعد المحاولة"
      : "The media could not be sent — try a different file or retry",
    10: isAr
      ? "التطبيق فقد صلاحية الإرسال على هذه القناة — أعد الربط"
      : "The app lost permission to send on this channel — reconnect it",
    200: isAr
      ? "التطبيق فقد صلاحية الإرسال على هذه القناة — أعد الربط"
      : "The app lost permission to send on this channel — reconnect it",
    299: isAr
      ? "التطبيق فقد صلاحية الإرسال على هذه القناة — أعد الربط"
      : "The app lost permission to send on this channel — reconnect it",
    368: isAr
      ? "قيّدت Meta هذا الحساب مؤقتًا — راجع جودة الحساب في Meta ثم أعد المحاولة"
      : "Meta temporarily restricted this account — check its quality in Meta, then retry",
    131031: isAr
      ? "قيّدت Meta هذا الحساب مؤقتًا — راجع جودة الحساب في Meta ثم أعد المحاولة"
      : "Meta temporarily restricted this account — check its quality in Meta, then retry",
  };
  if (Number.isInteger(code) && Object.prototype.hasOwnProperty.call(byCode, code)) {
    return byCode[code];
  }
  if (/rate.?limit|too many requests|temporarily|429/i.test(detail)) {
    return isAr
      ? "فيسبوك يحدّ من الإرسال مؤقتًا — انتظر قليلًا ثم أعد المحاولة"
      : "Meta is rate-limiting sends for now — wait a moment, then retry";
  }
  if (detail.includes("{") || detail.includes('"error"')) {
    return isAr
      ? "فشل الإرسال — أعد المحاولة، وإن تكرر تواصل مع الدعم"
      : "Failed to send — retry, and contact support if it keeps failing";
  }
  return (
    detail ||
    (isAr ? "فشل الإرسال" : "Failed to send")
  );
}

/** "Expires in N days" / "expired N days ago" next to the bare date (UX S3).
 *
 * A date alone does not say how urgent the reconnect is; the relative part
 * does. Arabic day counts follow the usual forms (يوم واحد / يومين /
 * أيام / يومًا). `now` is injectable for tests.
 */
export function tokenExpiryRelative(expiresAt, isAr, now = Date.now()) {
  const expiry = new Date(expiresAt).getTime();
  if (Number.isNaN(expiry)) return "";
  const daysLeft = Math.ceil((expiry - now) / 86_400_000);
  if (daysLeft > 0) {
    if (!isAr) return `expires in ${daysLeft} day${daysLeft === 1 ? "" : "s"}`;
    if (daysLeft === 1) return "ينتهي خلال يوم واحد";
    if (daysLeft === 2) return "ينتهي خلال يومين";
    if (daysLeft <= 10) return `ينتهي خلال ${daysLeft} أيام`;
    return `ينتهي خلال ${daysLeft} يومًا`;
  }
  const ago = Math.max(0, Math.floor((now - expiry) / 86_400_000));
  if (!isAr) return ago === 0 ? "expired today" : `expired ${ago} day${ago === 1 ? "" : "s"} ago`;
  if (ago === 0) return "انتهى اليوم";
  if (ago === 1) return "انتهى منذ يوم واحد";
  if (ago === 2) return "انتهى منذ يومين";
  if (ago <= 10) return `انتهى منذ ${ago} أيام`;
  return `انتهى منذ ${ago} يومًا`;
}

/** Open a centered popup window. */
/**
 * How long the one-time code may wait for the signup window to report the new number.
 *
 * Meta's authorization code lives about five minutes, and the connect only goes to the server when
 * the code AND the window's own report have both arrived. The report used to be allowed ten minutes,
 * so an owner who lingered in the window held a code that had already died: the server then said
 * "Meta rejected the authorization code" about a number that was in fact created. Give up a little
 * inside the code's life and say what happened instead.
 */
export const SIGNUP_REPORT_WAIT_MS = 4 * 60 * 1000;

/** The whole signup window, from opening it to the report. Longer than the code's wait on purpose. */
export const SIGNUP_WINDOW_MS = 10 * 60 * 1000;

/**
 * How long the authorization code may still take AFTER the signup window has
 * reported FINISH. The report clears the whole-window timer, so without this
 * bound a login callback that never fires after FINISH left the connect
 * hanging forever with the button stuck on "connecting" (live review). The
 * callback normally lands within seconds of the report.
 */
export const SIGNUP_CODE_WAIT_AFTER_FINISH_MS = 60 * 1000;

/** What the owner is told when the code outlived the wait for the signup report. */
export function signupCodeExpiredError(isAr) {
  return new Error(
    isAr
      ? "انتهت صلاحية رمز التفويض قبل أن تكتمل الخطوات في نافذة فيسبوك. أعد المحاولة وأكملها خلال دقائق قليلة."
      : "The authorization expired before the steps in the Facebook window were finished. Try again and finish them within a few minutes."
  );
}

/**
 * What to tell the owner when Meta's signup window reports CANCEL or ERROR.
 *
 * Both used to read "cancelled", so a refusal by Meta looked like the owner closing the window and
 * the reason (and the id support needs) was thrown away. A CANCEL names the step the owner left on;
 * an ERROR carries Meta's own message and ids, shown as they are.
 */
export function whatsappSignupInterruption(payload, isAr) {
  const data = payload?.data && typeof payload.data === "object" ? payload.data : {};
  const text = (value) => (typeof value === "string" || typeof value === "number" ? String(value).trim() : "");
  if (payload?.event === "ERROR") {
    const message = text(data.error_message);
    const code = text(data.error_id) || text(data.error_code);
    const session = text(data.session_id);
    const reference = [code && `${isAr ? "رمز" : "code"} ${code}`, session && `${isAr ? "جلسة" : "session"} ${session}`]
      .filter(Boolean)
      .join(" · ");
    const head = isAr ? "رفضت Meta إكمال ربط واتساب." : "Meta could not complete the WhatsApp signup.";
    const body = message || (isAr ? "لم تذكر Meta السبب." : "Meta gave no reason.");
    return new Error(`${head} ${body}${reference ? ` (${reference})` : ""}`);
  }
  const step = text(data.current_step);
  if (step) {
    return new Error(
      isAr
        ? `أُغلقت نافذة الربط عند الخطوة "${step}" قبل اكتمالها.`
        : `The signup window was closed at the "${step}" step, before it finished.`
    );
  }
  return new Error(isAr ? "أُغلقت نافذة الربط قبل اكتمالها." : "The signup window was closed before it finished.");
}

/** What FB.login's answer means for the WhatsApp connect.
 *  Facebook calls back as soon as its window is closed or refused, with no code. That is final, so
 *  the button must be freed now, like Facebook/Messenger/Instagram do when their window closes, and
 *  not after the 10 minute signup timeout. A window that stopped on a message from Meta itself
 *  ("can't onboard customers right now") ends here too, so the reason names the Meta app. */
export function whatsappLoginOutcome(response, isAr) {
  const code = response?.authResponse?.code;
  if (code) return { code };
  return {
    error: new Error(isAr
      ? "لم يكتمل الربط في نافذة فيسبوك. إن توقفت النافذة عند عبارة «ليس بإمكان التطبيق تأهيل العملاء الآن» فتأكد أن حسابك مسجّل Tester/Admin على تطبيق ميتا (التطبيق يعمل حاليًا في وضع التطوير، فلا يربط إلا حسابات الاختبار) وليس عطلًا هنا. وإن ظهرت «App not active» فالتطبيق غير مفعّل. غير ذلك أعد المحاولة."
      : "The Facebook window closed before the connect finished. If it stopped on \"can't onboard customers right now\", make sure your account is a Tester/Admin on the Meta app (it currently runs in development mode, so only test accounts can connect). If it said \"App not active\", the app is switched off. Otherwise try again."),
  };
}

/** A line shown under the "Connecting…" banner once WhatsApp has waited long enough that the window is
 *  probably parked on a message from Meta. Facebook/Messenger/Instagram watch their window and free the
 *  button when it closes; WhatsApp's Facebook window gives no signal while it sits on that message, so
 *  without this the page just spins. */
export const CONNECTING_HINT_AFTER_MS = 45_000;
export function connectingHint(elapsedMs, channelId, isAr) {
  if (channelId !== "whatsapp" || elapsedMs < CONNECTING_HINT_AFTER_MS) return "";
  return isAr
    ? "إذا توقفت نافذة فيسبوك عند رسالة من Meta مثل «ليس بإمكان التطبيق تأهيل العملاء الآن»، فتأكد من تسجيل حسابك مختبِرًا أو مسؤولًا على تطبيق Meta، إذ يعمل التطبيق حاليًا في وضع التطوير ولا يربط إلا حسابات الاختبار. أغلق النافذة ثم أعد المحاولة، أو ألغِ الربط من الزر أدناه."
    : "If the Facebook window stopped on a message from Meta such as \"can't onboard customers right now\", make sure your account is a Tester/Admin on the Meta app (development mode: test accounts only). Close the window and retry; contact support if it repeats.";
}

export function openCenteredPopup(url, name, w = 600, h = 700) {
  const left = window.screenX + (window.outerWidth - w) / 2;
  const top = window.screenY + (window.outerHeight - h) / 2;
  return window.open(
    url,
    name,
    `width=${w},height=${h},left=${Math.max(0, left)},top=${Math.max(0, top)},scrollbars=yes,resizable=yes`
  );
}

export function withTimeout(promise, timeoutMs, message) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => {
      timer = window.setTimeout(() => reject(new Error(message)), timeoutMs);
    }),
  ]).finally(() => window.clearTimeout(timer));
}
