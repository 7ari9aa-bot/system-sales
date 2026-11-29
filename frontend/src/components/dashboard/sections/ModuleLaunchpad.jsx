import React from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Boxes, ChevronLeft } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { shellModuleCards, useAppShell } from "@/lib/appShell";

/**
 * What this shop actually contains, on its front door.
 *
 * The dashboard used to be one fixed page for every account, so a shop that never bought
 * purchasing still had to be told "no" from the menu alone. This strip answers with the
 * modules the sector returned: their names, how many screens each has, and the first screen
 * to open. Nothing here is written by hand, so it cannot drift from the menu.
 *
 * It draws nothing at all until the shell answers, and nothing when the sector has no
 * modules: an empty heading is worse than no heading.
 */
export default function ModuleLaunchpad() {
  const { lang } = useI18n();
  const { shell } = useAppShell();
  const cards = shellModuleCards(shell, lang);

  if (cards.length === 0) return null;

  const heading = lang === "en" ? "What this store runs" : "اللي شغّال في متجرك";
  const countLabel = (count) =>
    lang === "en" ? `${count} screens` : `${count} شاشة`;

  return (
    <section aria-label={heading} className="rounded-2xl border border-border bg-surface p-4">
      <div className="mb-3 flex items-center gap-2">
        <Boxes className="h-4 w-4 text-muted-foreground" />
        <h2 className="text-sm font-semibold text-foreground">{heading}</h2>
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-4">
        {cards.map((card) => (
          <Link
            key={card.key}
            to={card.to}
            className="group flex flex-col justify-between gap-2 rounded-xl border border-border bg-background px-3 py-2.5 transition hover:border-primary/40 hover:bg-surface"
          >
            <span className="flex items-start justify-between gap-1">
              <span className="text-sm font-medium text-foreground">{card.title}</span>
              <ChevronLeft className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground transition group-hover:text-primary rtl:rotate-180" />
            </span>
            <span className="text-[11px] text-muted-foreground">{countLabel(card.screens)}</span>
          </Link>
        ))}
      </div>
    </section>
  );
}
