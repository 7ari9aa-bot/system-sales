import React from "react";
import { channelAr, contextLabel, formatDayTime, statusAr } from "./chatModel";

/**
 * Structured cards inline in the thread — the only place a decision or a
 * confirmation can execute. Free-text approval in the chat approves
 * nothing, and the decision card says so in plain Arabic. Raw ids/kinds
 * are never shown; the merchant sees human labels only.
 */

const btn =
  "inline-flex min-h-11 items-center justify-center rounded-xl px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50";
const btnPrimary = `${btn} bg-foreground text-background hover:opacity-90`;
const btnGhost = `${btn} border border-border bg-card text-foreground hover:bg-surface`;
const cardCls = "space-y-2.5 rounded-2xl border border-border bg-card p-4 text-sm shadow-sm";

function CardShell({ label, children, tone }) {
  const toneCls =
    tone === "decision"
      ? "border-foreground/40"
      : tone === "confirm"
        ? "border-amber-600/50"
        : "border-border";
  return (
    <article
      className={`${cardCls} ${toneCls}`}
      aria-label={label}
      data-testid={`bm-card-${tone || "info"}`}
    >
      {children}
    </article>
  );
}


function DecisionActions({ card, busy, onDecide }) {
  const [pending, setPending] = React.useState(null); // "rejected" | "changes_requested"
  const [reason, setReason] = React.useState("");

  const choose = (actionId) => {
    // Reject stops the post and changes need a reason the preparer can
    // act on — both confirm inline instead of firing on first tap.
    if (actionId === "rejected" || actionId === "changes_requested") {
      setPending(actionId);
      return;
    }
    onDecide?.(card, actionId);
  };

  return (
    <CardShell label="كارت قرار" tone="decision">
      <h3 className="font-semibold text-foreground">{card.title}</h3>
      {card.headline ? (
        <p dir="auto" className="leading-6 text-foreground/90">
          {card.headline}
        </p>
      ) : null}
      {card.channel || card.scheduled_at ? (
        <p className="text-xs text-muted-foreground">
          {[channelAr(card.channel), card.scheduled_at ? formatDayTime(card.scheduled_at) : null]
            .filter(Boolean)
            .join(" — ")}
        </p>
      ) : null}
      {card.note ? <p className="text-xs leading-5 text-muted-foreground">{card.note}</p> : null}

      {pending === "changes_requested" ? (
        <div className="space-y-2 pt-1">
          <label className="block text-xs font-medium text-muted-foreground" htmlFor="bm-decision-reason">
            ايه اللي يتعدل؟
          </label>
          <textarea
            id="bm-decision-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            dir="auto"
            rows={2}
            placeholder="اكتب سبب التعديل…"
            className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm leading-6 outline-none placeholder:text-muted-foreground focus:border-foreground/40"
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={busy || !reason.trim()}
              onClick={() => onDecide?.(card, "changes_requested", reason.trim())}
            >
              ابعت طلب التعديل
            </button>
            <button type="button" className={btnGhost} disabled={busy} onClick={() => setPending(null)}>
              ارجع
            </button>
          </div>
        </div>
      ) : pending === "rejected" ? (
        <div className="space-y-2 pt-1" role="alert">
          <p className="leading-6">متأكد إنك هترفض البوست ده وتوقّفه؟</p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={busy}
              onClick={() => onDecide?.(card, "rejected")}
            >
              أيوه، ارفض ووقّف
            </button>
            <button type="button" className={btnGhost} disabled={busy} onClick={() => setPending(null)}>
              لأ، ارجع
            </button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2 pt-1">
          {(card.actions || []).map((action) => (
            <button
              key={action.id}
              type="button"
              className={action.id === "approved" ? btnPrimary : btnGhost}
              disabled={busy}
              onClick={() => choose(action.id)}
            >
              {action.label}
            </button>
          ))}
        </div>
      )}
      <p className="text-xs leading-5 text-muted-foreground">
        الموافقة من الكارت ده بس — كتابة «موافق» في الشات ما بتوافقش على حاجة.
      </p>
    </CardShell>
  );
}

