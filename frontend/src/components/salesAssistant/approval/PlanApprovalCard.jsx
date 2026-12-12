/**
 * Plan approval card (FIHRIST v2 Phase 7, Team B; Phase 10 renders the
 * Phase-9 prepare capabilities and wires the flag-gated inbox into the
 * assistant page) — FLAG OFF by default; see planApprovalContract.js
 * for the real decide API this renders (reconciled at integration).
 *
 * Screen-only decision: this card is the only place approve/reject can
 * be pressed. Voice may prepare a plan and surface this card, but there
 * is no voice confirm path here or in the client contract (L4 rule).
 *
 * Visual patterns copied from the real assistant surface: rounded-2xl
 * border bg-card cards and Badge tones (BlockRenderer), dir="auto" on
 * Arabic copy inside the product's LTR layout (MessageList), money via
 * regional.formatCurrency (bidi-verified), comfortable card spacing and
 * NO reserved empty gutter for the floating voice circle.
 */
import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Check,
  Clock,
  Fingerprint,
  ListChecks,
  ShieldCheck,
  Undo2,
  X,
} from "lucide-react";
import { Badge } from "@/components/dashboard/ui";
import { humanizeKey } from "@/lib/approvalPayload";
import { BidiText } from "@/lib/bidiText";
import { useT } from "@/lib/i18n";
import { formatCurrency } from "@/lib/regional";
import {
  classifyPlanApprovalError,
  decidePlanApproval,
  isPlanApprovalCardEnabled,
} from "./planApprovalContract";
import {
  approveNeedsConfirm,
  deriveCardState,
  expiryRemaining,
  groupChanges,
  highImpactReasons,
  isDecided,
  isKnownCapability,
  operandDisplay,
  operandParts,
  parseException,
  planTotals,
  shortHash,
} from "./planApprovalView";

/** Server label wins; known entity/field names translate; anything else
 *  is humanised, never printed as a raw machine key. */
export function changeTitle(t, entity, field) {
  const entityLabel = t(`planApproval.entity.${entity}`, humanizeKey(entity));
  const fieldLabel = t(`planApproval.field.${field}`, humanizeKey(field));
  return `${entityLabel} · ${fieldLabel}`;
}

const RISK_TONE = { L2: "muted", L3: "primary", L4: "warning" };
const STATE_ICON = {
  approved: Check,
  rejected: Ban,
  expired: Clock,
  superseded: Undo2,
  reapproval_required: AlertTriangle,
};

export function Operand({ value, currency }) {
  const t = useT();
  const parts = operandParts(value);
  if (!parts) return <BidiText text={operandDisplay(value)} />;
  return (
    <>
      {parts.map((part, index) => (
        <span key={part.key}>
          {index > 0 ? " · " : null}
          {t(`planApproval.field.${part.key}`, humanizeKey(part.key))}:{" "}
          {part.amountMinor !== undefined ? (
            <Money amountMinor={part.amountMinor} currency={currency} />
          ) : part.mono ? (
            <bdi dir="ltr" className="tabular-nums">{part.value}</bdi>
          ) : (
            <BidiText text={part.value} />
          )}
        </span>
      ))}
    </>
  );
}

export function ExceptionLine({ exception, keyPrefix = "planApproval" }) {
  const t = useT();
  const { code, detail, reason } = parseException(exception);
  if (!code) return <BidiText text={detail} />;
  return (
    <>
      {t(`${keyPrefix}.exception.${code}`, t(`planApproval.exception.${code}`, humanizeKey(code)))}
      {reason ? ` (${t(`planApproval.exceptionReason.${reason}`, humanizeKey(reason))})` : null}
      {detail ? (
        <>
          {" — "}
          <bdi dir="auto" className="tabular-nums">{detail}</bdi>
        </>
      ) : null}
    </>
  );
}

/** Import sheets are named (Products/Variants/…); other entity ids are
 *  opaque or composite (supplier:variant:warehouse) and shown short. */
export function entityIdLabel(t, change) {
  if (!change.entityId) return null;
  if (change.entity === "import_sheet") {
    return t(`planApproval.sheet.${change.entityId}`, humanizeKey(change.entityId));
  }
  return change.entityId.split(":").map((part) => shortHash(part)).join(" · ");
}

