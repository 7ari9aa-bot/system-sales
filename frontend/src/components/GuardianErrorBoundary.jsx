import React from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";
import { guardianReport } from "@/lib/guardian";

/** حاجز الرندر — لو أي مكون وقع بـexception، الشاشة البيضاء ممنوعة.
 *  Deep-audit A48: localised from the URL/stored locale, never shows the
 *  raw error message to the visitor (it can carry internals), offers
 *  reload + home + support, and a stale-chunk failure auto-reloads once
 *  so a deploy mid-session self-heals instead of trapping the user. */
function boundaryLocale() {
  try {
    const seg = window.location.pathname.split("/").filter(Boolean);
    if (seg.includes("en")) return "en";
    if (seg.includes("ar")) return "ar";
    return window.localStorage.getItem("fh_locale") === "en" ? "en" : "ar";
  } catch {
    return "ar";
  }
}

function isChunkError(error) {
  const msg = String(error?.message || error || "");
  return /chunk|dynamically imported module|importing a module script failed/i.test(msg);
}

export default class GuardianErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null, at: null };
  }

  static getDerivedStateFromError(error) {
    return { error, at: new Date() };
  }

  componentDidCatch(error, info) {
    if (isChunkError(error)) {
      try {
        // One self-heal per minute (timestamp, not a session-long flag: a
        // second deploy in the same session must heal too). Refresh the
        // cached shell first (no-store bypasses the service worker's
        // cache and replaces it) or the reload can serve the same stale
        // shell naming the purged chunk. A chunk error that self-heals
        // is not an operator fault, so it is not reported; only a repeat
        // inside the window falls through to the report + error screen.
        // Guard per failed chunk, not per minute: deploys land every
        // few minutes, and a blanket 60s guard trapped the second
        // deploy's crash on the error screen (2026-12-11 /inbox).
        // The same chunk failing again inside the window means the
        // fresh shell is broken too — then report + error screen.
        const chunk = String(error?.message || "").match(/\/assets\/[^\s'"]+/)?.[0] || "";
        const [lastAt, lastChunk] = (window.sessionStorage.getItem("fihrist:chunk-reloaded") || "").split("|");
        if (!(chunk && chunk === lastChunk && Date.now() - (Number(lastAt) || 0) < 60000)) {
          window.sessionStorage.setItem("fihrist:chunk-reloaded", `${Date.now()}|${chunk}`);
          const go = () => window.location.reload();
          const clear = "caches" in window
            ? caches.keys().then((ks) => Promise.all(ks.filter((x) => x.startsWith("fihrist-shell-")).map((x) => caches.delete(x))))
            : Promise.resolve();
          clear
            .then(() => fetch(window.location.pathname, { cache: "no-store", credentials: "same-origin" }))
            .then(go, go);
          return;
        }
      } catch {
        /* private mode: manual reload button still works */
      }
    }
    guardianReport({
      kind: "render",
      source: info?.componentStack ? info.componentStack.trim().split("\n")[0] : "render",
      message: error?.message || String(error),
    });
  }

  render() {
    if (this.state.error) {
      const en = boundaryLocale() === "en";
      const when = this.state.at
        ? this.state.at.toLocaleString(en ? "en-GB" : "ar-EG")
        : "";
      const btn = {
        display: "inline-flex",
        alignItems: "center",
        gap: 8,
        borderRadius: 10,
        padding: "11px 20px",
        fontSize: 13.5,
        fontWeight: 700,
        cursor: "pointer",
        textDecoration: "none",
      };
      return (
        <div
          dir={en ? "ltr" : "rtl"}
          lang={en ? "en" : "ar"}
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 100,
            display: "grid",
            placeItems: "center",
            background: "#08090A",
            color: "#EDEDED",
            fontFamily: "inherit",
            padding: 24,
          }}
        >
          <div style={{ maxWidth: 520, textAlign: "center" }}>
            <div
              style={{
                width: 56,
                height: 56,
                margin: "0 auto 20px",
                display: "grid",
                placeItems: "center",
                borderRadius: 16,
                background: "rgba(239,68,68,.12)",
                color: "#EF4444",
              }}
            >
              <AlertTriangle size={26} />
            </div>
            <h1 style={{ fontSize: 22, fontWeight: 700, margin: "0 0 10px" }}>
              {en ? "Something went wrong here" : "حدث خطأ وتوقف النظام عند هذه النقطة"}
            </h1>
            <p style={{ fontSize: 13.5, lineHeight: 1.8, color: "#A1A1AA", margin: "0 0 6px" }}>
              {en
                ? "The problem was recorded. Reload the page; if it keeps happening, contact support and mention the time below."
                : "سجّل الحارس المشكلة — ليس فشلًا صامتًا. أعد تحميل الصفحة، وإن تكرر ذلك اتصل بالدعم واذكر الوقت التالي:"}
            </p>
            {when && (
              <p style={{ fontSize: 12, color: "#71717A", margin: "8px 0 0" }} dir="auto">
                {en ? `Time: ${when}` : `الوقت: ${when}`}
              </p>
            )}
            <div style={{ marginTop: 20, display: "flex", gap: 10, justifyContent: "center", flexWrap: "wrap" }}>
              <button
                onClick={() => window.location.reload()}
                style={{ ...btn, background: "#4F6B5E", color: "#fff", border: 0 }}
              >
                <RotateCcw size={15} />
                {en ? "Reload" : "إعادة تحميل"}
              </button>
              <a href="/" style={{ ...btn, background: "transparent", color: "#EDEDED", border: "1px solid rgba(255,255,255,.25)" }}>
                {en ? "Go home" : "الصفحة الرئيسية"}
              </a>
              <a href="mailto:support@fihrist.world" style={{ ...btn, background: "transparent", color: "#EDEDED", border: "1px solid rgba(255,255,255,.25)" }}>
                {en ? "Contact support" : "اتصل بالدعم"}
              </a>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
