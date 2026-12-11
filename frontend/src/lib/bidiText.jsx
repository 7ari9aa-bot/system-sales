import React from "react";

// Latin/number runs inside Arabic notification copy reorder under bidi:
// phone prefixes land at the wrong end, "Main" jumps, "(الحد الأدنى: 2)"
// and "3:00 ص" flip. Isolate each run LTR so it reads as written,
// wherever it sits. Arabic words themselves stay in the RTL flow.
const LTR_RUN = /(\+?\d[\d\s-]{6,}\d|[A-Za-z][A-Za-z0-9._-]*|\d+[:.,/%-]\d[\d.,:%/-]*|(?<!#)\d{2,})/g;

export function BidiText({ text }) {
  const value = String(text ?? "");
  const parts = value.split(LTR_RUN);
  if (parts.length === 1) return value;
  return parts.map((part, i) =>
    i % 2 === 1
      ? <bdi key={i} dir="ltr" className="tabular-nums">{part}</bdi>
      : part);
}
