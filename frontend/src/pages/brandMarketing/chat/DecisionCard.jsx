import React from "react";
import { channelAr, contextLabel, formatDayTime, statusAr } from "./chatModel";

const OPEN_STATUSES = ["in_review", "changes_requested", "draft"];
const MISSING_AR = {
  image: "صورة مصيّرة", price: "سعر معروف",
  account: "حساب مرتبط", scheduled_at: "موعد مجدول",
};
// Backend media_format values (feed/carousel/story); post/reel legacy.
const FORMAT_AR = {
  feed: "منشور", post: "منشور", carousel: "كاروسيل", story: "ستوري", reel: "ريل",
};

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


function DecisionActions({ card, busy, onDecide, decided }) {
  const [pending, setPending] = React.useState(null); // "rejected" | "changes_requested"
  const [reason, setReason] = React.useState("");
  // Decided locally, or the card itself says the decision is closed:
  // the actions die. A persisted stale card that slips through is
  // still refused server-side by revision+hash/status.
  const closed = Boolean(decided) || (card.status && !OPEN_STATUSES.includes(card.status));
  const preview = card.preview || card;
  const targets = preview.targets || card.targets || [];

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
    <CardShell label="بطاقة قرار" tone="decision">
      <h3 className="font-semibold text-foreground">{card.title}</h3>
      {card.headline ? (
        <p dir="auto" className="font-medium leading-6 text-foreground/90">
          {card.headline}
        </p>
      ) : null}
      {targets.map((target) => (
        <div key={target.channel} className="space-y-1.5">
          <p className="text-xs text-muted-foreground">
            {channelAr(target.channel) || "قناة"} —{" "}
            {target.account_connected ? (
              <span dir="auto">{target.account_name || "حساب مرتبط"}</span>
            ) : (
              "غير مرتبط"
            )}
            {target.media_format
              ? <> — {FORMAT_AR[target.media_format] || "شكل المحتوى غير معروف"}</>
              : null}
          </p>
          <div className="flex flex-wrap gap-2">
            {(target.images || []).map((img, i) =>
              img.storage_ref && /^https?:/.test(img.storage_ref) ? (
                <img
                  key={i}
                  src={img.storage_ref}
                  alt={`صورة المنشور ${i + 1}`}
                  className="h-36 w-auto rounded-xl border border-border object-contain"
                />
              ) : (
                <p key={i} className="rounded-xl border border-border p-3 text-xs text-muted-foreground">
                  لم تُصيَّر الصورة بعد
                </p>
              ),
            )}
            {(target.images || []).length === 0 ? (
              <p className="rounded-xl border border-border p-3 text-xs text-muted-foreground">
                لا توجد بعد صورة مُصيَّرة لهذا المنشور
              </p>
            ) : null}
          </div>
        </div>
      ))}
      {preview.caption ? (
        <p className="whitespace-pre-line rounded-xl bg-surface p-3 leading-6" dir="auto">
          {preview.caption}
        </p>
      ) : preview.body ? (
        <p className="whitespace-pre-line leading-6" dir="auto">{preview.body}</p>
      ) : null}
      <dl className="grid grid-cols-2 gap-2 text-[13px]">
        {preview.product_title ? (
          <div><dt className="text-muted-foreground">المنتج</dt><dd dir="auto">{preview.product_title}</dd></div>
        ) : null}
        <div>
          <dt className="text-muted-foreground">السعر</dt>
          <dd><bdi>{preview.price ?? "غير معروف"}</bdi> {preview.currency || ""}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">المخزون</dt>
          <dd>
            {statusAr(preview.availability) || "—"}
            {preview.stock_count != null ? <> — <bdi>{preview.stock_count}</bdi> قطعة</> : null}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">القناة</dt>
          <dd>{channelAr(card.channel || targets[0]?.channel) || "—"}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">الموعد المقترح</dt>
          <dd>{preview.scheduled_at ? formatDayTime(preview.scheduled_at) : "غير محدد"}</dd>
        </div>
        {preview.cta ? (
          <div><dt className="text-muted-foreground">دعوة الإجراء</dt><dd dir="auto">{preview.cta}</dd></div>
        ) : null}
      </dl>
      {(preview.missing || []).length ? (
        <p className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-2">
          ينقص قبل النشر:{" "}
          {preview.missing.map((m) => MISSING_AR[m] || "عنصر ناقص").join("، ")}.
        </p>
      ) : null}
      {preview.backdrop_generated ? (
        <p className="text-xs text-muted-foreground">
          الخلفية مولّدة بالذكاء الاصطناعي، وصورة المنتج حقيقية ومثبّتة.
        </p>
      ) : null}
      {card.note ? <p className="text-xs leading-5 text-muted-foreground">{card.note}</p> : null}

      {pending === "changes_requested" ? (
        <div className="space-y-2 pt-1">
          <label className="block text-xs font-medium text-muted-foreground" htmlFor="bm-decision-reason">
            ما الذي يُعدَّل؟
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
              disabled={busy || closed || !reason.trim()}
              onClick={() => onDecide?.(card, "changes_requested", reason.trim())}
            >
              إرسال طلب التعديل
            </button>
            <button type="button" className={btnGhost} disabled={busy || closed} onClick={() => setPending(null)}>
              ارجع
            </button>
          </div>
        </div>
      ) : pending === "rejected" ? (
        <div className="space-y-2 pt-1" role="alert">
          <p className="leading-6">هل أنت متأكد أنك سترفض هذا المنشور وتوقفه؟</p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={busy || closed}
              onClick={() => onDecide?.(card, "rejected")}
            >
              نعم، ارفض وأوقف
            </button>
            <button type="button" className={btnGhost} disabled={busy || closed} onClick={() => setPending(null)}>
              لا، عودة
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
              disabled={busy || closed}
              onClick={() => choose(action.id)}
            >
              {action.label}
            </button>
          ))}
        </div>
      )}
      {closed ? (
        <p className="text-xs font-medium text-muted-foreground" data-testid="bm-decision-closed">
          سُجّل القرار على هذه النسخة وأُغلق — لن تُنفَّذ هذه البطاقة مرة أخرى.
        </p>
      ) : null}
      <p className="text-xs leading-5 text-muted-foreground">
        الموافقة من هذه البطاقة فقط ومرتبطة بالنسخة المعروضة تمامًا — كتابة «موافق» في المحادثة لا تُعد موافقة على شيء.
      </p>
    </CardShell>
  );
}

