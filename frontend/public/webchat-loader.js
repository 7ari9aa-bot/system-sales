/* FIHRIST website-chat loader.
 *
 *   <script src="https://fihrist.world/webchat-loader.js"
 *           data-key="PUBLIC_KEY" data-lang="ar" async></script>
 *
 * The iframe starts bubble-sized (76x76) so a closed widget never blocks
 * shop-page clicks — the old fixed 392x620 iframe did. The widget reports
 * its state (closed/teaser/open/hidden + unread) by postMessage and the
 * loader resizes with a transition; the loader sends the embedding page's
 * context (URL/title/UTM/origin) so the shop sees where the visitor came
 * from and the domain allowlist can be enforced.
 */
(function () {
  "use strict";
  var script = document.currentScript;
  if (!script) return;
  var key = script.getAttribute("data-key") || "";
  if (!key || document.getElementById("fihrist-webchat-frame")) return;
  var lang = script.getAttribute("data-lang") === "en" ? "en" : "ar";
  var origin = new URL(script.src).origin;

  var frame = document.createElement("iframe");
  frame.id = "fihrist-webchat-frame";
  frame.title = lang === "ar" ? "محادثة المحل" : "Shop chat";
  frame.src = origin + "/webchat-widget.html?key=" + encodeURIComponent(key) + "&lang=" + lang;
  frame.setAttribute("allow", "clipboard-write");
  frame.style.cssText = [
    "position:fixed", "bottom:0", "inset-inline-end:0", "width:86px", "height:86px",
    "max-width:100vw", "max-height:100dvh", "border:0", "background:transparent",
    "z-index:2147483000", "color-scheme:normal",
    "transition:width .32s cubic-bezier(.22,1,.36,1),height .32s cubic-bezier(.22,1,.36,1)",
  ].join(";");

  var SIZES = {
    hidden: ["0px", "0px"],
    closed: ["86px", "86px"],
    teaser: ["320px", "210px"],
    open: ["min(396px,100vw)", "min(640px,100dvh)"],
  };
  var state = "closed";

  function sendContext() {
    if (!frame.contentWindow) return;
    var utm = {};
    try {
      var params = new URLSearchParams(window.location.search);
      ["utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"].forEach(function (name) {
        if (params.get(name)) utm[name] = params.get(name);
      });
    } catch (e) { /* context is a bonus */ }
    frame.contentWindow.postMessage({
      type: "fihrist-webchat-context",
      context: {
        url: window.location.href,
        title: document.title,
        origin: window.location.origin,
        utm: utm,
      },
    }, origin);
  }

  window.addEventListener("message", function (event) {
    if (event.origin !== origin) return;
    var data = event.data || {};
    if (data.type !== "fihrist-webchat" || !SIZES[data.state]) return;
    state = data.state;
    // The widget's configured side anchors the frame itself; positioning
    // only inside a frame pinned to the other side was a dead setting.
    if (data.position === "start" || data.position === "end") {
      frame.style.insetInlineEnd = data.position === "end" ? "0" : "auto";
      frame.style.insetInlineStart = data.position === "start" ? "0" : "auto";
    }
    frame.style.width = SIZES[state][0];
    frame.style.height = SIZES[state][1];
    frame.style.pointerEvents = state === "hidden" ? "none" : "auto";
    if (typeof data.unread === "number" && data.unread > 0 && state === "closed") {
      frame.title = (lang === "ar" ? "محادثة المحل" : "Shop chat") + " (" + data.unread + ")";
    }
  });

  frame.addEventListener("load", sendContext);
  // SPA shops change pages without reloading: keep the context current.
  var lastUrl = window.location.href;
  window.setInterval(function () {
    if (window.location.href !== lastUrl) { lastUrl = window.location.href; sendContext(); }
  }, 1500);
  window.addEventListener("popstate", sendContext);

  function mount() { document.body.appendChild(frame); }
  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount);
})();