export function Money({ amountMinor, currency }) {
  return (
    // formatCurrency already bidi-isolates (regional.jsx, live-verified);
    // wrapping it in dir="ltr" flips the Arabic abbreviation glyphs.
    <span className="tabular-nums font-medium">
      {formatCurrency(amountMinor / 100, false, currency ?? undefined)}
    </span>
  );
}

function Shell({ children, labelledBy }) {
  return (
    <section
      aria-labelledby={labelledBy}
      data-testid="plan-approval-card"
      className="rounded-2xl border border-border bg-card shadow-card p-5 sm:p-6 space-y-5 min-w-0"
    >
      {children}
    </section>
  );
}

export default function PlanApprovalCard({
  data,
  loading = false,
  error = null,
  onRetry,
  onDecide,
  now: nowProp,
}) {
  const t = useT();
  const [tick, setTick] = useState(() => Date.now());
  const [expanded, setExpanded] = useState(false);
  const [confirming, setConfirming] = useState(null); // "approve" | "reject" | null
  const [submitting, setSubmitting] = useState(false);
  const [decideError, setDecideError] = useState(null); // error kind | null
  const [localDecision, setLocalDecision] = useState(null);
  const [queued, setQueued] = useState(false);

  const now = nowProp ?? tick;
  const state = localDecision ?? deriveCardState(data, now);

  // Re-check expiry while the card sits open so the approve button
  // disappears on its own when the window closes.
  useEffect(() => {
    if (nowProp !== undefined || state !== "pending") return undefined;
    const id = setInterval(() => setTick(Date.now()), 30_000);
    return () => clearInterval(id);
  }, [nowProp, state]);

  if (loading) {
    return (
      <Shell>
        <p role="status" className="text-[13.5px] leading-6 text-muted-foreground">
          {t("planApproval.loading")}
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
          {t("planApproval.empty")}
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
            {t("planApproval.error")}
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
  const totals = planTotals(data);
  const impacts = highImpactReasons(data);
  const remaining = state === "pending" ? expiryRemaining(data.expiresAt, now) : null;
  const StateIcon = STATE_ICON[state];

  async function submit(approve) {
    setSubmitting(true);
    setDecideError(null);
    try {
      const decided = onDecide ? await onDecide(approve) : await decidePlanApproval(data, approve);
      // Server truth wins over the local guess when it is returned.
      const serverStatus = decided?.status;
      if (decided?.executionQueued) setQueued(true);
      setLocalDecision(
        serverStatus === "approved" || serverStatus === "rejected"
          ? serverStatus
          : approve
            ? "approved"
            : "rejected",
      );
      setConfirming(null);
    } catch (error) {
      // Fail honest with the specific reason; nothing executed.
      // Expired/conflict/hash-mismatch close the card; the rest keep
      // it decidable for a retry.
      const kind = classifyPlanApprovalError(error);
      setDecideError(kind);
      if (kind === "expired") setLocalDecision("expired");
      if (kind === "conflict" || kind === "hash_mismatch" || kind === "not_found") {
        setLocalDecision("not_decidable");
      }
      setConfirming(null);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Shell labelledBy="plan-approval-title">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="h-9 w-9 shrink-0 rounded-xl grid place-items-center bg-primary/10 text-primary">
            <ShieldCheck className="h-5 w-5" aria-hidden />
          </span>
          <h3 id="plan-approval-title" dir="auto" className="text-[16px] font-semibold leading-7">
            {t("planApproval.title")}
          </h3>
          {state === "pending" ? (
            <Badge tone="warning">
              <Clock className="h-3.5 w-3.5" aria-hidden />
              {t("planApproval.taskWaiting")}
            </Badge>
          ) : null}
        </div>
        {isKnownCapability(data.capability) ? (
          <p dir="auto" className="text-[14px] font-medium leading-7 break-words">
            {t(`planApproval.capability.${data.capability}`)}
          </p>
        ) : data.summary ? (
          <p dir="auto" className="text-[14px] leading-7 break-words">
            <BidiText text={data.summary} />
          </p>
        ) : null}
        {data.scope?.reason ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("planApproval.stockReason")}:{" "}
            {t(`planApproval.stockReason.${data.scope.reason}`, humanizeKey(data.scope.reason))}
          </p>
        ) : null}
        {typeof data.scope?.ready_rows === "number" ? (
          <p dir="auto" className="text-[13px] leading-6 text-muted-foreground">
            {t("planApproval.importReady")}:{" "}
            <bdi dir="ltr" className="tabular-nums">{data.scope.ready_rows}</bdi>
            {typeof data.scope?.isolated_rows === "number" && data.scope.isolated_rows > 0 ? (
              <>
                {" · "}
                {t("planApproval.importIsolated")}:{" "}
                <bdi dir="ltr" className="tabular-nums">{data.scope.isolated_rows}</bdi>
              </>
            ) : null}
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
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={RISK_TONE[data.risk] || "muted"}>
            {t(`planApproval.risk.${data.risk}`)}
          </Badge>
          <Badge tone={data.reversibility === "irreversible" ? "destructive" : "muted"}>
            {t(`planApproval.reversibility.${data.reversibility}`)}
          </Badge>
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
                {group.items.every((item) => item.label && item.label === group.items[0].label) ? group.items[0].label : changeTitle(t, group.entity, group.field)}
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
                <ExceptionLine exception={exception} />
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
                  {change.label || changeTitle(t, change.entity, change.field)}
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
                ? t("planApproval.expiresInMinutes", { n: remaining.value })
                : t("planApproval.expiresInHours", { n: remaining.value })}
            </span>
          ) : null}
        </div>

        {state !== "pending" ? (
          <p
            role="status"
            dir="auto"
            className={`flex items-start gap-2.5 rounded-xl px-4 py-3 text-[13.5px] leading-6 ${
              state === "approved"
                ? "bg-success/10"
                : isDecided(state)
                  ? "bg-surface"
                  : "bg-warning/10"
            }`}
          >
            {StateIcon ? <StateIcon className="h-5 w-5 shrink-0 mt-0.5" aria-hidden /> : null}
            <span className="min-w-0">
              {t(`planApproval.state.${state}`)}
              {state === "approved" && (queued || data.executionQueued)
                ? ` ${t("planApproval.executionQueued")}`
                : ""}
            </span>
          </p>
        ) : confirming ? (
          <div className="rounded-xl border border-border px-4 py-4 space-y-4">
            <p dir="auto" className="text-[14px] font-medium leading-7">
              {confirming === "approve"
                ? t("planApproval.confirmApproveTitle")
                : t("planApproval.confirmRejectTitle")}
            </p>
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                disabled={submitting}
                onClick={() => submit(confirming === "approve")}
                className={`min-h-12 px-5 rounded-xl text-[14px] font-semibold transition disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
                  confirming === "approve"
                    ? "bg-primary text-primary-foreground hover:bg-primary/90"
                    : "bg-destructive text-destructive-foreground hover:bg-destructive/90"
                }`}
              >
                {submitting
                  ? t("planApproval.deciding")
                  : confirming === "approve"
                    ? t("planApproval.confirmApprove")
                    : t("planApproval.confirmReject")}
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => setConfirming(null)}
                className="min-h-12 px-5 rounded-xl border border-border text-[14px] font-medium transition hover:border-primary/40 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
              >
                {t("planApproval.cancel")}
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                disabled={submitting}
                onClick={() =>
                  approveNeedsConfirm(data) ? setConfirming("approve") : submit(true)
                }
                className="inline-flex items-center gap-2 min-h-12 px-6 rounded-xl bg-primary text-primary-foreground text-[14px] font-semibold transition hover:bg-primary/90 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
              >
                <Check className="h-4 w-4" aria-hidden />
                {submitting ? t("planApproval.deciding") : t("planApproval.approve")}
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={() => setConfirming("reject")}
                className="inline-flex items-center gap-2 min-h-12 px-5 rounded-xl border border-destructive/40 text-destructive text-[14px] font-medium transition hover:bg-destructive/5 disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-destructive/50"
              >
                <X className="h-4 w-4" aria-hidden />
                {t("planApproval.reject")}
              </button>
            </div>
            <p dir="auto" className="text-[12.5px] leading-6 text-muted-foreground">
              {t("planApproval.screenOnly")} {t("planApproval.notExecuted")}
            </p>
          </div>
        )}

        {decideError ? (
          <p role="alert" dir="auto" className="text-[13px] leading-6 text-destructive">
            {t(`planApproval.decideError.${decideError}`, t("planApproval.decideError"))}
          </p>
        ) : null}
      </footer>
    </Shell>
  );
}

/** Flag gate: renders nothing unless explicitly enabled (default OFF). */
export function PlanApprovalCardGate(props) {
  if (!isPlanApprovalCardEnabled()) return null;
  return <PlanApprovalCard {...props} />;
}
