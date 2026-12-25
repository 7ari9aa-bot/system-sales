import React, { useState } from "react";
import { ConfirmDialog } from "@/components/inbox/ConfirmDialog";

// Extracted from ChannelChat.jsx (maintainer ratchet): FIHRIST's own
// close/reopen action, shared by the channel headers. ChannelChat
// re-exports it so existing imports keep working.

/**
 * Close (resolve) this conversation, or reopen it. FIHRIST's own action, so
 * it sits with assignment/notes — never inside a platform's own header.
 * Closing asks first: it stops staff replies on the thread until reopened.
 * Nothing is sent to the customer either way.
 */
export function CloseConversationButton({ conversation, lang = "ar", busy = false, onToggle }) {
  const closed = conversation?.backendStatus === "closed";
  const isAr = lang === "ar";
  const [confirming, setConfirming] = useState(false);
  return (
    <>
    <ConfirmDialog
      open={confirming}
      lang={lang}
      question={isAr
        ? "إغلاق المحادثة دي باعتبارها منتهية؟ مش هتقدر تبعت عليها لحد ما تعيد فتحها، ومش هيتبعت أي حاجة للعميل."
        : "Close this conversation as resolved? You will not be able to reply on it until you reopen it, and nothing is sent to the customer."}
      onCancel={() => setConfirming(false)}
      onConfirm={() => { setConfirming(false); void onToggle?.(conversation); }}
    />
    <button
      type="button"
      data-testid="conversation-close-toggle"
      data-action={closed ? "reopen" : "close"}
      disabled={busy}
      title={
        closed
          ? isAr
            ? "إعادة فتح المحادثة للرد عليها من جديد"
            : "Reopen this conversation to reply on it again"
          : isAr
            ? "إغلاق المحادثة باعتبارها منتهية — مش هيتبعت حاجة للعميل"
            : "Close this conversation as resolved — nothing is sent to the customer"
      }
      onClick={() => {
        if (!closed) { setConfirming(true); return; }
        void onToggle?.(conversation);
      }}
      className="flex shrink-0 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition-colors hover:bg-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {closed ? (isAr ? "إعادة فتح المحادثة" : "Reopen conversation") : isAr ? "إغلاق المحادثة" : "Close conversation"}
    </button>
    </>
  );
}
