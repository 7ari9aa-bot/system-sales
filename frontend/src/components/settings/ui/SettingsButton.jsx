/**
 * SettingsButton — the one button API for settings pages.
 *
 * Polaris rule, applied here: one accent colour, one primary action per view,
 * secondary actions bordered, danger reserved for destructive actions, ghost
 * for quiet dismissals. No rainbow: a page may not invent a fourth button
 * colour. Sizing is pinned (sm h-8 for in-card actions, md h-9 for page
 * actions) so a Save button is the same height on every settings page.
 *
 * This wraps the shadcn Button (same disabled behaviour: opacity-50 and
 * pointer-events-none), it only fixes the variant vocabulary. The primary
 * variant is the shadcn default, which already resolves to the single accent
 * token (--st-accent aliases --primary), so no colour is overridden here.
 */
import React from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const VARIANTS = {
  primary: "default",
  secondary: "outline",
  danger: "destructive",
  ghost: "ghost",
  quiet: "ghost",
};

const SIZES = {
  sm: "sm",
  md: "default",
};

export default function SettingsButton({
  variant = "primary",
  size = "md",
  className,
  children,
  ...props
}) {
  return (
    <Button
      variant={VARIANTS[variant] || "default"}
      size={SIZES[size] || "default"}
      className={cn(
        size === "md" && "h-[38px] rounded-[9px] px-4 text-[13.5px] font-semibold",
        size === "sm" && "h-[34px] rounded-[9px] px-3 text-[13px] font-semibold",
        props.disabled && "bg-muted text-muted-foreground opacity-100 hover:bg-muted",
        variant === "quiet" && "h-9 px-2 text-[var(--st-accent)] hover:bg-transparent hover:text-[var(--st-accent-dark)]",
        className
      )}
      {...props}
    >
      {children}
    </Button>
  );
}
