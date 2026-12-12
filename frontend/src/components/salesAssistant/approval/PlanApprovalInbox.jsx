/**
 * Pending plan approvals inside the assistant surface (FIHRIST v2
 * Phase 10). FLAG OFF BY DEFAULT: with
 * VITE_FIHRIST_V2_PLAN_APPROVAL_CARD unset this renders nothing and
 * fetches nothing, so the assistant page is byte-for-byte the old
 * behaviour. With the flag on it lists the real backend surface
 * (GET /ai/v2/plan-approvals); that surface 404s unless both backend
 * shadow flags are on, and a 404 here renders nothing — never an error
 * banner for a feature that is simply off. Screen-only decide lives in
 * PlanApprovalCard; there is no voice approve path.
 */
import React, { useCallback, useEffect, useState } from "react";
import PlanApprovalCard from "./PlanApprovalCard";
import {
  classifyPlanApprovalError,
  fetchPlanApprovals,
  isPlanApprovalCardEnabled,
} from "./planApprovalContract";

export default function PlanApprovalInbox() {
  const enabled = isPlanApprovalCardEnabled();
  const [items, setItems] = useState(null); // null = not loaded / off
  const [error, setError] = useState(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    fetchPlanApprovals(50, { signal: controller.signal })
      .then((result) => {
        setItems(result.items);
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        // Backend surface off / no permission reads as not-found:
        // stay silent, exactly like the feature not existing.
        if (classifyPlanApprovalError(err) === "not_found") {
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
        <PlanApprovalCard data={null} error={error} onRetry={retry} />
      </div>
    );
  }
  if (!items || items.length === 0) return null;
  return (
    <div className="mt-4 space-y-4">
      {items.map((item) => (
        <PlanApprovalCard key={item.requestId} data={item} />
      ))}
    </div>
  );
}
