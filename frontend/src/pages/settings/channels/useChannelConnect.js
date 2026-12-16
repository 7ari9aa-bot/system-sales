/**
 * Channel connect orchestration: Meta's Embedded Signup for WhatsApp, the popup OAuth for
 * Instagram/Messenger/Facebook, and the page-choice hand-off.
 *
 * Extracted from ChannelsSettings unchanged so the screen keeps rendering and this hook keeps
 * the provider handshake. It owns the popup timers, so unmounting closes them.
 */
import React from "react";
import { api } from "@/lib/api";
import {
  META_OAUTH_CHANNELS,
  META_OAUTH_RESULT,
  SIGNUP_CODE_WAIT_AFTER_FINISH_MS,
  SIGNUP_REPORT_WAIT_MS,
  SIGNUP_WINDOW_MS,
  WA_SIGNUP_EVENT,
  extractWhatsAppSignupIds,
  friendlyChannelError,
  friendlyMetaError,
  isMetaOAuthPopupMessage,
  isMetaSignupMessage,
  loadFacebookSdk,
  metaOauthProvider,
  openCenteredPopup,
  signupCodeExpiredError,
  whatsappConnectedNotice,
  whatsappSignupExtras,
  whatsappLoginOutcome,
  whatsappSignupInterruption,
  withTimeout,
} from "@/pages/settings/channels/channelHelpers";