export default function DecisionCard({
  card,
  busy,
  onDecide,
  onConfirm,
  onSelectCandidate,
  onNavigate,
}) {
  if (!card?.kind) return null;

  if (card.kind === "decision") {
    return <DecisionActions card={card} busy={busy} onDecide={onDecide} />;
  }

  if (card.kind === "confirmation") {
    return (
      <CardShell label="كارت تأكيد" tone="confirm">
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.preview?.diff?.length ? (
          <ul className="space-y-1 leading-6">
            {card.preview.diff.map((diff, index) => (
              <li key={index}>
                <span dir="auto">{String(diff.before ?? "—")}</span>
                {" ← "}
                <span dir="auto" className="font-medium">
                  {String(diff.after ?? "—")}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
        {card.preview?.effect ? <p className="leading-6">{card.preview.effect}</p> : null}
        <p className="text-xs leading-5 text-muted-foreground">
          {card.note ? `${card.note} ` : ""}
          {card.expires_at
            ? `التأكيد ده بينتهي ${formatDayTime(card.expires_at)}، وبعدها لازم يتعمل من جديد.`
            : null}
        </p>
        <div className="pt-1">
          <button
            type="button"
            className={btnPrimary}
            disabled={busy || !card.confirmation_token}
            onClick={() => onConfirm?.(card)}
          >
            أكّد التنفيذ
          </button>
        </div>
      </CardShell>
    );
  }

  if (card.kind === "clarification") {
    return (
      <CardShell label="اختيار العنصر">
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.reason ? <p className="leading-6 text-muted-foreground">{card.reason}</p> : null}
        <div className="flex flex-wrap gap-2 pt-1">
          {(card.candidates || []).map((candidate, index) => (
            <button
              key={`${candidate.kind}-${candidate.id}-${index}`}
              type="button"
              className={btnGhost}
              disabled={busy}
              onClick={() => onSelectCandidate?.(candidate)}
            >
              <span dir="auto">
                {candidate.headline || candidate.title || contextLabel(candidate)}
              </span>
            </button>
          ))}
        </div>
      </CardShell>
    );
  }

  if (card.kind === "provenance") {
    return (
      <CardShell label="مصدر العنصر">
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.source ? (
          <p className="leading-6">
            المصدر: {card.source}
            {card.backdrop_generated ? " — الخلفية مولّدة بالذكاء الاصطناعي" : ""}
            {card.product_image_locked ? " — صورة المنتج حقيقية ومقفولة" : ""}
          </p>
        ) : null}
        {card.facts_note ? <p className="leading-6 text-muted-foreground">{card.facts_note}</p> : null}
        {card.approval ? (
          <p className="leading-6">
            {card.approval.live
              ? "الموافقة سارية على النسخة الحالية."
              : "الموافقة مش سارية على النسخة الحالية — أي تعديل بيحتاج موافقة جديدة."}
          </p>
        ) : null}
      </CardShell>
    );
  }

  if (card.kind === "status" || card.kind === "performance") {
    return (
      <CardShell label={card.title || "الحالة"}>
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.profile_status ? (
          <p className="leading-6">حالة التسويق: {statusAr(card.profile_status) || "—"}</p>
        ) : null}
        {card.queue_count !== undefined && card.queue_count !== null ? (
          <p className="leading-6">
            بوستات مستنية موافقتك: <bdi>{card.queue_count}</bdi>
          </p>
        ) : null}
        {card.publish_counts ? (
          <p className="leading-6">
            النشر:{" "}
            {Object.entries(card.publish_counts)
              .map(([key, value]) => `${statusAr(key) || key}: ${value}`)
              .join(" — ") || "لسه مفيش نشر"}
          </p>
        ) : null}
        {card.unknown_note ? (
          <p className="rounded-xl border border-amber-600/50 bg-amber-500/5 p-2.5 leading-6">
            {card.unknown_note}
          </p>
        ) : null}
        {card.scope ? <p className="text-xs leading-5 text-muted-foreground">{card.scope}</p> : null}
      </CardShell>
    );
  }

  if (card.kind === "navigation") {
    return (
      <CardShell label="فتح شاشة">
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.reason ? <p className="leading-6 text-muted-foreground">{card.reason}</p> : null}
        {onNavigate ? (
          <div className="pt-1">
            <button type="button" className={btnGhost} disabled={busy} onClick={() => onNavigate(card)}>
              افتح الشاشة
            </button>
          </div>
        ) : null}
      </CardShell>
    );
  }

  if (["request", "result", "refusal"].includes(card.kind)) {
    return (
      <CardShell label={card.title || "نتيجة الطلب"}>
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.note ? <p className="leading-6 text-muted-foreground">{card.note}</p> : null}
        {card.reason ? <p className="leading-6 text-muted-foreground">{card.reason}</p> : null}
        {card.navigation && onNavigate ? (
          <div className="pt-1">
            <button
              type="button"
              className={btnGhost}
              disabled={busy}
              onClick={() => onNavigate(card.navigation)}
            >
              افتح الشاشة
            </button>
          </div>
        ) : null}
      </CardShell>
    );
  }

  if (card.kind === "element") {
    const label = contextLabel({
      ...(card.element || {}),
      label: card.element?.headline || card.element?.title,
    });
    const status = statusAr(card.element?.status);
    return (
      <p className="rounded-xl bg-surface px-3 py-2 text-xs leading-5 text-muted-foreground">
        بنتكلم عن: <span dir="auto" className="text-foreground">{label}</span>
        {status ? ` — ${status}` : ""}
      </p>
    );
  }

  // Unknown card kinds render nothing rather than dumping raw payloads.
  return null;
}
