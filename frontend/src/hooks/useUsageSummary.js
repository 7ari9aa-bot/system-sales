import { useCallback, useEffect, useState } from "react";
import { apiCached, peekCache, subscribeCache } from "@/lib/api";

/** استهلاك الذكاء الحقيقي من GET /ai/usage/summary — بتاع واحد UTC
 *  وإجماليات الفترة. بيرجع null أثناء التحميل. */
export default function useUsageSummary(enabled = true) {
  const [data, setData] = useState(() => peekCache("/ai/usage/summary") || null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((current) => current + 1), []);

  useEffect(() => {
    // Disabled = the caller may not read billing: never fire the request
    // at all, so a non-billing role stops collecting a 403 on every page.
    if (!enabled) return undefined;
    let alive = true;
    const cached = peekCache("/ai/usage/summary");
    if (cached) setData(cached);
    setError("");
    apiCached("/ai/usage/summary")
      .then((d) => {
        if (!alive) return;
        setData(d);
        setError("");
      })
      .catch((e) => alive && setError(e?.message || "Could not load AI usage"));
    const unsubscribe = subscribeCache("/ai/usage/summary", (d) => alive && setData(d));
    return () => { alive = false; unsubscribe(); };
  }, [attempt, enabled]);

  return data ? { ...data, error, retry } : error ? { totals: null, error, retry } : null;
}
