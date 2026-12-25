import React, { useEffect, useRef, useState } from "react";

/**
 * In-app confirmation replacing window.confirm in the inbox: the native
 * dialog blocks the page, ignores the shop's language/theme, and is
 * unreachable for keyboard/screen-reader flows that expect a dialog.
 * Focus lands on Cancel (the safe choice), Escape cancels, and focus
 * returns to the opener.
 */
export function ConfirmDialog({ open, question, lang = "ar", confirmLabel, onConfirm, onCancel }) {
  const cancelRef = useRef(null);
  const openerRef = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    openerRef.current = document.activeElement;
    const frame = requestAnimationFrame(() => cancelRef.current?.focus());
    return () => {
      cancelAnimationFrame(frame);
      if (openerRef.current && document.contains(openerRef.current)) openerRef.current.focus();
    };
  }, [open ]);
  if (!open) return null;
  const isAr = lang === "ar";
  return (
    <div className="fixed inset-0 z-[90] grid place-items-center bg-black/40 p-4" onClick={onCancel}>
      <div
        role="alertdialog"
        aria-modal="true"
        aria-label={question}
        dir={isAr ? "rtl" : "ltr"}
        data-testid="inbox-confirm-dialog"
        className="w-full max-w-sm rounded-2xl bg-card p-5 text-foreground shadow-xl"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === "Escape") { event.stopPropagation(); onCancel(); }
        }}
      >
        <p className="text-[14px] leading-[22px]">{question}</p>
        <div className="mt-4 flex justify-end gap-2">
          <button
            ref={cancelRef}
            type="button"
            onClick={onCancel}
            className="rounded-lg border border-border px-3.5 py-2 text-[13px] font-semibold hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
          >
            {isAr ? "إلغاء" : "Cancel"}
          </button>
          <button
            type="button"
            data-testid="inbox-confirm-accept"
            onClick={onConfirm}
            className="rounded-lg bg-primary px-3.5 py-2 text-[13px] font-semibold text-primary-foreground hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50"
          >
            {confirmLabel || (isAr ? "تأكيد" : "Confirm")}
          </button>
        </div>
      </div>
    </div>
  );
}

/** State for one pending confirmation: [dialogProps, ask(question, action)]. */
export function useConfirm(lang) {
  const [pending, setPending] = useState(null);
  const ask = (question, action) => setPending({ question, action });
  const dialogProps = {
    open: Boolean(pending), question: pending?.question || "", lang,
    onCancel: () => setPending(null),
    onConfirm: () => { const action = pending?.action; setPending(null); action?.(); },
  };
  return [dialogProps, ask];
}
