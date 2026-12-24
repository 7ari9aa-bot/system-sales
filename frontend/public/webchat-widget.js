/* FIHRIST website-chat widget (hosted iframe).
 *
 * The shop pastes an iframe pointing at
 *   https://fihrist.world/webchat-widget.html?key=PUBLIC_KEY&lang=ar
 * The widget talks to the same-origin public webchat API
 * (/api/v1/webchat/{key}/messages): the first message mints a
 * server-issued visitor token, kept in localStorage (sessionStorage,
 * then memory, as fallbacks — third-party storage partitioning may
 * reset it in some browsers, which simply starts a new conversation).
 * Replies are polled while the panel is open. No external assets.
 */
(function () {
  "use strict";
  var params = new URLSearchParams(window.location.search);
  var key = params.get("key") || "";
  var lang = params.get("lang") === "en" ? "en" : "ar";
  var shop = params.get("shop") || "";
  var STR = {
    ar: {
      chat: "محادثة المحل",
      sub: "ابعت سؤالك وهنرد عليك هنا",
      placeholder: "اكتب رسالتك…",
      send: "إرسال",
      empty: "أهلًا بيك 👋 اكتب سؤالك عن أي منتج أو مقاس وهنرد عليك.",
      error: "الرسالة ما اتبعتتش. اتأكد من النت وحاول مرة أخرى.",
      noKey: "المحادثة مش مهيأة لسه.",
    },
    en: {
      chat: "Shop chat",
      sub: "Ask us anything, we reply here",
      placeholder: "Write your message…",
      send: "Send",
      empty: "Hello 👋 Ask about any product or size and we will reply.",
      error: "Your message was not sent. Check your connection and try again.",
      noKey: "Chat is not configured yet.",
    },
  }[lang];

  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";

  var bubble = document.getElementById("bubble");
  var panel = document.getElementById("panel");
  var messagesEl = document.getElementById("messages");
  var input = document.getElementById("input");
  var sendBtn = document.getElementById("send");
  var errorEl = document.getElementById("error");
  document.getElementById("shop-name").textContent = shop || STR.chat;
  document.getElementById("shop-sub").textContent = STR.sub;
  bubble.setAttribute("aria-label", STR.chat);
  panel.setAttribute("aria-label", STR.chat);
  input.placeholder = STR.placeholder;
  input.setAttribute("aria-label", STR.placeholder);
  sendBtn.textContent = STR.send;

  var storageKey = "fihrist-webchat:" + key;
  var memoryToken = "";
  function readToken() {
    try {
      return window.localStorage.getItem(storageKey) || "";
    } catch (e) {
      try {
        return window.sessionStorage.getItem(storageKey) || memoryToken;
      } catch (e2) {
        return memoryToken;
      }
    }
  }
  function saveToken(token) {
    memoryToken = token;
    try {
      window.localStorage.setItem(storageKey, token);
    } catch (e) {
      try {
        window.sessionStorage.setItem(storageKey, token);
      } catch (e2) {
        /* memory only */
      }
    }
  }

  var seen = {};
  var cursor = null;
  var pollTimer = null;

  function showError(text) {
    errorEl.textContent = text || "";
    errorEl.style.display = text ? "block" : "none";
  }

  function renderEmpty() {
    if (messagesEl.children.length) return;
    var hint = document.createElement("p");
    hint.className = "hint";
    hint.id = "empty-hint";
    hint.textContent = key ? STR.empty : STR.noKey;
    messagesEl.appendChild(hint);
  }

  function appendMessage(message) {
    if (!message || seen[message.id]) return;
    seen[message.id] = true;
    var hint = document.getElementById("empty-hint");
    if (hint) hint.remove();
    var el = document.createElement("div");
    el.className = "msg " + (message.direction === "inbound" ? "me" : "shop");
    if (message.media_url && /^https:\/\//.test(message.media_url)) {
      var img = document.createElement("img");
      img.src = message.media_url;
      img.alt = "";
      el.appendChild(img);
    }
    if (message.body) {
      var text = document.createElement("span");
      text.textContent = message.body;
      el.appendChild(text);
    }
    messagesEl.appendChild(el);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function headers() {
    var token = readToken();
    return token ? { Authorization: "Bearer " + token } : {};
  }

  function poll() {
    if (!key || !readToken()) return;
    var url = "/api/v1/webchat/" + encodeURIComponent(key) + "/messages?limit=50";
    if (cursor) url += "&after=" + encodeURIComponent(cursor);
    fetch(url, { headers: headers() })
      .then(function (res) {
        if (!res.ok) throw new Error("poll " + res.status);
        return res.json();
      })
      .then(function (data) {
        (data.items || []).forEach(appendMessage);
        if (data.next_cursor) cursor = data.next_cursor;
      })
      .catch(function () {
        /* a failed poll is silent; the next tick retries */
      });
  }

  function setOpen(open) {
    panel.classList.toggle("open", open);
    bubble.setAttribute("aria-expanded", String(open));
    if (open) {
      renderEmpty();
      poll();
      if (!pollTimer) pollTimer = window.setInterval(poll, 4000);
      input.focus();
    } else if (pollTimer) {
      window.clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  bubble.addEventListener("click", function () {
    setOpen(!panel.classList.contains("open"));
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && panel.classList.contains("open")) setOpen(false);
  });

  document.getElementById("composer").addEventListener("submit", function (event) {
    event.preventDefault();
    var body = input.value.trim();
    if (!body || !key) return;
    sendBtn.disabled = true;
    showError("");
    fetch("/api/v1/webchat/" + encodeURIComponent(key) + "/messages", {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, headers()),
      body: JSON.stringify({
        body: body,
        client_message_id: "w" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10),
      }),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("send " + res.status);
        return res.json();
      })
      .then(function (data) {
        if (data.session_token) saveToken(data.session_token);
        input.value = "";
        poll();
      })
      .catch(function () {
        showError(STR.error);
      })
      .finally(function () {
        sendBtn.disabled = false;
        input.focus();
      });
  });

  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      document.getElementById("composer").requestSubmit();
    }
  });
})();
