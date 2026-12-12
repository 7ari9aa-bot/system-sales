/**
 * L2 draft review queue inside the assistant surface (FIHRIST v2
 * Phase 11). FLAG OFF BY DEFAULT: with VITE_FIHRIST_V2_DRAFT_REVIEW_CARD
 * unset this renders nothing and fetches nothing, so the assistant page
 * is unchanged. With the flag on it lists the expected backend surface
 * (GET /ai/v2/draft-reviews — see draftReviewContract.js); that surface
 * is expected to 404 while its backend shadow flags are off, and a 404
 * here renders nothing — never an error banner for a feature that is
 * simply off. An empty queue likewise renders nothing (the card's own
 * empty state covers explicit surfaces); loading and real errors are
 * shown honestly with a retry.
 *
 * Review/dismiss only: each card carries its assistant task row
 * (task id + status) when the backend sends one, pending-review drafts
 * sort first by soonest expiry, and review-mark/dismiss are the only
 * writes.
 * `enabled`/`fetchQueue` props exist for tests; production mounts with
 * no props and reads the flag + real contract.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import DraftReviewCard from "./DraftReviewCard";
import {
  classifyDraftReviewError,
  fetchDraftReviews,
  isDraftReviewCardEnabled,
} from "./draftReviewContract";
import { orderDraftQueue, pendingReviewCount } from "./draftReviewView";

export default function DraftReviewQueue({
  enabled = isDraftReviewCardEnabled(),
  fetchQueue = fetchDraftReviews,
  now,
}) {
  const t = useT();
  const [items, setItems] = useState(null); // null = not loaded / off
  const [incomplete, setIncomplete] = useState(null); // "truncated" | "dropped" | null
  const [error, setError] = useState(null);
  const [nonce, setNonce] = useState(0);

  // Latest fetcher in a ref: an inline fetchQueue prop must not turn
  // every render into a refetch loop.
  const fetchRef = useRef(fetchQueue);
  fetchRef.current = fetchQueue;

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    fetchRef.current(50, { signal: controller.signal })
      .then((result) => {
        setItems(result.items);
        setIncomplete(result.truncated === true ? "truncated" : (result.dropped ?? 0) > 0 ? "dropped" : null);
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        // Backend surface off / no permission reads as not-found:
        // stay silent, exactly like the feature not existing.
        if (classifyDraftReviewError(err) === "not_found") {
          setItems([]);
          setError(null);
          return;
        }
        setError(err);
      });
    return () => controller.abort();
  }, [enabled, nonce]);

  const retry = useCallback(() => setNonce((n) => n + 1), []);

  if (!enabled) return null;
  if (error) {
    return (
      <div className="mt-4">
        <DraftReviewCard data={null} error={error} onRetry={retry} />
      </div>
    );
  }
  if (items === null) {
    return (
      <div className="mt-4">
        <DraftReviewCard data={null} loading />
      </div>
    );
  }
  if (items.length === 0 && !incomplete) return null;

  const ordered = orderDraftQueue(items, now);
  const pending = pendingReviewCount(items, now);
  return (
    <div className="mt-4 space-y-4" data-testid="draft-review-queue">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-1">
        <h3 dir="auto" className="text-[15px] font-semibold leading-7">
          {t("draftReview.queueTitle")}
        </h3>
        <span dir="auto" className="text-[13px] leading-6 text-muted-foreground">
          {t("draftReview.queueCount", { count: pending })}
        </span>
      </div>
      {incomplete ? (
        <p
          role="alert"
          dir="auto"
          className="rounded-xl bg-warning/10 px-4 py-3 text-[13px] leading-6"
        >
          {t(incomplete === "truncated" ? "draftReview.queueTruncated" : "draftReview.queueDropped")}
        </p>
      ) : null}
      {ordered.map((item) => (
        <DraftReviewCard key={item.planId} data={item} now={now} />
      ))}
    </div>
  );
}
