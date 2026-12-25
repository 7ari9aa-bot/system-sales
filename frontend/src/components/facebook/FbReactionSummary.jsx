import React, { useRef, useState } from "react";
import { FB } from "@/components/facebook/fbTheme";
import { FbReactionBadge } from "@/components/facebook/fbIcons";
import { REACTION_LABEL, fetchReactionBreakdown, topReactions } from "@/lib/facebookApi";

/**
 * The seven reactions Facebook shows in the hover strip, in Facebook's order.
 * The API library counts six of them (REACTION_KINDS); Care is the seventh face
 * Facebook draws, and Meta gives a Page no Care count, so it shows no number
 * rather than a made-up zero.
 */
export const REACTION_STRIP_KINDS = ["LIKE", "LOVE", "CARE", "HAHA", "WOW", "SAD", "ANGRY"];
export const REACTION_STRIP_LABEL = {
  ...REACTION_LABEL,
  CARE: { ar: "أدعمه", en: "Care" },
};

const stripBadge = (kind, size) =>
  kind === "CARE" ? (
    <span aria-hidden="true" data-kind="CARE" className="grid place-items-center rounded-full text-white ring-2 ring-white" style={{ width: size, height: size, background: "var(--fb-reaction)", fontSize: size * 0.62, lineHeight: 1 }}>🥰</span>
  ) : (
    <FbReactionBadge kind={kind} size={size} />
  );

/**
 * The strip that rises over the Like button on hover, as on Facebook: all seven
 * faces with the count each one has. A Page can send only a Like through the
 * API, so Like is the one working button; the rest are plain count displays, not buttons at all.
 */
export function FbReactionStrip({ kinds, lang = "ar", liked = false, busy = false, onLike }) {
  const ar = lang === "ar";
  return (
    <span data-testid="fb-reaction-strip" role="group" aria-label={ar ? "التفاعلات" : "Reactions"} className="fb-pop flex items-end gap-1 rounded-full bg-white px-2 py-1.5 shadow-[0_12px_28px_rgba(0,0,0,0.2),0_2px_4px_rgba(0,0,0,0.1)]">
      {REACTION_STRIP_KINDS.map((kind, i) => {
        const label = REACTION_STRIP_LABEL[kind][ar ? "ar" : "en"];
        const count = kinds && kind in kinds ? Number(kinds[kind]) || 0 : null;
        const writable = kind === "LIKE";
        const Tag = writable ? "button" : "span";
        return (
          <Tag
            key={kind}
            {...(writable ? { type: "button", disabled: busy, "aria-pressed": liked, onClick: onLike } : {})}
            data-testid={`fb-reaction-${kind.toLowerCase()}`}
            aria-label={count == null ? label : `${label}: ${count}`}
            title={writable ? label : (ar ? `${label} — عدد فقط؛ فيسبوك يسمح للصفحة بإرسال «أعجبني» فقط` : `${label} — count only; Facebook lets a Page send only a Like`)}
            className={`fb-reaction-item flex flex-col items-center gap-0.5 rounded-full ${writable ? "cursor-pointer" : "opacity-70"}`}
            style={{ "--fb-i": i }}
          >
            {stripBadge(kind, 36)}
            <span aria-hidden="true" className="min-h-[14px] text-[11px] font-semibold leading-none" style={{ color: FB.text2 }}>{count == null ? "" : count}</span>
          </Tag>
        );
      })}
    </span>
  );
}

/**
 * The reactions beside a post: the most used kinds as small overlapping badges and the total, as on
 * Facebook. Hovering or focusing it opens the count of each kind. The breakdown is read from Meta
 * once, on first use, never while the feed loads. A Page can read every kind but send only a like.
 *
 * `kinds` and `open` can be given (they are what the box shows), otherwise it loads and tracks them.
 */
export default function FbReactionSummary({ objectId, total, lang = "ar", kinds: given, open: openGiven }) {
  const ar = lang === "ar";
  const [loaded, setLoaded] = useState(null);
  const [openState, setOpen] = useState(false);
  const asked = useRef(false);
  const kinds = given || loaded;
  const open = openGiven ?? openState;
  if (!(total > 0)) return null;

  const show = () => {
    setOpen(true);
    if (asked.current || given || !objectId) return;
    asked.current = true;
    fetchReactionBreakdown(objectId).then((r) => setLoaded(r.kinds)).catch(() => { asked.current = false; });
  };
  const badges = kinds ? topReactions(kinds) : [{ kind: "LIKE", count: total }];
  const present = kinds ? REACTION_STRIP_KINDS.filter((k) => (kinds[k] || 0) > 0) : [];

  return (
    <span className="relative inline-flex" onMouseEnter={show} onMouseLeave={() => setOpen(false)}>
      <button type="button" aria-haspopup="true" aria-expanded={open} onFocus={show} onBlur={() => setOpen(false)} className="fb-press inline-flex items-center gap-1.5 rounded-sm hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--fb-link)]">
        <span className="flex -space-x-1 rtl:space-x-reverse">{badges.map((b) => stripBadge(b.kind, 18))}</span>
        <span>{total}</span>
      </button>
      {open && (
        <span role="tooltip" className="fb-pop absolute start-0 top-full z-20 mt-1 min-w-[130px] rounded-lg bg-[#242526] px-3 py-2 text-[13px] text-white shadow-lg" style={{ fontFamily: FB.font }}>
          {kinds ? (
            present.length ? present.map((k) => (
              <span key={k} className="flex items-center justify-between gap-4 py-0.5">
                <span className="flex items-center gap-1.5">{stripBadge(k, 14)}{REACTION_STRIP_LABEL[k][ar ? "ar" : "en"]}</span>
                <span>{kinds[k]}</span>
              </span>
            )) : <span>{total}</span>
          ) : (
            <span role="status" aria-label={ar ? "جارٍ تحميل التفاعلات" : "Loading reactions"} className="block space-y-1.5 py-0.5">
              <span aria-hidden="true" className="fb-skeleton block h-3 w-24" />
              <span aria-hidden="true" className="fb-skeleton block h-3 w-20" />
              <span aria-hidden="true" className="fb-skeleton block h-3 w-16" />
            </span>
          )}
        </span>
      )}
    </span>
  );
}
