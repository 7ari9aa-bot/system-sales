import React from "react";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/**
 * The voice orb's reserved home inside the left sidebar (HAMED
 * 2026-12-24: docked fully inside the sidebar bottom, never floating
 * over page content). The sidebar owns this slot in its layout, so
 * the nav simply ends above it — nothing is covered at any scroll
 * position, in either sidebar width. FloatingVoiceCall portals the
 * circle into the mount point; the label stays even while the circle
 * is dismissed, so the slot never reads as a void.
 */
export default function VoiceOrbDock({ collapsed = false, className = "" }) {
  const t = useT();
  return (
    <div
      data-testid="voice-orb-dock"
      dir="ltr"
      className={cn(
        "flex shrink-0 items-center gap-3 border-t border-sidebar-border px-3 py-2.5",
        collapsed && "lg:justify-center lg:px-2",
        className,
      )}
    >
      <div data-voice-orb-mount className="relative h-11 w-11 shrink-0" />
      <div className={cn("min-w-0", collapsed && "lg:hidden")}>
        <p className="truncate text-[13px] font-semibold leading-5 text-foreground">
          {t("voice.floating.dockLabel", "المساعد الصوتي")}
        </p>
        <p className="truncate text-[11.5px] leading-4 text-muted-foreground">
          {t("voice.floating.dockHint", "اضغط الدائرة واتكلم")}
        </p>
      </div>
    </div>
  );
}
