import React from "react";
import { bm, useBmLang } from "../i18n";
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
const MISSING_EN = {
  image: "Rendered image", price: "Known price",
  account: "Connected account", scheduled_at: "Scheduled time",
};
const FORMAT_EN = {
  feed: "Post", post: "Post", carousel: "Carousel", story: "Story", reel: "Reel",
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
        ? "border-warning/50"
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
  const lang = useBmLang();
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
    <CardShell label={bm(lang, "بطاقة قرار", "Decision card")} tone="decision">
      <h3 className="font-semibold text-foreground">{card.title}</h3>
      {card.headline ? (
        <p dir="auto" className="font-medium leading-6 text-foreground/90">
          {card.headline}
        </p>
      ) : null}
      {targets.map((target) => (
        <div key={target.channel} className="space-y-1.5">
          <p className="text-xs text-muted-foreground">
            {channelAr(target.channel, lang) || bm(lang, "قناة", "Channel")} —{" "}
            {target.account_connected ? (
              <span dir="auto">{target.account_name || bm(lang, "حساب مرتبط", "Connected account")}</span>
            ) : (
              bm(lang, "غير مرتبط", "Not connected")
            )}
            {target.media_format
              ? <> — {(lang === "en" ? FORMAT_EN : FORMAT_AR)[target.media_format] || bm(lang, "شكل المحتوى غير معروف", "Unknown content format")}</>
              : null}
          </p>
          <div className="flex flex-wrap gap-2">
            {(target.images || []).map((img, i) =>
              img.storage_ref && /^https?:/.test(img.storage_ref) ? (
                <img
                  key={i}
                  src={img.storage_ref}
                  alt={bm(lang, `صورة المنشور ${i + 1}`, `Post image ${i + 1}`)}
                  className="h-36 w-auto rounded-xl border border-border object-contain"
                />
              ) : (
                <p key={i} className="rounded-xl border border-border p-3 text-xs text-muted-foreground">
{bm(lang, "لم تُصيَّر الصورة بعد", "The image has not been rendered yet")}
</p>
              ),
            )}
            {(target.images || []).length === 0 ? (
              <p className="rounded-xl border border-border p-3 text-xs text-muted-foreground">
{bm(lang, "لا توجد بعد صورة مُصيَّرة لهذا المنشور", "There is no rendered image for this post yet")}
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
          <div><dt className="text-muted-foreground">{bm(lang, "المنتج", "Product")}</dt><dd dir="auto">{preview.product_title}</dd></div>
        ) : null}
        <div>
          <dt className="text-muted-foreground">{bm(lang, "السعر", "Price")}</dt>
          <dd><bdi>{preview.price ?? bm(lang, "غير معروف", "Unknown")}</bdi> {preview.currency || ""}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{bm(lang, "المخزون", "Stock")}</dt>
          <dd>
            {statusAr(preview.availability, lang) || "—"}
            {preview.stock_count != null ? <> — <bdi>{preview.stock_count}</bdi> {bm(lang, "قطعة", "pieces")}</> : null}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{bm(lang, "القناة", "Channel")}</dt>
          <dd>{channelAr(card.channel || targets[0]?.channel, lang) || "—"}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">{bm(lang, "الموعد المقترح", "Proposed time")}</dt>
          <dd>{preview.scheduled_at ? formatDayTime(preview.scheduled_at, lang) : bm(lang, "غير محدد", "Not set")}</dd>
        </div>
        {preview.cta ? (
          <div><dt className="text-muted-foreground">{bm(lang, "دعوة الإجراء", "Call to action")}</dt><dd dir="auto">{preview.cta}</dd></div>
        ) : null}
      </dl>
      {(preview.missing || []).length ? (
        <p className="rounded-xl border border-warning/40 bg-warning/10 p-2">
{bm(lang, "ينقص قبل النشر:", "Missing before publishing:")}{" "}
          {preview.missing.map((m) => (lang === "en" ? MISSING_EN : MISSING_AR)[m] || bm(lang, "عنصر ناقص", "Missing item")).join(bm(lang, "، ", ", "))}.
        </p>
      ) : null}
      {preview.backdrop_generated ? (
        <p className="text-xs text-muted-foreground">
{bm(lang, "الخلفية مولّدة بالذكاء الاصطناعي، وصورة المنتج حقيقية ومثبّتة.", "The backdrop is AI-generated; the product image is real and fixed.")}
</p>
      ) : null}
      {card.note ? <p className="text-xs leading-5 text-muted-foreground">{card.note}</p> : null}

      {pending === "changes_requested" ? (
        <div className="space-y-2 pt-1">
          <label className="block text-xs font-medium text-muted-foreground" htmlFor="bm-decision-reason">
{bm(lang, "ما الذي يُعدَّل؟", "What should change?")}
</label>
          <textarea
            id="bm-decision-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            dir="auto"
            rows={2}
            placeholder={bm(lang, "اكتب سبب التعديل…", "Write the reason for the change…")}
            className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm leading-6 outline-none placeholder:text-muted-foreground focus:border-foreground/40"
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={busy || closed || !reason.trim()}
              onClick={() => onDecide?.(card, "changes_requested", reason.trim())}
            >
{bm(lang, "إرسال طلب التعديل", "Send the change request")}
</button>
            <button type="button" className={btnGhost} disabled={busy || closed} onClick={() => setPending(null)}>
{bm(lang, "ارجع", "Back")}
</button>
          </div>
        </div>
      ) : pending === "rejected" ? (
        <div className="space-y-2 pt-1" role="alert">
          <p className="leading-6">{bm(lang, "هل أنت متأكد أنك سترفض هذا المنشور وتوقفه؟", "Are you sure you want to reject this post and stop it?")}</p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={btnPrimary}
              disabled={busy || closed}
              onClick={() => onDecide?.(card, "rejected")}
            >
{bm(lang, "نعم، ارفض وأوقف", "Yes, reject and stop")}
</button>
            <button type="button" className={btnGhost} disabled={busy || closed} onClick={() => setPending(null)}>
{bm(lang, "لا، عودة", "No, go back")}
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
{bm(lang, "سُجّل القرار على هذه النسخة وأُغلق — لن تُنفَّذ هذه البطاقة مرة أخرى.", "The decision was recorded on this version and closed — this card will not run again.")}
</p>
      ) : null}
      <p className="text-xs leading-5 text-muted-foreground">
{bm(lang, "الموافقة من هذه البطاقة فقط ومرتبطة بالنسخة المعروضة تمامًا — كتابة «موافق» في المحادثة لا تُعد موافقة على شيء.", "Approval happens only from this card and is bound to the exact version shown — typing \"approved\" in the chat approves nothing.")}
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
  const lang = useBmLang();
  if (!card?.kind) return null;

  if (card.kind === "decision") {
    return <DecisionActions card={card} busy={busy} decided={decided} onDecide={onDecide} />;
  }

  if (card.kind === "confirmation") {
    return (
      <CardShell label={bm(lang, "بطاقة تأكيد", "Confirmation card")} tone="confirm">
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
              ? bm(lang, `ينتهي هذا التأكيد في ${formatDayTime(card.expires_at, lang)}، وبعدها يجب إنشاؤه من جديد.`, `This confirmation expires at ${formatDayTime(card.expires_at, lang)}, after which it must be created again.`)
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
{bm(lang, "أكّد التنفيذ", "Confirm execution")}
</button>
        </div>
      </CardShell>
    );
  }

  if (card.kind === "clarification") {
    return (
      <CardShell label={bm(lang, "اختيار العنصر", "Choose the item")}>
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
                {candidate.headline || candidate.title || contextLabel(candidate, lang)}
              </span>
            </button>
          ))}
        </div>
      </CardShell>
    );
  }

  if (card.kind === "provenance") {
    return (
      <CardShell label={bm(lang, "مصدر العنصر", "Item provenance")}>
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.source ? (
          <p className="leading-6">
{bm(lang, "المصدر:", "Source:")} {card.source}
            {card.backdrop_generated ? bm(lang, " — الخلفية مولّدة بالذكاء الاصطناعي", " — AI-generated backdrop") : ""}
            {card.product_image_locked ? bm(lang, " — صورة المنتج حقيقية ومقفولة", " — real product image, locked") : ""}
          </p>
        ) : null}
        {card.facts_note ? <p className="leading-6 text-muted-foreground">{card.facts_note}</p> : null}
        {card.approval ? (
          <p className="leading-6">
            {card.approval.live
              ? bm(lang, "الموافقة سارية على النسخة الحالية.", "Approval applies to the current version.")
              : bm(lang, "الموافقة غير سارية على النسخة الحالية — أي تعديل يحتاج موافقة جديدة.", "Approval does not apply to the current version — any change needs a new approval.")}
          </p>
        ) : null}
      </CardShell>
    );
  }

  if (card.kind === "status" || card.kind === "performance") {
    return (
      <CardShell label={card.title || bm(lang, "الحالة", "Status")}>
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.profile_status ? (
          <p className="leading-6">{bm(lang, "حالة التسويق:", "Marketing status:")} {statusAr(card.profile_status, lang) || "—"}</p>
        ) : null}
        {card.queue_count !== undefined && card.queue_count !== null ? (
          <p className="leading-6">
{bm(lang, "منشورات بانتظار موافقتك:", "Posts awaiting your approval:")} <bdi>{card.queue_count}</bdi>
          </p>
        ) : null}
        {card.publish_counts ? (
          <p className="leading-6">
{bm(lang, "النشر:", "Publishing:")}{" "}
            {Object.entries(card.publish_counts)
              .map(([key, value]) => `${statusAr(key, lang) || bm(lang, "حالة نشر مسجلة", "Recorded publishing status")}: ${value}`)
              .join(" — ") || bm(lang, "لا يوجد نشر بعد", "Nothing published yet")}
          </p>
        ) : null}
        {card.unknown_note ? (
          <p className="rounded-xl border border-warning/50 bg-warning/5 p-2.5 leading-6">
            {card.unknown_note}
          </p>
        ) : null}
        {card.scope ? <p className="text-xs leading-5 text-muted-foreground">{card.scope}</p> : null}
      </CardShell>
    );
  }

  if (card.kind === "navigation") {
    return (
      <CardShell label={bm(lang, "فتح شاشة", "Open a screen")}>
        <h3 className="font-semibold text-foreground">{card.title}</h3>
        {card.reason ? <p className="leading-6 text-muted-foreground">{card.reason}</p> : null}
        {onNavigate ? (
          <div className="pt-1">
            <button type="button" className={btnGhost} disabled={busy} onClick={() => onNavigate(card)}>
{bm(lang, "افتح الشاشة", "Open the screen")}
</button>
          </div>
        ) : null}
      </CardShell>
    );
  }

  if (["request", "result", "refusal"].includes(card.kind)) {
    return (
      <CardShell label={card.title || bm(lang, "نتيجة الطلب", "Request result")}>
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
{bm(lang, "افتح الشاشة", "Open the screen")}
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
    }, lang);
    const status = statusAr(card.element?.status, lang);
    return (
      <p className="rounded-xl bg-surface px-3 py-2 text-xs leading-5 text-muted-foreground">
{bm(lang, "الحديث عن:", "Talking about:")} <span dir="auto" className="text-foreground">{label}</span>
        {status ? ` — ${status}` : ""}
      </p>
    );
  }

  // Unknown card kinds render nothing rather than dumping raw payloads.
  return null;
}
