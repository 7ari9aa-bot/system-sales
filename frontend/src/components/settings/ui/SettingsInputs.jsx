/**
 * SettingsInputs — text, select and textarea with pinned widths, for
 * hand-built settings forms. The registry renderer (SettingField) keeps its
 * own widths; these are the same widths for pages that build their own forms:
 * sm 180px (short codes/numbers), md 340px (names, strings), full (long text).
 * Disabled states come from the shadcn controls underneath.
 */
import React from "react";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { humanizeValue } from "./humanize";

const WIDTHS = {
  sm: "w-[180px]",
  md: "w-[340px]",
  full: "w-full",
};

export function SettingsTextInput({ width = "md", className, ...props }) {
  return <Input className={cn(WIDTHS[width] || WIDTHS.md, "max-w-full min-w-0", className)} {...props} />;
}

export function SettingsTextarea({ className, ...props }) {
  return <Textarea className={cn("w-full", className)} {...props} />;
}

/**
 * A select whose option labels are humanised (see humanize.js): the server
 * sends codes ("retail", "apparel"), the person reads words ("Retail",
 * "Apparel"). `options` are `{ value, label? }` — an explicit label wins,
 * otherwise the value is humanised.
 */
export function SettingsSelect({
  value,
  onValueChange,
  options = [],
  width = "md",
  placeholder,
  disabled,
  ariaLabel,
  id,
  testId,
  isAr = false,
  className,
}) {
  return (
    <Select value={value == null ? "" : String(value)} onValueChange={onValueChange}>
      <SelectTrigger
        id={id}
        className={cn(WIDTHS[width] || WIDTHS.md, "max-w-full min-w-0", className)}
        aria-label={ariaLabel}
        data-testid={testId}
        disabled={disabled}
      >
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {options.map((opt) => {
          const v = typeof opt === "string" ? opt : opt.value;
          const label =
            typeof opt === "string" ? humanizeValue(opt, isAr) : opt.label || humanizeValue(opt.value, isAr);
          return (
            <SelectItem key={v} value={String(v)}>
              {label}
            </SelectItem>
          );
        })}
      </SelectContent>
    </Select>
  );
}
