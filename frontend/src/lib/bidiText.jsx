import React from "react";

// Phone-like runs inside Arabic notification copy reorder under bidi
// (the +20 prefix lands at the wrong end and digit groups flip).
// Isolate each run LTR so the number reads as dialled, wherever it sits.
const PHONE_RUN = /(\+?\d[\d\s-]{6,}\d)/g;

export function BidiText({ text }) {
  const value = String(text ?? "");
  const parts = value.split(PHONE_RUN);
  if (parts.length === 1) return value;
  return parts.map((part, i) =>
    i % 2 === 1
      ? <bdi key={i} dir="ltr" className="tabular-nums">{part}</bdi>
      : part);
}
