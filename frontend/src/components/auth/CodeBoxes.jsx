import React, { useRef } from "react";
import { VERIFICATION_CODE_LENGTH, sanitiseCode } from "@/lib/emailVerification";

/**
 * Six-box verification code entry (UX-pass Part 1, finding 9).
 *
 * The boxes are presentation; behaviour stays one predictable field:
 * typing auto-advances, backspace on an empty box steps back and clears,
 * arrows move, and paste/autofill of the whole code (into any box)
 * distributes across all six instead of dropping digits — the failure
 * mode segmented inputs are known for. The first box carries
 * autoComplete="one-time-code" so the OS can offer the code.
 * Digits are always LTR, even on the Arabic RTL screen.
 */
export default function CodeBoxes({ value, onChange, locale = "ar", disabled = false, autoFocus = false }) {
  const refs = useRef([]);
  const digits = sanitiseCode(value || "").padEnd(VERIFICATION_CODE_LENGTH, " ").split("");
  const isAr = locale !== "en";

  const focusBox = (index) => {
    const el = refs.current[Math.max(0, Math.min(VERIFICATION_CODE_LENGTH - 1, index))];
    el?.focus();
    el?.select?.();
  };

  const commit = (next, focusIndex) => {
    onChange(sanitiseCode(next));
    if (focusIndex != null) focusBox(focusIndex);
  };

  const handleChange = (index, raw) => {
    const typed = sanitiseCode(raw);
    if (!typed) return; // deletion is handled in keydown; ignore non-digits
    const current = sanitiseCode(value || "");
    if (typed.length > 1) {
      // Autofill / fast paste landing in one box: it is the whole code
      // (or the tail from this box), never a single digit to truncate.
      const merged = index === 0 ? typed : sanitiseCode(current.slice(0, index) + typed);
      commit(merged, Math.min(merged.length, VERIFICATION_CODE_LENGTH - 1));
      return;
    }
    const at = Math.min(index, current.length);
    const next = (current.slice(0, at) + typed + current.slice(at + 1)).slice(0, VERIFICATION_CODE_LENGTH);
    commit(next, at + 1);
  };

  const handleKeyDown = (index, event) => {
    const current = sanitiseCode(value || "");
    if (event.key === "Backspace") {
      event.preventDefault();
      if (current[index]) {
        commit(current.slice(0, index) + current.slice(index + 1), index);
      } else if (index > 0) {
        commit(current.slice(0, index - 1) + current.slice(index), index - 1);
      }
    } else if (event.key === "Delete") {
      event.preventDefault();
      if (current[index]) commit(current.slice(0, index) + current.slice(index + 1), index);
    } else if (event.key === "Home") {
      event.preventDefault();
      focusBox(0);
    } else if (event.key === "End") {
      event.preventDefault();
      focusBox(Math.min(current.length, VERIFICATION_CODE_LENGTH - 1));
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      focusBox(index - 1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      focusBox(index + 1);
    }
  };

  const handlePaste = (index, event) => {
    const text = event.clipboardData?.getData("text") || "";
    const pasted = sanitiseCode(text);
    if (!pasted) return;
    event.preventDefault();
    const current = sanitiseCode(value || "");
    const merged = index === 0 ? pasted : sanitiseCode(current.slice(0, index) + pasted);
    commit(merged, Math.min(merged.length, VERIFICATION_CODE_LENGTH - 1));
  };

  return (
    <div className="flex justify-center gap-2" dir="ltr" role="group" aria-label={isAr ? "كود التأكيد" : "Verification code"}>
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(el) => { refs.current[index] = el; }}
          type="text"
          inputMode="numeric"
          pattern="[0-9]*"
          autoComplete={index === 0 ? "one-time-code" : "off"}
          aria-label={isAr ? `الرقم ${index + 1} من ${VERIFICATION_CODE_LENGTH}` : `Digit ${index + 1} of ${VERIFICATION_CODE_LENGTH}`}
          value={digit.trim()}
          disabled={disabled}
          autoFocus={autoFocus && index === 0}
          onChange={(event) => handleChange(index, event.target.value)}
          onKeyDown={(event) => handleKeyDown(index, event)}
          onPaste={(event) => handlePaste(index, event)}
          onFocus={(event) => event.target.select()}
          className="auth-input auth-code-box h-12 w-11 text-lg font-bold sm:w-12"
        />
      ))}
    </div>
  );
}
