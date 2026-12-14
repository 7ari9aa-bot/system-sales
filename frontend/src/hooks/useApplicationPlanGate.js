import React from "react";
import { api } from "@/lib/api";
import { applicationPlanGate } from "@/lib/planGate";

/**
 * One subscription read shared by the sidebar entry and the gated page,
 * so the lock the merchant sees and the deep-link screen can never
 * disagree within a visit. Cached briefly per app/workspace: switching
 * shops re-reads under the new scope, and a plan change is picked up
 * within a minute without a reload. A failed read is "unknown": the
 * sidebar shows no lock badge and the gated page fires no marketing
 * API and offers a retry, rather than accusing a paying owner of
 * needing an upgrade or probing the API blind. The backend entitlement
 * gate remains the authority either way.
 */
const CACHE_MS = 60_000;
const cache = new Map();

export function clearApplicationPlanGateCache() {
  cache.clear();
}

if (typeof window !== "undefined") {
  window.addEventListener("fihrist:scope-changed", clearApplicationPlanGateCache);
}

function loadSubscription(cacheKey) {
  const hit = cache.get(cacheKey);
  if (hit && Date.now() - hit.at < CACHE_MS) return hit.promise;
  const promise = api("/billing/subscription").catch((error) => {
    cache.delete(cacheKey);
    throw error;
  });
  cache.set(cacheKey, { at: Date.now(), promise });
  return promise;
}

export default function useApplicationPlanGate({
  enabled,
  cacheKey,
  applicationKey,
  locale = "ar",
}) {
  const [subscription, setSubscription] = React.useState(undefined);
  const [nonce, setNonce] = React.useState(0);

  React.useEffect(() => {
    if (!enabled) {
      setSubscription(undefined);
      return undefined;
    }
    let alive = true;
    setSubscription(undefined);
    loadSubscription(cacheKey || "default")
      .then((res) => {
        if (alive) setSubscription(res);
      })
      .catch(() => {
        if (alive) setSubscription(null);
      });
    return () => {
      alive = false;
    };
  }, [enabled, cacheKey, nonce]);

  const retry = React.useCallback(() => {
    cache.delete(cacheKey || "default");
    setNonce((n) => n + 1);
  }, [cacheKey]);

  const loading = Boolean(enabled) && subscription === undefined;
  return {
    ...applicationPlanGate(subscription, applicationKey, locale),
    loading,
    retry,
  };
}
