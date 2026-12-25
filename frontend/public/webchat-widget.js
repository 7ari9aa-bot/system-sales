/* FIHRIST website-chat widget (hosted iframe).
 *
 * Embed via the loader (webchat-loader.js): the iframe is bubble-sized while
 * closed so it never blocks shop-page clicks, and grows on open via
 * postMessage. The old fixed-size iframe embed still works standalone.
 * The widget talks to the same-origin public webchat API
 * (/api/v1/webchat/{key}/...): the first message mints a server-issued
 * visitor token kept in localStorage (sessionStorage, then memory, as
 * fallbacks — third-party storage partitioning may reset it in some
 * browsers, which simply starts a new conversation). No external assets.
 */
(function () {
  "use strict";
  var params = new URLSearchParams(window.location.search);
  var key = params.get("key") || "";
  var lang = params.get("lang") === "en" ? "en" : "ar";
  var embedded = window.parent !== window;
  if (embedded) document.body.classList.add("embedded");

  var STR = {
    ar: {
      chat: "محادثة المحل", sub: "ابعت سؤالك وهنرد عليك هنا",
      placeholder: "اكتب رسالتك…", send: "إرسال", attach: "إرفاق ملف",
      empty: "أهلًا بيك 👋 اكتب سؤالك عن أي منتج أو مقاس وهنرد عليك.",
      error: "الرسالة ما اتبعتتش. اتأكد من النت وحاول مرة أخرى.",
      uploadError: "الملف ما اترفعش. جرّب ملف أصغر أو نوع تاني.",
      noKey: "المحادثة مش مهيأة لسه.",
      openNow: "المحل مفتوح دلوقتي — ابعت سؤالك", away: "برّه ساعات العمل — سيب رسالتك وهنرد أول ما نفتح",
      prechatTitle: "عرّفنا بنفسك", prechatSub: "عشان نعرف نرجعلك لو المحادثة اتقطعت.",
      name: "الاسم", phone: "رقم التليفون (اختياري)", email: "الإيميل (اختياري)",
      start: "ابدأ المحادثة", skip: "ابدأ من غير تعريف", nameRequired: "اكتب اسمك عشان نبدأ",
      older: "رسائل أقدم", end: "إنهاء", endConfirm: "إنهاء المحادثة؟", yes: "أيوه، أنهِ", no: "لأ، كمّل",
      ended: "المحادثة انتهت. شكرًا لتواصلك معانا 🌸",
      csatTitle: "قيّم المحادثة", csatSub: "رأيك بيفرق معانا.", csatComment: "تعليق (اختياري)",
      csatSend: "ابعت التقييم", csatThanks: "شكرًا على تقييمك ⭐",
      file: "ملف", read: "تمت القراءة", sent: "تم الإرسال", typing: "بيكتب…",
      privacy: "بنحفظ رمز جلسة في متصفحك عشان المحادثة تكمل، وبيانات التعريف اللي تكتبها ورسائلك عند المحل. عنوان IP بيُستخدم لمنع الإساءة.",
    },
    en: {
      chat: "Shop chat", sub: "Ask us anything, we reply here",
      placeholder: "Write your message…", send: "Send", attach: "Attach a file",
      empty: "Hello 👋 Ask about any product or size and we will reply.",
      error: "Your message was not sent. Check your connection and try again.",
      uploadError: "The file was not uploaded. Try a smaller file or another type.",
      noKey: "Chat is not configured yet.",
      openNow: "The shop is open now — ask away", away: "Outside working hours — leave a message and we will reply when we open",
      prechatTitle: "Introduce yourself", prechatSub: "So we can reach you if the chat drops.",
      name: "Name", phone: "Phone (optional)", email: "Email (optional)",
      start: "Start chat", skip: "Start without introducing", nameRequired: "Please write your name to start",
      older: "Older messages", end: "End", endConfirm: "End this chat?", yes: "Yes, end it", no: "No, keep chatting",
      ended: "This chat has ended. Thanks for reaching out 🌸",
      csatTitle: "Rate this chat", csatSub: "Your opinion matters to us.", csatComment: "Comment (optional)",
      csatSend: "Send rating", csatThanks: "Thanks for your rating ⭐",
      file: "File", read: "Read", sent: "Sent", typing: "typing…",
      privacy: "We store a session token in your browser so the chat can continue; your intro details and messages are kept by the shop. Your IP address is used to prevent abuse.",
    },
  }[lang];

  document.documentElement.lang = lang;
  document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";

  var $ = function (id) { return document.getElementById(id); };
  var bubble = $("bubble"), panel = $("panel"), messagesEl = $("messages"),
    input = $("input"), sendBtn = $("send"), errorEl = $("error"),
    badge = $("badge"), teaser = $("teaser"), typingEl = $("typing"),
    fileInput = $("file"), chip = $("attach-chip");
  $("shop-sub").textContent = STR.sub;
  var privacyNote = $("privacy-note");
  if (privacyNote) {
    privacyNote.textContent = STR.privacy + " ";
    var privacyLink = document.createElement("a");
    privacyLink.href = "/privacy";
    privacyLink.target = "_blank";
    privacyLink.rel = "noopener";
    privacyLink.textContent = lang === "en" ? "Privacy policy" : "سياسة الخصوصية";
    privacyNote.appendChild(privacyLink);
  }
  bubble.setAttribute("aria-label", STR.chat);
  panel.setAttribute("aria-label", STR.chat);
  input.placeholder = STR.placeholder;
  input.setAttribute("aria-label", STR.placeholder);
  sendBtn.setAttribute("aria-label", STR.send);
  $("attach").setAttribute("aria-label", STR.attach);
  $("end-chat").textContent = STR.end;

  /* ------------------------------------------------------------ storage */
  var storageKey = "fihrist-webchat:" + key;
  var memory = {};
  function storeGet(name) {
    try { return window.localStorage.getItem(storageKey + ":" + name) || memory[name] || ""; }
    catch (e) {
      try { return window.sessionStorage.getItem(storageKey + ":" + name) || memory[name] || ""; }
      catch (e2) { return memory[name] || ""; }
    }
  }
  function storeSet(name, value) {
    memory[name] = value;
    try { window.localStorage.setItem(storageKey + ":" + name, value); }
    catch (e) { try { window.sessionStorage.setItem(storageKey + ":" + name, value); } catch (e2) {} }
  }
  function readToken() { return storeGet("token"); }
  function identity() {
    try { return JSON.parse(storeGet("identity") || "null"); } catch (e) { return null; }
  }

  /* ------------------------------------------------------- page context */
  var pageContext = null;
  function referrerOrigin() {
    try { return document.referrer ? new URL(document.referrer).origin : ""; } catch (e) { return ""; }
  }
  function pageOrigin() {
    return (pageContext && pageContext.origin) || referrerOrigin() || window.location.origin;
  }
  window.addEventListener("message", function (event) {
    var data = event.data || {};
    if (data.type !== "fihrist-webchat-context") return;
    pageContext = data.context || null;
    if (!configLoaded) loadConfig();
  });
  function postState(state) {
    if (!embedded) return;
    window.parent.postMessage(
      {
        type: "fihrist-webchat", state: state, unread: unreadCount,
        position: config && config.widget ? config.widget.position : "end",
      }, "*"
    );
  }

  /* -------------------------------------------------------------- state */
  var config = null, configLoaded = false;
  var seen = {}, cursor = null, olderCursor = null, hasOlder = false;
  var pollTimer = null, unreadCount = 0, chatStatus = null;
  var pendingFile = null, csatShown = false, identitySent = !!identity();
  var lastTypingSent = 0;

  function headers(json) {
    var h = json ? { "Content-Type": "application/json" } : {};
    var token = readToken();
    if (token) h.Authorization = "Bearer " + token;
    return h;
  }
  function api(path, options) {
    return fetch("/api/v1/webchat/" + encodeURIComponent(key) + path, options || {});
  }
  function showError(text) {
    errorEl.textContent = text || "";
    errorEl.style.display = text ? "block" : "none";
  }

  /* ------------------------------------------------------------- config */
  function loadConfig() {
    if (!key) { renderEmpty(); return; }
    api("/config?origin=" + encodeURIComponent(pageOrigin()))
      .then(function (res) { if (!res.ok) throw new Error("config"); return res.json(); })
      .then(function (data) {
        config = data; configLoaded = true;
        if (!data.allowed) { bubble.style.display = "none"; teaser.classList.remove("show"); postState("hidden"); return; }
        var widget = data.widget || {};
        if (widget.color) document.documentElement.style.setProperty("--brand", widget.color);
        if (widget.position === "start") {
          bubble.style.insetInlineEnd = "auto"; bubble.style.insetInlineStart = "14px";
          panel.style.insetInlineEnd = "auto"; panel.style.insetInlineStart = "14px";
          teaser.style.insetInlineEnd = "auto"; teaser.style.insetInlineStart = "14px";
        }
        var shop = params.get("shop") || data.shop_name || STR.chat;
        $("shop-name").textContent = shop;
        $("shop-avatar").textContent = (shop || "ف").trim().charAt(0) || "ف";
        var away = data.away || {};
        $("shop-sub").textContent = away.has_hours
          ? (away.open_now ? STR.openNow : (away.away_text || STR.away))
          : STR.sub;
        if (data.uploads && data.uploads.accept) fileInput.accept = data.uploads.accept;
        scheduleProactive(widget);
        postState(panel.classList.contains("open") ? "open" : "closed");
        startPolling();
      })
      .catch(function () { /* defaults stand; sending still works */ startPolling(); });
  }

  function scheduleProactive(widget) {
    if (!widget.proactive_enabled || !widget.proactive_text) return;
    if (storeGet("proactive-dismissed") || readToken()) return;
    window.setTimeout(function () {
      if (panel.classList.contains("open") || storeGet("proactive-dismissed")) return;
      $("teaser-text").textContent = widget.proactive_text;
      teaser.classList.add("show");
      postState("teaser");
    }, (widget.proactive_delay_seconds || 20) * 1000);
  }
  function dismissTeaser() {
    teaser.classList.remove("show");
    storeSet("proactive-dismissed", "1");
    if (!panel.classList.contains("open")) postState("closed");
  }
  $("teaser-dismiss").addEventListener("click", function (event) {
    event.stopPropagation(); dismissTeaser();
  });
  teaser.addEventListener("click", function () { dismissTeaser(); setOpen(true); });
  teaser.addEventListener("keydown", function (event) {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); dismissTeaser(); setOpen(true); }
  });

  /* ------------------------------------------------------------ render */
  function renderEmpty() {
    if (messagesEl.querySelector(".msg, .card")) return;
    var hint = document.createElement("p");
    hint.className = "hint"; hint.id = "empty-hint";
    var welcome = config && config.widget && config.widget.welcome_text;
    hint.textContent = key ? (welcome || STR.empty) : STR.noKey;
    messagesEl.insertBefore(hint, typingEl);
  }
  function timeOf(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    return d.toLocaleTimeString(lang === "ar" ? "ar-EG" : "en", { hour: "numeric", minute: "2-digit" });
  }
  function mediaNode(message) {
    var url = message.media_url || "";
    if (!/^https:\/\//.test(url)) return null;
    var kind = message.content_type || "";
    var mime = message.media_type || "";
    var node = null;
    if (kind === "image" || mime.indexOf("image/") === 0) {
      node = document.createElement("img"); node.src = url; node.alt = message.filename || "";
      node.loading = "lazy";
    } else if (kind === "video" || mime.indexOf("video/") === 0) {
      node = document.createElement("video"); node.src = url; node.controls = true; node.preload = "metadata";
    } else if (kind === "voice" || mime.indexOf("audio/") === 0) {
      node = document.createElement("audio"); node.src = url; node.controls = true; node.preload = "metadata";
    } else if (kind === "file" || message.filename) {
      node = document.createElement("a");
      node.href = url; node.target = "_blank"; node.rel = "noopener noreferrer";
      node.className = "file"; node.textContent = "📎 " + (message.filename || STR.file);
    }
    return node;
  }
  function messageNode(message) {
    var el = document.createElement("div");
    var mine = message.direction === "inbound";
    el.className = "msg " + (message.sender_type === "system" ? "system" : mine ? "me" : "shop");
    el.dataset.id = message.id;
    var media = mediaNode(message);
    if (media) el.appendChild(media);
    if (message.body && !(media && message.body === message.filename)) {
      var text = document.createElement("span");
      text.textContent = message.body;
      el.appendChild(text);
    }
    var meta = document.createElement("span");
    meta.className = "meta";
    var time = document.createElement("span");
    time.textContent = timeOf(message.created_at);
    meta.appendChild(time);
    if (mine && message.sender_type !== "system") {
      var ticks = document.createElement("span");
      var read = message.status === "read";
      ticks.className = "ticks" + (read ? " read" : "");
      ticks.textContent = read ? "✓✓" : "✓";
      ticks.title = read ? STR.read : STR.sent;
      ticks.dataset.ticks = "1";
      meta.appendChild(ticks);
    }
    el.appendChild(meta);
    return el;
  }
  function appendMessage(message, prepend) {
    if (!message || seen[message.id]) {
      // A re-polled own message may carry the real read state now.
      if (message && seen[message.id] && message.status === "read") {
        var old = messagesEl.querySelector('[data-id="' + message.id + '"] .ticks');
        if (old) { old.textContent = "✓✓"; old.classList.add("read"); old.title = STR.read; }
      }
      return;
    }
    seen[message.id] = true;
    var hint = $("empty-hint");
    if (hint) hint.remove();
    var el = messageNode(message);
    if (prepend) {
      var first = messagesEl.querySelector(".msg");
      messagesEl.insertBefore(el, first || typingEl);
    } else {
      messagesEl.insertBefore(el, typingEl);
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }
    if (message.csat_request) showCsat();
  }
  function updateBadge() {
    badge.textContent = unreadCount > 9 ? "9+" : String(unreadCount);
    badge.classList.toggle("show", unreadCount > 0 && !panel.classList.contains("open"));
    bubble.setAttribute("aria-label", STR.chat + (unreadCount ? " (" + unreadCount + ")" : ""));
  }
  function updateEndButton() {
    $("end-chat").hidden = !(chatStatus && chatStatus !== "closed" && Object.keys(seen).length);
  }

  /* ------------------------------------------------------------- prechat */
  function maybePrechat() {
    if (!config || !config.widget || !config.widget.prechat_enabled) return;
    var requiredName = config.widget.prechat_required && !(identity() && identity().name);
    if (!requiredName && (identity() || readToken() || messagesEl.querySelector(".msg"))) return;
    if (messagesEl.querySelector("#prechat")) return;
    var card = document.createElement("div");
    card.className = "card"; card.id = "prechat";
    var required = !!config.widget.prechat_required;
    card.innerHTML =
      "<h3></h3><p></p>" +
      '<label for="pc-name"></label><input type="text" id="pc-name" maxlength="255" autocomplete="name" />' +
      '<label for="pc-phone"></label><input type="tel" id="pc-phone" maxlength="31" autocomplete="tel" dir="ltr" />' +
      '<label for="pc-email"></label><input type="email" id="pc-email" maxlength="320" autocomplete="email" dir="ltr" />' +
      '<button type="button" class="primary" id="pc-start"></button>' +
      (required ? "" : '<button type="button" class="skip" id="pc-skip"></button>');
    card.querySelector("h3").textContent = STR.prechatTitle;
    card.querySelector("p").textContent = STR.prechatSub;
    var labels = card.querySelectorAll("label");
    labels[0].textContent = STR.name; labels[1].textContent = STR.phone; labels[2].textContent = STR.email;
    card.querySelector("#pc-start").textContent = STR.start;
    var skip = card.querySelector("#pc-skip");
    if (skip) skip.textContent = STR.skip;
    var hint = $("empty-hint");
    if (hint) hint.remove();
    messagesEl.insertBefore(card, typingEl);
    card.querySelector("#pc-start").addEventListener("click", function () {
      var name = card.querySelector("#pc-name").value.trim();
      if (required && !name) { showError(STR.nameRequired); card.querySelector("#pc-name").focus(); return; }
      storeSet("identity", JSON.stringify({
        name: name,
        phone: card.querySelector("#pc-phone").value.trim(),
        email: card.querySelector("#pc-email").value.trim(),
      }));
      card.remove(); showError(""); renderEmpty(); input.focus();
    });
    if (skip) skip.addEventListener("click", function () {
      storeSet("identity", JSON.stringify({ name: "", phone: "", email: "" }));
      card.remove(); renderEmpty(); input.focus();
    });
  }

  /* ---------------------------------------------------------------- csat */
  function showCsat() {
    if (csatShown || (config && config.widget && !config.widget.csat_enabled)) return;
    if (messagesEl.querySelector("#csat")) return;
    csatShown = true;
    var card = document.createElement("div");
    card.className = "card"; card.id = "csat";
    card.innerHTML = "<h3></h3><p></p><div class=\"stars\" role=\"radiogroup\"></div>" +
      '<label for="csat-comment"></label><input type="text" id="csat-comment" maxlength="1000" />' +
      '<button type="button" class="primary" id="csat-send" disabled></button>';
    card.querySelector("h3").textContent = STR.csatTitle;
    card.querySelector("p").textContent = STR.csatSub;
    card.querySelector("label").textContent = STR.csatComment;
    var send = card.querySelector("#csat-send");
    send.textContent = STR.csatSend;
    var rating = 0;
    var stars = card.querySelector(".stars");
    for (var i = 1; i <= 5; i += 1) {
      (function (value) {
        var star = document.createElement("button");
        star.type = "button"; star.textContent = "★";
        star.setAttribute("aria-label", String(value));
        star.addEventListener("click", function () {
          rating = value; send.disabled = false;
          Array.prototype.forEach.call(stars.children, function (node, index) {
            node.classList.toggle("on", index < value);
          });
        });
        stars.appendChild(star);
      })(i);
    }
    send.addEventListener("click", function () {
      send.disabled = true;
      api("/csat", {
        method: "POST", headers: headers(true),
        body: JSON.stringify({ rating: rating, comment: card.querySelector("#csat-comment").value.trim() || null }),
      }).then(function (res) {
        if (!res.ok) throw new Error("csat");
        card.innerHTML = "<p style=\"text-align:center;font-size:15px;margin:4px 0\"></p>";
        card.querySelector("p").textContent = STR.csatThanks;
        card.id = "csat-thanks";
        csatShown = false;
      }).catch(function () { send.disabled = false; showError(STR.error); });
    });
    messagesEl.insertBefore(card, typingEl);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  /* -------------------------------------------------------------- polling */
  function applyPoll(data) {
    (data.items || []).forEach(function (m) { appendMessage(m); });
    if (data.next_cursor) cursor = data.next_cursor;
    if (data.older_cursor) { olderCursor = data.older_cursor; hasOlder = !!data.has_more; renderOlder(); }
    chatStatus = data.status || chatStatus;
    typingEl.classList.toggle("show", !!data.staff_typing);
    if (data.staff_typing) messagesEl.scrollTop = messagesEl.scrollHeight;
    unreadCount = data.unread || 0;
    updateBadge(); updateEndButton();
    if (data.csat_requested) showCsat();
    if (panel.classList.contains("open") && unreadCount > 0) markRead();
    postState(panel.classList.contains("open") ? "open" : teaser.classList.contains("show") ? "teaser" : "closed");
  }
  function clearDeadToken(res) {
    if (res.status !== 400 && res.status !== 403) return;
    res.clone().json().catch(function () { return {}; }).then(function (data) {
      if (/session/.test(JSON.stringify(data || {}))) {
        storeSet("token", "");
        cursor = null; olderCursor = null; hasOlder = false;
      }
    });
  }
  function poll() {
    if (!key || !readToken()) return;
    var url = "/messages?limit=50" + (cursor ? "&after=" + encodeURIComponent(cursor) : "");
    api(url, { headers: headers(false) })
      .then(function (res) {
        if (!res.ok) { clearDeadToken(res); throw new Error("poll"); }
        return res.json();
      })
      .then(applyPoll)
      .catch(function () { /* a failed poll is silent; the next tick retries */ });
  }
  function startPolling() {
    if (pollTimer) window.clearInterval(pollTimer);
    poll();
    pollTimer = window.setInterval(poll, panel.classList.contains("open") ? 4000 : 12000);
  }
  function renderOlder() {
    if (!hasOlder || $("older")) return;
    var btn = document.createElement("button");
    btn.id = "older"; btn.type = "button"; btn.textContent = STR.older;
    btn.addEventListener("click", function () {
      btn.disabled = true;
      var beforeHeight = messagesEl.scrollHeight;
      api("/messages?limit=50&cursor=" + encodeURIComponent(olderCursor), { headers: headers(false) })
        .then(function (res) { return res.json(); })
        .then(function (data) {
          (data.items || []).slice().reverse().forEach(function (m) { appendMessage(m, true); });
          olderCursor = data.older_cursor; hasOlder = !!data.has_more;
          if (!hasOlder) btn.remove(); else btn.disabled = false;
          messagesEl.scrollTop += messagesEl.scrollHeight - beforeHeight;
        })
        .catch(function () { btn.disabled = false; });
    });
    messagesEl.insertBefore(btn, messagesEl.firstChild);
  }
  function markRead() {
    api("/read", { method: "POST", headers: headers(true), body: "{}" })
      .then(function () { unreadCount = 0; updateBadge(); })
      .catch(function () {});
  }

  /* ------------------------------------------------------------ open/close */
  function setOpen(open) {
    panel.classList.toggle("open", open);
    document.body.classList.toggle("open", open);
    bubble.setAttribute("aria-expanded", String(open));
    if (open) {
      teaser.classList.remove("show");
      renderEmpty(); maybePrechat(); poll();
      if (unreadCount > 0) markRead();
      var first = messagesEl.querySelector("#pc-name") || input;
      window.setTimeout(function () { first.focus({ preventScroll: true }); }, 60);
    } else {
      sendTyping(false);
      bubble.focus({ preventScroll: true });
    }
    postState(open ? "open" : "closed");
    startPolling();
  }
  bubble.addEventListener("click", function () { setOpen(!panel.classList.contains("open")); });
  $("close-panel").addEventListener("click", function () { setOpen(false); });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && panel.classList.contains("open")) setOpen(false);
    if (event.key === "Tab" && panel.classList.contains("open")) {
      var focusable = panel.querySelectorAll("button:not([disabled]), textarea, input:not([type=file]):not(.hp), a[href]");
      var list = Array.prototype.filter.call(focusable, function (el) { return el.offsetParent !== null; });
      if (!list.length) return;
      var first = list[0], last = list[list.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });

  /* -------------------------------------------------------------- typing */
  function sendTyping(typing) {
    if (!readToken()) return;
    api("/typing", {
      method: "POST", headers: headers(true), body: JSON.stringify({ typing: !!typing }),
    }).catch(function () {});
    lastTypingSent = typing ? Date.now() : 0;
  }
  input.addEventListener("input", function () {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 104) + "px";
    if (!input.value.trim()) { if (lastTypingSent) sendTyping(false); return; }
    if (Date.now() - lastTypingSent > 4000) sendTyping(true);
  });

  /* -------------------------------------------------------------- attach */
  $("attach").addEventListener("click", function () { fileInput.click(); });
  fileInput.addEventListener("change", function () {
    pendingFile = fileInput.files && fileInput.files[0] ? fileInput.files[0] : null;
    if (pendingFile) {
      $("attach-name").textContent = "📎 " + pendingFile.name;
      chip.classList.add("show");
      input.focus();
    }
  });
  $("attach-remove").addEventListener("click", function () {
    pendingFile = null; fileInput.value = ""; chip.classList.remove("show");
  });
  function uploadPending() {
    if (!pendingFile) return Promise.resolve(null);
    var file = pendingFile;
    var h = headers(false);
    h["Content-Type"] = file.type || "application/octet-stream";
    h["X-Filename"] = encodeURIComponent(file.name);
    h["X-Page-Origin"] = pageOrigin();
    return api("/uploads", { method: "POST", headers: h, body: file })
      .then(function (res) { if (!res.ok) throw new Error("upload"); return res.json(); })
      .then(function (data) {
        if (data.session_token) storeSet("token", data.session_token);
        return data.attachment_id;
      });
  }

  /* ---------------------------------------------------------------- send */
  $("composer").addEventListener("submit", function (event) {
    event.preventDefault();
    var body = input.value.trim();
    if ((!body && !pendingFile) || !key) return;
    if (config && config.widget && config.widget.prechat_required && !(identity() && identity().name)) {
      maybePrechat();
      var nameInput = $("pc-name");
      if (nameInput) { showError(STR.nameRequired); nameInput.focus(); return; }
    }
    sendBtn.disabled = true;
    showError("");
    uploadPending()
      .then(function (attachmentId) {
        var who = identity() || {};
        var payload = {
          body: body,
          client_message_id: "w" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10),
          attachment_id: attachmentId,
          page_origin: pageOrigin(),
          website: $("hp-website").value || null,
        };
        if (!identitySent || who.name) {
          payload.visitor_name = who.name || null;
          payload.visitor_phone = who.phone || null;
          payload.visitor_email = who.email || null;
        }
        if (pageContext && !storeGet("context-sent")) {
          payload.page_context = {
            url: pageContext.url, title: pageContext.title, utm: pageContext.utm,
          };
        }
        return api("/messages", { method: "POST", headers: headers(true), body: JSON.stringify(payload) });
      })
      .then(function (res) {
        if (!res.ok) {
          // A dead token (expired/forged) would fail every send forever;
          // drop it so the visitor's next press mints a fresh session.
          if (res.status === 400 || res.status === 403) {
            return res.clone().json().catch(function () { return {}; }).then(function (data) {
              var msg = JSON.stringify(data || {});
              if (/session|blocked|not allowed/.test(msg) && /session/.test(msg)) storeSet("token", "");
              throw new Error("send");
            });
          }
          throw new Error("send");
        }
        return res.json();
      })
      .then(function (data) {
        if (data.session_token) storeSet("token", data.session_token);
        identitySent = true;
        storeSet("context-sent", "1");
        input.value = ""; input.style.height = "auto";
        pendingFile = null; fileInput.value = ""; chip.classList.remove("show");
        csatShown = false;
        var csat = $("csat"); if (csat) csat.remove();
        poll();
      })
      .catch(function () { showError(pendingFile ? STR.uploadError : STR.error); })
      .finally(function () { sendBtn.disabled = false; input.focus(); });
  });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      $("composer").requestSubmit();
    }
  });

  /* ----------------------------------------------------------------- end */
  $("end-chat").addEventListener("click", function () {
    if (messagesEl.querySelector("#end-confirm")) return;
    var card = document.createElement("div");
    card.className = "card"; card.id = "end-confirm";
    card.innerHTML = "<h3></h3><button type=\"button\" class=\"primary\"></button>" +
      '<button type="button" class="skip"></button>';
    card.querySelector("h3").textContent = STR.endConfirm;
    var yes = card.querySelector(".primary"), no = card.querySelector(".skip");
    yes.textContent = STR.yes; no.textContent = STR.no;
    no.addEventListener("click", function () { card.remove(); });
    yes.addEventListener("click", function () {
      yes.disabled = true;
      api("/end", { method: "POST", headers: headers(true), body: "{}" })
        .then(function (res) { if (!res.ok) throw new Error("end"); return res.json(); })
        .then(function (data) {
          card.remove();
          chatStatus = "closed"; updateEndButton();
          var note = document.createElement("div");
          note.className = "msg system"; note.textContent = STR.ended;
          messagesEl.insertBefore(note, typingEl);
          messagesEl.scrollTop = messagesEl.scrollHeight;
          if (data.csat_enabled) showCsat();
        })
        .catch(function () { yes.disabled = false; showError(STR.error); });
    });
    messagesEl.insertBefore(card, typingEl);
    messagesEl.scrollTop = messagesEl.scrollHeight;
  });

  /* ---------------------------------------------------------------- boot */
  if (params.get("shop")) $("shop-name").textContent = params.get("shop");
  renderEmpty();
  // The loader sends page context immediately; give it a beat so the config
  // call carries the real shop origin for the domain allowlist.
  window.setTimeout(function () { if (!configLoaded) loadConfig(); }, embedded ? 350 : 0);
  postState("closed");
})();
