/**
 * L2 draft review card (FIHRIST v2 Phase 11, Team B) — FLAG OFF by
 * default; see draftReviewContract.js for the expected backend shape.
 *
 * Review/dismiss ONLY: there is no approve action here and nothing is
 * queued or changed in the store from this card. The merchant reads
 * the prepared draft (same operand/exception/money rendering as the
 * approval card, reused — not copied), may mark it reviewed (the
 * draft stays in the queue), and may dismiss it from the review
 * queue. Copy must never imply an approval or a store change.
 *
 * Visual patterns follow the real assistant surface: rounded-2xl
 * border bg-card cards, Badge tones, dir="auto" Arabic copy, money via
 * the approval card's bidi-verified Money, 48px targets, comfortable
 * card spacing and NO reserved empty gutter for the voice circle.
 */
import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Clock,
  Eye,
  Fingerprint,
  ListChecks,
  ListTodo,
  Undo2,
  X,
} from "lucide-react";
import { Badge } from "@/components/dashboard/ui";
import { humanizeKey } from "@/lib/approvalPayload";
import { BidiText } from "@/lib/bidiText";
import { useT } from "@/lib/i18n";
import {
  ExceptionLine,
  Money,
  Operand,
  changeTitle,
  entityIdLabel,
} from "../approval/PlanApprovalCard";
import {
  expiryRemaining,
  groupChanges,
  highImpactReasons,
  planTotals,
  shortHash,
} from "../approval/planApprovalView";
import {
  classifyDraftReviewError,
  dismissDraftReview,
  fetchDraftReview,
  isDraftReviewCardEnabled,
  reviewDraftReview,
} from "./draftReviewContract";
import { deriveDraftState } from "./draftReviewView";

const STATE_ICON = {
  dismissed: Ban,
  expired: Clock,
  superseded: Undo2,
  not_dismissable: AlertTriangle,
};

function Shell({ children, labelledBy }) {
  return (
    <section
      aria-labelledby={labelledBy}
      data-testid="draft-review-card"
      className="rounded-2xl border border-border bg-card shadow-card p-5 sm:p-6 space-y-5 min-w-0"
    >
      {children}
    </section>
  );
}