export default function DecisionCard({
  card,
  busy,
  decided,
  confirmed,
  onDecide,
  onConfirm,
  onSelectCandidate,
  onNavigate,
}) {
  if (!card?.kind) return null;

  if (card.kind === "decision") {
    return <DecisionActions card={card} busy={busy} decided={decided} onDecide={onDecide} />;
  }

  if (card.kind === "confirmation") {
    return (
      <CardShell label="بطاقة تأكيد" tone="confirm">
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
        {card.note || card.expires_at ? (
          <p className="text-xs leading-5 text-muted-foreground">
            {card.note ? `${card.note} ` : ""}
            {card.expires_at
              ? `ينتهي هذا التأكيد في ${formatDayTime(card.expires_at)}، وبعدها يجب إنشاؤه من جديد.`
              : null}
          </p>
        ) : null}
        <div className="pt-1">
          <button
            type="button"
            className={btnPrimary}
            disabled={busy || confirmed || !card.confirmation_token}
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
              : "الموافقة غير سارية على النسخة الحالية — أي تعديل يحتاج موافقة جديدة."}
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
            منشورات بانتظار موافقتك: <bdi>{card.queue_count}</bdi>
          </p>
        ) : null}
        {card.publish_counts ? (
          <p className="leading-6">
            النشر:{" "}
            {Object.entries(card.publish_counts)
              .map(([key, value]) => `${statusAr(key) || "حالة نشر مسجلة"}: ${value}`)
              .join(" — ") || "لا يوجد نشر بعد"}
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
        الحديث عن: <span dir="auto" className="text-foreground">{label}</span>
        {status ? ` — ${status}` : ""}
      </p>
    );
  }

  // Unknown card kinds render nothing rather than dumping raw payloads.
  return null;
}
