/**
 * Field — one labelled control: label, control, hint, error. The shape every
 * settings form uses, so a label never sits at a different size or a hint in
 * a different colour from one page to the next.
 */
import React from "react";
import { cn } from "@/lib/utils";

export default function Field({ label, hint, error, required, htmlFor, children, className }) {
  return (
    <div className={cn("min-w-0", className)}>
      {label && (
        <label
          htmlFor={htmlFor}
          className="block text-[13px] font-medium leading-5 text-[var(--st-text)]"
        >
          {label}
          {required && <span className="text-[var(--st-danger)]"> *</span>}
        </label>
      )}
      <div className={label ? "mt-1.5" : ""}>{children}</div>
      {hint && !error && (
        <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--st-text-muted)]">{hint}</p>
      )}
      {error && (
        <p role="alert" className="mt-1.5 text-[12px] leading-relaxed text-[var(--st-danger)]">
          {error}
        </p>
      )}
    </div>
  );
}
