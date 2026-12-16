import React, { lazy } from "react";
import { guardianReport } from "@/lib/guardian";

/**
 * Route-chunk resilience (perf/resilience round 2026-12-16).
 *
 * Before: every route was a bare React.lazy(). One transient chunk
 * fetch failure (network blip, deploy mid-session purging the hashed
 * file) rejected the lazy promise, React.lazy cached that rejection,
 * and the single root error boundary replaced the WHOLE app with a
 * full-screen crash that then auto-reloaded — the "page crashes
 * suddenly and comes back" merchants reported. The sidebar, the
 * session and the user's place were all lost for one failed GET of a
 * static file.
 *
 * Now: the loader retries the import with backoff before surfacing
 * anything (a chunk GET is idempotent; the service worker also
 * runtime-caches every asset seen, so a retry usually lands), and a
 * per-route boundary keeps the shell mounted when a page still fails:
 * the merchant retries in place or navigates away, and navigating
 * resets the boundary automatically.
 */

export const CHUNK_RETRY_DELAYS_MS = [400, 1200];

export function isChunkError(error) {
  // "module script" covers Safari's "Importing a module script failed"
  // AND the deploy case where a purged chunk URL answers with the SPA
  // shell: "Failed to load module script: ... MIME type of text/html".
  // Without it that error was treated as a render error, so the
  // boundary's retry re-rendered the cached lazy rejection forever
  // instead of reloading into a fresh shell.
  const msg = String(error?.message || error || "");
  return /chunk|dynamically imported module|module script/i.test(msg);
}

/** Import with retry: resolves on the first success, rejects only
 *  after every attempt failed. Non-chunk failures (a module that
 *  throws while evaluating) are NOT retried — re-importing a broken
 *  module cannot heal it and would only delay the error screen. */
export async function importWithRetry(loader, delays = CHUNK_RETRY_DELAYS_MS) {
  let lastError;
  for (let attempt = 0; attempt <= delays.length; attempt += 1) {
    try {
      return await loader();
    } catch (error) {
      lastError = error;
      if (!isChunkError(error) || attempt === delays.length) throw error;
      await new Promise((resolve) => setTimeout(resolve, delays[attempt]));
    }
  }
  throw lastError;
}

/** Drop-in React.lazy replacement for route chunks. */
export function lazyWithRetry(loader) {
  return lazy(() => importWithRetry(loader));
}

/**
 * Per-route error boundary. The caller passes the pathname as
 * resetKey: a crash on one page shows an in-shell recovery card
 * (sidebar/header stay mounted and usable), "retry" re-renders the
 * page in place for render errors, and a chunk error that survived
 * the import retries reloads once — React.lazy caches the rejection,
 * so only a fresh shell can name a loadable chunk. Navigating away
 * clears the error via resetKey WITHOUT remounting the subtree:
 * keying the boundary by pathname (the first version) unmounted and
 * remounted the whole page on every navigation, discarding page
 * state and scroll — the opposite of this round's purpose.
 */
export class RouteErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null, resetKey: props.resetKey };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  static getDerivedStateFromProps(props, state) {
    if (props.resetKey !== state.resetKey) {
      return { error: null, resetKey: props.resetKey };
    }
    return null;
  }

  componentDidCatch(error, info) {
    guardianReport({
      kind: "render",
      source: info?.componentStack ? info.componentStack.trim().split("\n")[0] : "route",
      message: error?.message || String(error),
    });
  }

  retry = () => {
    if (isChunkError(this.state.error)) {
      window.location.reload();
      return;
    }
    this.setState({ error: null });
  };

  render() {
    if (!this.state.error) return this.props.children;
    const en = (() => {
      try {
        return window.localStorage.getItem("salesos.lang") === "en";
      } catch {
        return false;
      }
    })();
    return (
      <div
        role="alert"
        dir={en ? "ltr" : "rtl"}
        lang={en ? "en" : "ar"}
        style={{
          display: "grid",
          placeItems: "center",
          padding: 32,
          minHeight: 240,
          textAlign: "center",
        }}
      >
        <div style={{ maxWidth: 440 }}>
          <h2 style={{ fontSize: 18, fontWeight: 700, margin: "0 0 8px" }}>
            {en ? "This page hit a problem" : "حدثت مشكلة في هذه الصفحة"}
          </h2>
          <p style={{ fontSize: 13.5, lineHeight: 1.8, opacity: 0.75, margin: "0 0 16px" }}>
            {en
              ? "The rest of the system is still working. Retry this page, or pick another section from the menu."
              : "بقية النظام تعمل كما هي. أعد محاولة تحميل هذه الصفحة، أو انتقل إلى قسم آخر من القائمة."}
          </p>
          <button
            type="button"
            onClick={this.retry}
            className="bg-primary text-primary-foreground"
            style={{
              border: 0,
              borderRadius: 10,
              padding: "11px 22px",
              fontSize: 13.5,
              fontWeight: 700,
              cursor: "pointer",
            }}
          >
            {en ? "Retry" : "إعادة المحاولة"}
          </button>
        </div>
      </div>
    );
  }
}
