import React from "react";
import { cn } from "@/lib/utils";
import { secondary } from "./OrdersQueue";

/** Small order-detail pieces, extracted so Orders.jsx stays under its ratchet. */

export function ErrorText({ error }) {
  if (!error) return null;
  if (typeof error === "string") return <span>{error}</span>;
  return (
    <span>
      <span className="block">{error.headline}</span>
      {error.detail && (
        <span className="block text-[12px] leading-[18px] opacity-80" dir="ltr">
          {error.detail}
        </span>
      )}
    </span>
  );
}

export function MoneyRow({ label: text, hint, value, strong = false, text: isText = false }) {
  return (
    <div className="flex items-baseline gap-3 border-b border-border py-2.5 last:border-b-0">
      <span className="min-w-0">
        <span className="block text-[14px] leading-[22px] text-muted-foreground">{text}</span>
        {hint && <span className={cn(secondary, "block")}>{hint}</span>}
      </span>
      <span
        className={cn(
          "ms-auto shrink-0 text-end text-[14px] leading-[22px]",
          strong ? "font-bold" : "font-semibold",
          !isText && "tabular-nums",
        )}
      >
        <bdi>{value}</bdi>
      </span>
    </div>
  );
}

export function SectionError({ isAr, onRetry }) {
  return (
    <p
      role="alert"
      className="mt-2 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-destructive/40 bg-destructive/5 px-4 py-3 text-[14px] leading-[22px] text-destructive"
    >
      <span>
        {isAr
          ? "تعذر تحميل هذا الجزء — بقية الطلب ظاهرة كما هي."
          : "This section could not load — the rest of the order is shown as-is."}
      </span>
      <button type="button" onClick={onRetry} className="shrink-0 font-semibold underline">
        {isAr ? "إعادة المحاولة" : "Retry"}
      </button>
    </p>
  );
}