export function useChannelConnect({ isAr, reload }) {
  const [metaConnecting, setMetaConnecting] = React.useState("");
  // How the merchant links Instagram: "login" (Instagram Login) or "facebook" (via a Page).
  const [instagramMethod, setInstagramMethod] = React.useState("login");
  // Two WhatsApp journeys, the merchant picks: "coexistence" (the existing
  // WhatsApp Business app number, app keeps working — the default) or
  // "cloud_api" (standard Embedded Signup: a new number, or one not registered
  // on WhatsApp, working from FIHRIST only). See whatsappSignupExtras for how
  // each is launched on Embedded Signup v4.
  const [whatsappMethod, setWhatsappMethod] = React.useState("coexistence");
  const [connectingMs, setConnectingMs] = React.useState(0);
  React.useEffect(() => {
    if (!metaConnecting) { setConnectingMs(0); return undefined; }
    const startedAt = Date.now();
    const tick = window.setInterval(() => setConnectingMs(Date.now() - startedAt), 5000);
    return () => window.clearInterval(tick);
  }, [metaConnecting]);
  const [whatsappSdkLoading, setWhatsappSdkLoading] = React.useState(true);
  const [whatsappSdkError, setWhatsappSdkError] = React.useState("");
  const whatsappSignupRef = React.useRef(null);
  const whatsappAbortRef = React.useRef(null);
  const metaPopupRef = React.useRef(null);
  const metaPollTimerRef = React.useRef(null);
  const metaTimeoutRef = React.useRef(null);
  const [formError, setFormError] = React.useState("");
  // The owner ticked several Pages: the connect waits here for the one to use.
  const [pageChoice, setPageChoice] = React.useState(null);
  const [pageChoiceBusy, setPageChoiceBusy] = React.useState(false);
  const [pageChoiceError, setPageChoiceError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  // A WhatsApp attempt that ended without connecting (Meta window parked,
  // closed, timed out, or cancelled): the screens offer an explicit retry
  // button beside the error instead of leaving the owner to hunt for Connect.
  const [whatsappConnectFailed, setWhatsappConnectFailed] = React.useState(false);

  const clearMetaConnectTimers = React.useCallback((closePopup = false) => {
    if (metaPollTimerRef.current) window.clearInterval(metaPollTimerRef.current);
    if (metaTimeoutRef.current) window.clearTimeout(metaTimeoutRef.current);
    metaPollTimerRef.current = null;
    metaTimeoutRef.current = null;
    const popup = metaPopupRef.current;
    metaPopupRef.current = null;
    if (closePopup && popup && !popup.closed) popup.close();
  }, []);

  React.useEffect(() => () => clearMetaConnectTimers(true), [clearMetaConnectTimers]);

  async function choosePage(pageId) {
    if (!pageChoice) return;
    setPageChoiceBusy(true);
    setPageChoiceError("");
    try {
      const result = await api("/integrations/meta/oauth/choose-page", {
        method: "POST",
        body: { ticket: pageChoice.ticket, page_id: pageId },
      });
      const connected = String(result?.connected || "");
      const pageName = connected.includes(":") ? connected.slice(connected.indexOf(":") + 1) : connected;
      setPageChoice(null);
      setNotice(
        isAr
          ? `تم ربط صفحة ${pageName || "فيسبوك"} بنجاح.`
          : `Connected the page ${pageName || "Facebook"} successfully.`
      );
      setFormError("");
      void reload().catch(() => {});
    } catch (chooseError) {
      // The ticket works once, so a refusal means pressing connect again; say so plainly.
      setPageChoiceError(friendlyChannelError(chooseError?.message, isAr) || (isAr ? "تعذر ربط الصفحة. اضغط ربط من جديد." : "Could not connect that Page. Press connect again."));
    } finally {
      setPageChoiceBusy(false);
    }
  }

  function cancelPageChoice() {
    setPageChoice(null);
    setPageChoiceError("");
  }

  // Load Meta's config and SDK before the operator presses Connect. FB.login
  // opens Meta's consent popup, so waiting for network/SDK work inside the
  // click handler loses the browser's short-lived user activation.
  React.useEffect(() => {
    let mounted = true;
    setWhatsappSdkLoading(true);
    void api("/integrations/whatsapp/embedded-signup/start")
      .then(async (config) => {
        if (!config?.app_id || !config?.config_id) {
          throw new Error(
            isAr
              ? "ربط واتساب غير متاح حاليًا. حاول مرة أخرى لاحقًا أو تواصل مع الدعم."
              : "WhatsApp connection is not available right now. Try again later or contact support."
          );
        }
        const fb = await loadFacebookSdk(config.app_id, config.graph_version || "v27.0", isAr);
        return { fb, configId: config.config_id };
      })
      .then((prepared) => {
        if (!mounted) return;
        whatsappSignupRef.current = prepared;
        setWhatsappSdkError("");
      })
      .catch((prepareError) => {
        if (!mounted) return;
        whatsappSignupRef.current = null;
        setWhatsappSdkError(
          friendlyChannelError(prepareError?.message, isAr) ||
            (isAr ? "تعذر تجهيز ربط واتساب." : "Could not prepare WhatsApp signup.")
        );
      })
      .finally(() => {
        if (mounted) setWhatsappSdkLoading(false);
      });
    return () => {
      mounted = false;
      whatsappSignupRef.current = null;
    };
  }, [isAr]);

  // Listen for Meta OAuth popup results (postMessage / BroadcastChannel / storage).
  React.useEffect(() => {
    function handleResult(data) {
      if (!data || data.type !== META_OAUTH_RESULT) return;
      clearMetaConnectTimers(true);
      const { connected, error: oauthError, choose } = data;
      if (choose && typeof choose.ticket === "string" && Array.isArray(choose.pages) && choose.pages.length > 1) {
        setPageChoice({
          ticket: choose.ticket,
          provider: choose.provider,
          pages: choose.pages.map((page) => ({ id: String(page.id), name: String(page.name || page.id) })),
        });
        setPageChoiceError("");
        setFormError("");
        setMetaConnecting("");
        return;
      }
      if (connected) {
        const sep = connected.indexOf(":");
        const pageName = sep === -1 ? connected : connected.slice(sep + 1);
        setNotice(
          isAr
            ? `تم ربط صفحة ${pageName || "فيسبوك"} بنجاح.`
            : `Connected the page ${pageName || "Facebook"} successfully.`
        );
        setFormError("");
      } else if (oauthError) {
        setFormError(
          isAr
            ? `تعذر إكمال الربط: ${friendlyMetaError(oauthError, isAr)}`
            : `Could not complete the connect: ${friendlyMetaError(oauthError, isAr)}`
        );
      }
      setMetaConnecting("");
      void reload().catch(() => {});
    }

    function onMessage(event) {
      if (!isMetaOAuthPopupMessage(event, metaPopupRef.current, window.location.origin)) return;
      handleResult(event.data);
    }

    function onStorage(event) {
      if (event.key === "meta_oauth_result" && event.newValue) {
        try {
          const parsed = JSON.parse(event.newValue);
          localStorage.removeItem("meta_oauth_result");
          handleResult(parsed);
        } catch {}
      }
    }

    let bc = null;
    try {
      bc = new BroadcastChannel("meta_oauth");
      bc.onmessage = (event) => handleResult(event.data);
    } catch {}

    window.addEventListener("message", onMessage);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("message", onMessage);
      window.removeEventListener("storage", onStorage);
      if (bc) bc.close();
    };
  }, [reload, isAr, clearMetaConnectTimers]);

  // Also handle legacy URL params (in case the popup was blocked and the
  // callback redirected instead).
  const oauthHandled = React.useRef(false);
  React.useEffect(() => {
    if (oauthHandled.current) return;
    oauthHandled.current = true;
    const params = new URLSearchParams(window.location.search);
    const connected = params.get("meta_connected");
    const oauthError = params.get("meta_error");
    if (!connected && !oauthError) return;
    params.delete("meta_connected");
    params.delete("meta_error");
    const rest = params.toString();
    window.history.replaceState(null, "", window.location.pathname + (rest ? `?${rest}` : ""));
    if (connected) {
      const sep = connected.indexOf(":");
      const pageName = sep === -1 ? connected : connected.slice(sep + 1);
      setNotice(isAr
        ? `تم ربط صفحة ${pageName || "فيسبوك"} بنجاح.`
        : `Connected the page ${pageName || "Facebook"} successfully.`);
    } else {
      setFormError(isAr
        ? `تعذر إكمال الربط: ${friendlyMetaError(oauthError, isAr)}`
        : `Could not complete the connect: ${friendlyMetaError(oauthError, isAr)}`);
    }
    void reload().catch(() => {});
  }, [reload, isAr]);

  /** Connect WhatsApp via Embedded Signup (JS SDK popup).
   *
   * Two journeys on Embedded Signup v4: coexistence asks Meta for the Business
   * App onboarding flow (`whatsapp_business_app_onboarding`) on the merchant's
   * existing app number; the standard Cloud API journey sends no featureType
   * at all, so Meta runs plain Embedded Signup for a new/API-only number.
   *
   * What the number really is gets decided by Meta and comes back in `coexistence_status`:
   * `verified` means the app and FIHRIST both work on the number, `not_on_business_app` means the
   * number is Cloud API only. The notice says which one happened instead of implying that replies
   * typed in the app are mirrored when they are not.
   */
  async function connectWhatsApp(channel, method = whatsappMethod) {
    if (metaConnecting) return;
    const prepared = whatsappSignupRef.current;
    if (!prepared) {
      setFormError(whatsappSdkError || (isAr ? "تعذر تجهيز نافذة ربط واتساب. أعد تحميل الصفحة ثم حاول مجددًا." : "WhatsApp signup is not ready. Reload the page and try again."));
      return;
    }
    setMetaConnecting(channel.id);
    setWhatsappConnectFailed(false);
    setFormError("");
    setNotice("");
    try {
      const { fb, configId } = prepared;

      let resolveCode;
      let rejectCode;
      let rejectSession = () => {};
      let staleCodeTimer = null;
      let codeWaitTimer = null;
      let codeArrived = false;
      let signupReported = false;
      let cleanupSignup = () => {};
      const codePromise = new Promise((resolve, reject) => {
        resolveCode = resolve;
        rejectCode = (error) => {
          cleanupSignup();
          reject(error);
        };
      });
      const sessionPromise = new Promise((resolve, reject) => {
        rejectSession = reject;
        const timer = window.setTimeout(() => {
          cleanupSignup();
          reject(new Error(isAr ? "انتهت مهلة انتظار نافذة Meta دون رد. أغلق النافذة ثم أعد المحاولة من زر إعادة المحاولة." : "The Meta window did not respond within the time limit. Close it, then use the retry button."));
        }, SIGNUP_WINDOW_MS);

        function onMessage(event) {
          if (!isMetaSignupMessage(event)) return;
          let payload;
          try {
            payload = typeof event.data === "string" ? JSON.parse(event.data) : event.data;
          } catch {
            return;
          }
          if (payload?.type !== WA_SIGNUP_EVENT) return;
          if (payload.event === "CANCEL" || payload.event === "ERROR") {
            cleanupSignup();
            reject(whatsappSignupInterruption(payload, isAr));
            return;
          }
          if (payload.event === "FINISH") {
            signupReported = true;
            cleanupSignup();
            resolve(payload.data || {});
            armCodeWait();
          } else if (payload.event === "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING") {
            // Same success event as FINISH, on a number that already runs the WhatsApp Business
            // app: Meta has just put it in coexistence mode. Treating this as a rejection was the
            // old behaviour and it threw away a connection Meta had already made.
            signupReported = true;
            cleanupSignup();
            resolve({ ...(payload.data || {}), coexistence: true });
            armCodeWait();
          }
        }

        cleanupSignup = () => {
          window.clearTimeout(timer);
          if (staleCodeTimer) window.clearTimeout(staleCodeTimer);
          if (codeWaitTimer) window.clearTimeout(codeWaitTimer);
          window.removeEventListener("message", onMessage);
        };
        // The report just cleared the whole-window timer above. If the code
        // has not arrived yet it now has a bounded wait of its own —
        // otherwise a login callback that never fires after FINISH hangs
        // the connect (and the button) forever.
        function armCodeWait() {
          if (codeArrived) return;
          codeWaitTimer = window.setTimeout(() => {
            rejectCode(
              new Error(
                isAr
                  ? "انتهت مهلة الانتظار قبل وصول تأكيد Meta. أغلق النافذة ثم أعد المحاولة من زر إعادة المحاولة."
                  : "The wait timed out before Meta confirmed. Close the window, then use the retry button."
              )
            );
          }, SIGNUP_CODE_WAIT_AFTER_FINISH_MS);
        }
        window.addEventListener("message", onMessage);
        fb.login(
          (response) => {
            const outcome = whatsappLoginOutcome(response, isAr);
            if (outcome.code) {
              codeArrived = true;
              if (codeWaitTimer) window.clearTimeout(codeWaitTimer);
              resolveCode(outcome.code);
              // The code is alive for about five minutes; from now the report has until then.
              // When the report came first there is nothing left to wait for, so no timer starts.
              if (!signupReported) {
                staleCodeTimer = window.setTimeout(() => {
                  cleanupSignup();
                  rejectSession(signupCodeExpiredError(isAr));
                }, SIGNUP_REPORT_WAIT_MS);
              }
            } else {
              rejectCode(outcome.error);
            }
          },
          {
            config_id: configId,
            response_type: "code",
            override_default_response_type: true,
            extras: whatsappSignupExtras(method),
          }
        );
      });

      // Cancel must work in EVERY phase, not only while Meta's window is
      // open: after FINISH the owner may be waiting on our server, and a
      // cancel button that does nothing there is the same silent hang.
      // One abort promise races both waits; cancelling also tears down the
      // signup timers/listener so a late Meta message cannot revive it.
      let rejectAbort;
      const abortPromise = new Promise((_, reject) => { rejectAbort = reject; });
      whatsappAbortRef.current = () => {
        cleanupSignup();
        rejectAbort(new Error(isAr ? "أُلغي انتظار الربط. راجع حالة القناة، ويمكنك إعادة المحاولة من زر إعادة المحاولة." : "Connect wait cancelled. Check the channel status, or use the retry button."));
      };
      let authCode;
      let session;
      try {
        [authCode, session] = await Promise.race([Promise.all([codePromise, sessionPromise]), abortPromise]);
      } finally {
        cleanupSignup();
      }
      const { wabaId, phoneNumberId } = extractWhatsAppSignupIds(session);
      if (!wabaId || !phoneNumberId) {
        throw new Error(
          isAr
            ? "أكمل خطوات إنشاء رقم واتساب داخل نافذة فيسبوك، ثم أعد المحاولة."
            : "Finish creating the WhatsApp number inside the Facebook window, then retry."
        );
      }
      // The server independently verifies the number with Meta; this value never
      // overrides that proof (a Business app number still stores as coexistence).
      const result = await Promise.race([withTimeout(
        api("/integrations/whatsapp/embedded-signup/complete", {
          method: "POST",
          body: {
            code: authCode,
            waba_id: wabaId,
            phone_number_id: phoneNumberId,
            onboarding_mode: method,
          },
        }),
        30_000,
        isAr ? "استغرق تأكيد الربط من الخادم وقتًا أطول من المتوقع. راجع حالة القناة ثم أعد المحاولة." : "Confirming the connect took too long. Check the channel status, then retry."
      ), abortPromise]);
      setNotice(whatsappConnectedNotice(result, isAr));
      setWhatsappConnectFailed(false);
      setMetaConnecting("");
      await reload().catch(() => {});
    } catch (connectError) {
      setFormError(friendlyChannelError(connectError?.message, isAr) || (isAr ? "تعذر ربط واتساب." : "Could not connect WhatsApp."));
      setWhatsappConnectFailed(true);
      setMetaConnecting("");
    } finally {
      whatsappAbortRef.current = null;
    }
  }

  /** Connect a Meta channel (Instagram/Messenger/Facebook) via popup OAuth. */
  async function connectViaMeta(channel, popup) {
    if (metaConnecting) {
      if (popup && !popup.closed) popup.close();
      return;
    }
    if (!popup || popup.closed) {
      setFormError(isAr
        ? "تعذر فتح نافذة الربط — اسمح بالنوافذ المنبثقة لهذا الموقع ثم أعد المحاولة."
        : "Could not open the connect window. Allow popups for this site, then retry.");
      return;
    }
    metaPopupRef.current = popup;
    setMetaConnecting(channel.id);
    setFormError("");
    setNotice("");
    try {
      const { authorize_url: authorizeUrl } = await withTimeout(
        api(`/integrations/meta/oauth/start?provider=${encodeURIComponent(metaOauthProvider(channel.id, instagramMethod))}`),
        30_000,
        isAr ? "استغرق تجهيز نافذة الربط وقتًا أطول من المتوقع. أعد المحاولة." : "Preparing the connect window took too long. Please retry."
      );
      if (!authorizeUrl) {
        throw new Error(isAr ? "لم يصل رابط التفويض من الخادم." : "The server returned no authorize URL.");
      }
      if (!popup || popup.closed) {
        throw new Error(
          isAr
            ? "تعذر فتح نافذة الربط — تأكد من السماح بالنوافذ المنبثقة لهذا الموقع."
            : "Could not open the connect window — make sure popups are allowed for this site."
        );
      }
      // The popup is opened synchronously in the click handler so browser
      // popup blockers keep it attached to the user's gesture.
      popup.location.replace(authorizeUrl);
      metaPollTimerRef.current = window.setInterval(() => {
        if (popup.closed) {
          clearMetaConnectTimers();
          setMetaConnecting((prev) => {
            if (prev === channel.id) return "";
            return prev;
          });
          setFormError(isAr
            ? "أُغلقت نافذة الربط قبل وصول تأكيد. راجع حالة القناة أو أعد المحاولة."
            : "The connect window closed before confirmation arrived. Check the channel status or retry.");
          void reload().catch(() => {});
        }
      }, 800);
      metaTimeoutRef.current = window.setTimeout(() => {
        clearMetaConnectTimers(true);
        setMetaConnecting((prev) => prev === channel.id ? "" : prev);
        setFormError(isAr
          ? "انتهت مهلة ربط القناة. أعد المحاولة من زر الربط."
          : "The channel connection timed out. Start again from the connect button.");
        void reload().catch(() => {});
      }, 10 * 60 * 1000);
    } catch (connectError) {
      clearMetaConnectTimers(true);
      setFormError(
        friendlyChannelError(connectError?.message, isAr) ||
          (isAr ? "تعذر بدء الربط." : "Could not start the connect.")
      );
      setMetaConnecting("");
    }
  }

  /** Unified connect handler — routes to the right flow per channel type. */
  function handleConnect(channel, method) {
    if (channel.id === "whatsapp") {
      if (method) setWhatsappMethod(method);
      connectWhatsApp(channel, method);
    } else if (META_OAUTH_CHANNELS.has(channel.id)) {
      if (metaConnecting) return;
      const popup = openCenteredPopup("about:blank", "meta_oauth_popup");
      if (!popup || popup.closed) {
        setFormError(isAr
          ? "تعذر فتح نافذة الربط — اسمح بالنوافذ المنبثقة لهذا الموقع ثم أعد المحاولة."
          : "Could not open the connect window. Allow popups for this site, then retry.");
        return;
      }
      connectViaMeta(channel, popup);
    } else {
      // Manual credential entry (Telegram, Webchat)
      openConnection(channel);
    }
  }

  function cancelWhatsAppConnect() {
    if (whatsappAbortRef.current) whatsappAbortRef.current();
  }

  return {
    cancelWhatsAppConnect,
    whatsappConnectFailed,
    metaConnecting,
    setMetaConnecting,
    instagramMethod,
    setInstagramMethod,
    whatsappMethod,
    setWhatsappMethod,
    connectingMs,
    whatsappSdkLoading,
    whatsappSdkError,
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
  };
}