export default function DraftReviewCard({
  data,
  loading = false,
  error = null,
  onRetry,
  onDismiss,
  onReview,
  onFetchDetail,
  now: nowProp,
}) {
  const t = useT();
  const [tick, setTick] = useState(() => Date.now());
  const [expanded, setExpanded] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [dismissError, setDismissError] = useState(null); // error kind | null
  const [localState, setLocalState] = useState(null);
  const [reviewed, setReviewed] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  // Phase 12 drift: list cards arrive unchecked (detail_only);
  // opening details fetches the detail read once and merges ONLY
  // its drift verdict (hash-bound to this card). Null = not asked.
  const [drift, setDrift] = useState(null);
  const [driftChecking, setDriftChecking] = useState(false);

  const now = nowProp ?? tick;
  const state = localState ?? deriveDraftState(data, now);

  // Re-check expiry while the card sits open so the dismiss button
  // disappears on its own when the review window closes.
  useEffect(() => {
    if (nowProp !== undefined || state !== "pending-review") return undefined;
    const id = setInterval(() => setTick(Date.now()), 30_000);
    return () => clearInterval(id);
  }, [nowProp, state]);

  // Drift recheck on detail open. Flag OFF fetches nothing (the
  // queue/gate already render nothing then; this guards direct
  // mounts). A failed fetch is its own honest label, never clean.
  useEffect(() => {
    if (!expanded || drift !== null || driftChecking) return undefined;
    if (!data || state !== "pending-review" || data.driftChecked) return undefined;
    if (!onFetchDetail && !isDraftReviewCardEnabled()) return undefined;
    let cancelled = false;
    setDriftChecking(true);
    const fetcher = onFetchDetail ?? ((planId) => fetchDraftReview(planId));
    fetcher(data.planId)
      .then((detail) => {
        if (cancelled) return;
        if (detail?.planId === data.planId && detail?.changesHash === data.changesHash) {
          setDrift({
            drifted: detail.drifted === true,
            driftChecked: detail.driftChecked === true,
            driftCheckReason: detail.driftCheckReason ?? null,
          });
        } else {
          setDrift({ drifted: false, driftChecked: false, driftCheckReason: "reader_failed" });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDrift({ drifted: false, driftChecked: false, driftCheckReason: "reader_failed" });
        }
      })
      .finally(() => {
        if (!cancelled) setDriftChecking(false);
      });
    return () => {
      cancelled = true;
      setDriftChecking(false);
    };
  }, [expanded]);

  if (loading) {
    return (
      <Shell>
        <p role="status" className="text-[13.5px] leading-6 text-muted-foreground">
          {t("draftReview.loading")}
        </p>
        <div aria-hidden className="space-y-3">
          <div className="h-4 w-2/3 rounded bg-surface" />
          <div className="h-4 w-1/2 rounded bg-surface" />
          <div className="h-12 w-full rounded-xl bg-surface" />
        </div>
      </Shell>
    );
  }

  if (!data && !error) {
    return (
      <Shell>
        <p role="status" dir="auto" className="text-[13.5px] leading-6 text-muted-foreground">
          {t("draftReview.empty")}
        </p>
      </Shell>
    );
  }

  if (error || state === "invalid") {
    return (
      <Shell>
        <div role="alert" className="flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 shrink-0 mt-0.5 text-warning" aria-hidden />
          <p dir="auto" className="text-[13.5px] leading-6 min-w-0">
            {t("draftReview.error")}
          </p>
        </div>
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="min-h-12 px-5 rounded-xl border border-border text-[13.5px] font-medium transition hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
          >
            {t("planApproval.retry")}
          </button>
        ) : null}
      </Shell>
    );
  }

  const groups = groupChanges(data.changes);
  const computedTotals = planTotals(data);
  // Server totals win when sent, so the card cannot drift from the
  // backend's own change sums.
  const totals = {
    ...computedTotals,
    amountMinorTotal: data.amountMinorTotal ?? computedTotals.amountMinorTotal,
    quantityTotal: data.quantityTotal ?? computedTotals.quantityTotal,
  };
  const impacts = highImpactReasons(data);
  const remaining = state === "pending-review" ? expiryRemaining(data.expiresAt, now) : null;
  const StateIcon = STATE_ICON[state];
  const titleId = `draft-review-title-${data.planId}`;
  const canDismiss = state === "pending-review" && data.dismissable === true;

  async function submitDismiss() {
    setSubmitting(true);
    setDismissError(null);
    try {
      const dismissed = onDismiss ? await onDismiss() : await dismissDraftReview(data);
      // Server truth wins over the local guess when it is returned.
      setLocalState(["dismissed", "expired", "superseded"].includes(dismissed?.status) ? dismissed.status : "dismissed");
      setConfirming(false);
    } catch (err) {
      const kind = classifyDraftReviewError(err);
      setDismissError(kind);
      if (kind === "expired") setLocalState("expired");
      if (kind === "conflict" || kind === "hash_mismatch" || kind === "not_found") {
        setLocalState("not_dismissable");
      }
      setConfirming(false);
    } finally {
      setSubmitting(false);
    }
  }

  async function submitReview() {
    setReviewing(true);
    setDismissError(null);
    try {
      const result = onReview ? await onReview() : await reviewDraftReview(data);
      if (result?.status === "expired") {
        setLocalState("expired");
      } else {
        // Review-mark is not a decision: the draft stays in the
        // queue, still dismissible, task still waiting.
        setReviewed(true);
      }
    } catch (err) {
      const kind = classifyDraftReviewError(err);
      setDismissError(kind);
      if (kind === "conflict" || kind === "hash_mismatch" || kind === "not_found") {
        setLocalState("not_dismissable");
      }
    } finally {
      setReviewing(false);
    }
  }

  return (
    <Shell labelledBy={titleId}>
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="h-9 w-9 shrink-0 rounded-xl grid place-items-center bg-primary/10 text-primary">
            <Eye className="h-5 w-5" aria-hidden />
          </span>
          <h3 id={titleId} dir="auto" className="text-[16px] font-semibold leading-7">
            {t("draftReview.title")}
          </h3>
          {state === "pending-review" ? (
            <Badge tone="warning">
              <Clock className="h-3.5 w-3.5" aria-hidden />
              {t("draftReview.pendingBadge")}
            </Badge>
          ) : null}
          {state === "pending-review" && (reviewed || data.reviewed) ? (
            <Badge tone="muted">
              <Eye className="h-3.5 w-3.5" aria-hidden />
              {t("draftReview.reviewedBadge")}
            </Badge>
          ) : null}
        </div>
        <p dir="auto" className="text-[14px] font-medium leading-7 break-words">
          {t(`planApproval.capability.${data.capability}`, humanizeKey(data.capability))}
        </p>
        {data.scope?.reason ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("planApproval.stockReason")}:{" "}
            {t(`planApproval.stockReason.${data.scope.reason}`, humanizeKey(data.scope.reason))}
          </p>
        ) : null}
        {data.createdAt && !Number.isNaN(Date.parse(data.createdAt)) ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("draftReview.preparedAt")}:{" "}
            <bdi dir="auto" className="tabular-nums">
              {new Date(data.createdAt).toLocaleString()}
            </bdi>
          </p>
        ) : null}
        {state === "pending-review" && driftChecking ? (
          <p role="status" dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("draftReview.driftChecking")}
          </p>
        ) : null}
        {state === "pending-review" &&
        !driftChecking &&
        !(drift?.drifted ?? data.drifted) &&
        (drift?.driftChecked ?? data.driftChecked) ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("draftReview.driftClean")}
          </p>
        ) : null}
        {state === "pending-review" &&
        !driftChecking &&
        !(drift?.driftChecked ?? data.driftChecked) ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t(
              (drift?.driftCheckReason ?? data.driftCheckReason) &&
                (drift?.driftCheckReason ?? data.driftCheckReason) !== "detail_only"
                ? "draftReview.driftCheckFailed"
                : "draftReview.driftUnchecked",
            )}
          </p>
        ) : null}
        {(drift?.drifted ?? data.drifted) ? (
          <p
            role="alert"
            dir="auto"
            className="flex items-start gap-2 rounded-xl bg-warning/10 px-3 py-2 text-[13px] leading-6"
          >
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-warning" aria-hidden />
            <span className="min-w-0">{t("draftReview.drift")}</span>
          </p>
        ) : null}
        {data.branchId ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("planApproval.branch")}:{" "}
            <bdi dir="ltr" title={String(data.branchId)} className="tabular-nums">
              {shortHash(String(data.branchId))}
            </bdi>
          </p>
        ) : null}
        {data.taskId ? (
          <p
            dir="auto"
            data-testid="draft-review-task-row"
            className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] leading-6 text-muted-foreground"
          >
            <ListTodo className="h-4 w-4 shrink-0" aria-hidden />
            <span>
              {t("draftReview.taskRow")}:{" "}
              <bdi dir="ltr" title={String(data.taskId)} className="tabular-nums">
                {shortHash(String(data.taskId))}
              </bdi>
            </span>
            {data.taskStatus ? (
              <Badge tone="muted">{t(`draftReview.taskStatus.${data.taskStatus}`)}</Badge>
            ) : null}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="muted">{t("planApproval.risk.L2")}</Badge>
          {impacts.map((reason) => (
            <Badge key={reason} tone="warning">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden />
              {t(`planApproval.impact.${reason}`)}
            </Badge>
          ))}
        </div>
      </header>

      <div className="rounded-xl bg-surface px-4 py-3 space-y-2">
        <p dir="auto" className="text-[13.5px] leading-6">
          {t("planApproval.summaryLine", { count: totals.changeCount })}
          {totals.amountMinorTotal !== null ? (
            <>
              {" · "}
              {t("planApproval.totalAmount")}:{" "}
              <Money amountMinor={totals.amountMinorTotal} currency={data.currency} />
            </>
          ) : null}
          {totals.quantityTotal !== null ? (
            <>
              {" · "}
              {t("planApproval.totalQuantity")}:{" "}
              <bdi dir="ltr" className="tabular-nums font-medium">{totals.quantityTotal}</bdi>
            </>
          ) : null}
        </p>
        <ul className="space-y-1.5">
          {groups.map((group) => (
            <li
              key={group.key}
              className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-[13px] leading-6"
            >
              <span dir="auto" className="min-w-0 break-words">
                {changeTitle(t, group.entity, group.field)}
                {" — "}
                {t("planApproval.groupCount", { count: group.count })}
              </span>
              {group.amountMinorTotal !== null ? (
                <Money amountMinor={group.amountMinorTotal} currency={data.currency} />
              ) : group.quantityTotal !== null ? (
                <bdi dir="ltr" className="tabular-nums">{group.quantityTotal}</bdi>
              ) : null}
            </li>
          ))}
        </ul>
      </div>

      {data.exceptions.length > 0 ? (
        <div className="rounded-xl bg-warning/10 px-4 py-3 space-y-2">
          <p dir="auto" className="flex items-center gap-2 text-[13.5px] font-medium leading-6">
            <AlertTriangle className="h-4 w-4 shrink-0 text-warning" aria-hidden />
            {t("planApproval.exceptionsTitle")}
          </p>
          <ul className="space-y-1">
            {data.exceptions.map((exception, index) => (
              <li key={index} dir="auto" className="text-[13px] leading-6 break-words">
                <ExceptionLine exception={exception} keyPrefix="draftReview" />
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div>
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
          className="inline-flex items-center gap-2 min-h-12 px-3 -mx-3 rounded-xl text-[13.5px] font-medium text-primary transition hover:bg-primary/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
        >
          <ListChecks className="h-4 w-4" aria-hidden />
          {expanded ? t("planApproval.detailsHide") : t("planApproval.detailsShow")}
        </button>
        {expanded ? (
          <ul className="mt-2 divide-y divide-border rounded-xl border border-border">
            {data.changes.map((change, index) => (
              <li key={index} className="px-4 py-3 space-y-1 text-[13px] leading-6">
                <p dir="auto" className="font-medium break-words">
                  {changeTitle(t, change.entity, change.field)}
                  {change.entityId ? (
                    <>
                      {" · "}
                      <bdi dir="auto" title={change.entityId} className="tabular-nums font-normal text-muted-foreground">
                        {entityIdLabel(t, change)}
                      </bdi>
                    </>
                  ) : null}
                </p>
                <p dir="auto" className="text-muted-foreground break-words">
                  {t("planApproval.before")}: <Operand value={change.before} currency={data.currency} />
                  {" ← "}
                  {t("planApproval.after")}: <Operand value={change.after} currency={data.currency} />
                  {change.amountMinor !== null ? (
                    <>
                      {" · "}
                      <Money amountMinor={change.amountMinor} currency={data.currency} />
                    </>
                  ) : null}
                </p>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <footer className="space-y-4">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[12.5px] leading-6 text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <Fingerprint className="h-4 w-4" aria-hidden />
            {t("planApproval.hash")}:{" "}
            <bdi dir="ltr" title={data.changesHash} className="tabular-nums">
              {shortHash(data.changesHash)}
            </bdi>
          </span>
          {remaining ? (
            <span className="inline-flex items-center gap-1.5">
              <Clock className="h-4 w-4" aria-hidden />
              {remaining.kind === "minutes"
                ? t("draftReview.expiresInMinutes", { n: remaining.value })
                : t("draftReview.expiresInHours", { n: remaining.value })}
            </span>
          ) : null}
        </div>

        {state !== "pending-review" ? (
          <p
            role="status"
            dir="auto"
            className={`flex items-start gap-2.5 rounded-xl px-4 py-3 text-[13.5px] leading-6 ${
              state === "dismissed" ? "bg-surface" : "bg-warning/10"
            }`}
          >
            {StateIcon ? <StateIcon className="h-5 w-5 shrink-0 mt-0.5" aria-hidden /> : null}
            <span className="min-w-0">{t(`draftReview.state.${state}`)}</span>
          </p>
        ) : confirming ? (
          <div className="rounded-xl border border-border px-4 py-4 space-y-4">
            <div className="space-y-1">
              <p dir="auto" className="text-[14px] font-medium leading-7">
                {t("draftReview.confirmDismissTitle")}
              </p>
              <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
                {t("draftReview.confirmDismissBody")}
              </p>
            </div>
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                disabled={submitting}
                onClick={submitDismiss}
                className="min-h-12 px-5 rounded-xl bg-destructive text-destructive-foreground text-[14px] font-semibold transition hover:bg-destructive/90 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-destructive/50"
              >
                {submitting ? t("draftReview.dismissing") : t("draftReview.confirmDismiss")}
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => setConfirming(false)}
                className="min-h-12 px-5 rounded-xl border border-border text-[14px] font-medium transition hover:border-primary/40 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
              >
                {t("planApproval.cancel")}
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {canDismiss ? (
              <div className="flex flex-wrap gap-3">
                {!(reviewed || data.reviewed) ? (
                  <button
                    type="button"
                    disabled={reviewing || submitting}
                    onClick={submitReview}
                    className="inline-flex items-center gap-2 min-h-12 px-5 rounded-xl border border-border text-[14px] font-medium transition hover:border-primary/40 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
                  >
                    <Eye className="h-4 w-4" aria-hidden />
                    {reviewing ? t("draftReview.reviewing") : t("draftReview.markReviewed")}
                  </button>
                ) : null}
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setConfirming(true)}
                  className="inline-flex items-center gap-2 min-h-12 px-5 rounded-xl border border-destructive/40 text-destructive text-[14px] font-medium transition hover:bg-destructive/5 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-destructive/50"
                >
                  <X className="h-4 w-4" aria-hidden />
                  {t("draftReview.dismiss")}
                </button>
              </div>
            ) : (
              <p role="status" dir="auto" className="text-[13px] leading-6 text-muted-foreground">
                {t("draftReview.state.not_dismissable")}
              </p>
            )}
            <p dir="auto" className="text-[12.5px] leading-6 text-muted-foreground">
              {t("draftReview.note")}
            </p>
          </div>
        )}

        {dismissError ? (
          <p role="alert" dir="auto" className="text-[13px] leading-6 text-destructive">
            <BidiText text={t(`draftReview.dismissError.${dismissError}`)} />
          </p>
        ) : null}
      </footer>
    </Shell>
  );
}

/** Flag gate: renders nothing unless explicitly enabled (default OFF). */
export function DraftReviewCardGate(props) {
  if (!isDraftReviewCardEnabled()) return null;
  return <DraftReviewCard {...props} />;
}
