import React, { useState } from "react";
import { Shirt, ShoppingBag, Footprints, UtensilsCrossed, Pill, Store, CheckCircle2 } from "lucide-react";
import { isVerticalAvailable, verticalDescription, verticalName } from "@/lib/apps";

const ICONS = {
  shirt: Shirt,
  "shopping-bag": ShoppingBag,
  footprints: Footprints,
  utensils: UtensilsCrossed,
  pill: Pill,
  store: Store,
};

function verticalIcon(icon) {
  return ICONS[icon] || Store;
}

/** The vertical's icon as a component (shared by the cards, the picker and the switcher). */
export function VerticalIcon({ icon, className }) {
  const Icon = verticalIcon(icon);
  return <Icon className={className} aria-hidden="true" />;
}

const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

/**
 * The visual app cards (design §2 step 2, §6.2): one card per vertical —
 * big icon + name in shop language + one line what it does. NO default:
 * nothing is selected until the customer clicks it themselves, because
 * the wrong choice here is the most dangerous decision in the system.
 *
 * A "coming soon" card is a card, not a dead-end link: it cannot be
 * picked, and clicking it says so in place instead of sending the visitor
 * to a sales page that refuses them (the old waitlist loop).
 */
export default function VerticalCardGrid({ verticals, selectedId, onSelect, locale = "ar", loading = false }) {
  const [soonId, setSoonId] = useState(null);
  const soon = verticals.find((v) => v.id === soonId);

  if (loading) {
    return (
      <div className="grid grid-cols-2 gap-3" role="status" aria-busy="true" aria-label={tx(c("جارٍ تحميل التطبيقات…", "Loading apps…"), locale)}>
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="flex animate-pulse flex-col items-center gap-2 rounded-2xl border-2 border-border p-4">
            <span className="h-12 w-12 rounded-full bg-muted" />
            <span className="h-3.5 w-16 rounded bg-muted" />
            <span className="h-3 w-24 rounded bg-muted" />
          </div>
        ))}
      </div>
    );
  }

  return (
    <div>
      <div className="grid grid-cols-2 gap-3" role="group" aria-label={tx(c("اختر تطبيقك", "Choose your app"), locale)}>
        {verticals.map((vertical) => {
          const available = isVerticalAvailable(vertical);
          const selected = selectedId === vertical.id;
          return (
            <button
              key={vertical.id}
              type="button"
              onClick={() => {
                if (!available) {
                  setSoonId(vertical.id);
                  return;
                }
                setSoonId(null);
                onSelect(vertical.id);
              }}
              aria-pressed={available ? selected : undefined}
              aria-disabled={!available || undefined}
              aria-describedby={!available ? `vertical-soon-${vertical.id}` : undefined}
              className={
                "relative flex flex-col items-center gap-1.5 rounded-2xl border-2 p-4 text-center transition-colors " +
                (selected
                  ? "border-primary bg-primary/5"
                  : "border-border bg-background hover:border-muted-foreground/50")
              }
            >
              {selected && (
                <CheckCircle2 className="absolute top-2 end-2 h-4 w-4 text-primary" aria-hidden="true" />
              )}
              <span
                className="grid h-12 w-12 place-items-center rounded-full text-white"
                style={{ backgroundColor: vertical.colour_primary || "#64748b" }}
                aria-hidden="true"
              >
                <VerticalIcon icon={vertical.icon} className="h-6 w-6" />
              </span>
              <span className="text-sm font-bold leading-tight" dir="auto">{verticalName(vertical, locale)}</span>
              {/* One line that supports the choice (who this app is for), from the
                  pack data; the tagline is the fallback for an older server. */}
              <span className="text-[12px] leading-relaxed text-muted-foreground" dir="auto">{verticalDescription(vertical, locale)}</span>
              {!available && (
                <span id={`vertical-soon-${vertical.id}`} className="mt-0.5 rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">
                  {tx(c("قريباً", "Coming soon"), locale)}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {soon && (
        <p className="mt-3 rounded-xl border border-border bg-muted/50 p-3 text-[12.5px] leading-relaxed text-muted-foreground" role="status" dir="auto">
          {tx(
            c(`تطبيق ${soon.name_ar} لسه مش جاهز — مش هتقدر تختاره دلوقتي. اختر تطبيقاً متاحاً، وتقدر تضيف ${soon.name_ar} كتطبيق تاني لما يجهز.`, `The ${verticalName(soon, "en")} app isn't ready yet, so it can't be chosen now. Pick an available app — you can add this one later when it launches.`),
            locale,
          )}
        </p>
      )}
    </div>
  );
}
