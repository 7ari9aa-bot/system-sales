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
        size === "md" && "h-9 px-4 text-[13px]",
        size === "sm" && "h-8 px-3 text-[12.5px]",
        className
      )}
      {...props}
    >
      {children}
    </Button>
  );
}
