import React, { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { formatCurrency } from "@/lib/regional";
import { ENTRY_LABEL_KEYS, balanceWords, toCents } from "@/lib/customerAccount";
import { createIntentKeys } from "@/lib/intentKeys";

/**
 * عكس قيد واحد في كشف حساب العميل — the reversal the ledger always
 * supported (`POST /customer-accounts/entries/{id}/reverse`, pos:override)
 * with no button anywhere: a mistaken payment/deposit/adjustment could
 * only be papered over with a second manual adjustment.
 *
 * Self-contained on purpose (button + confirm dialog): the statement that
 * renders it only passes the entry, the customer's name and the current
 * balance, so the surface can move (page → profile panel) without this
 * logic moving with it. The server is the judge — it refuses reversing a
 * reversal and reversing twice; the caller hides the button for entries
 * already reversed or of type reversal, and this stays honest if the
 * statement was stale.
 *
 * Money rule, same as every posting on the account screen: the confirm
 * names the customer, the amount and the resulting balance, and a reason
 * is required before anything is sent.
 */
export default function CustomerEntryReverse({ entry, customerName, balanceCents, onDone }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const intentKeysRef = useRef(null);
  if (!intentKeysRef.current) intentKeysRef.current = createIntentKeys("entry-reverse");
  const [error, setError] = useState(null);

  const amountCents = toCents(entry.amount) ?? 0;
  const entryLabel = ENTRY_LABEL_KEYS[entry.entry_type]
    ? t(ENTRY_LABEL_KEYS[entry.entry_type])
    : entry.entry_type;

  function balancePhrase(cents) {
    const words = balanceWords(cents);
    if (words.kind === "settled") return t("customerAccount.phrase.settled");
    return t(`customerAccount.phrase.${words.kind}`, {
      amount: formatCurrency(words.cents / 100),
    });
  }

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape" && !busy) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, busy]);

  async function confirm() {
    // Synchronous ref guard: two submits in one tick both see busy=false.
    if (busyRef.current) return;
    if (!reason.trim()) {
      setError(t("customerAccount.reverse.reasonRequired"));
      return;
    }
    busyRef.current = true;
    setBusy(true);
    setError(null);
    const slot = `reverse:${entry.id}`;
    const body = { reason: reason.trim() };
    try {
      await api(`/customer-accounts/entries/${entry.id}/reverse`, {
        method: "POST",
        body,
        headers: { "Idempotency-Key": intentKeysRef.current.take(slot, body) },
      });
      intentKeysRef.current.done(slot);
      setOpen(false);
      setReason("");
      onDone?.();
    } catch (err) {
      setError(err?.message || t("customerAccount.reverse.failed"));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setError(null);
          setOpen(true);
        }}
        className="mt-1 inline-flex min-h-8 items-center rounded-lg border border-border px-2.5 text-[12px] font-semibold text-muted-foreground hover:bg-surface hover:text-foreground"
      >
        {t("customerAccount.reverse.button")}
      </button>
      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div
            className="absolute inset-0 bg-black/50 "
            onClick={() => !busy && setOpen(false)}
          />
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="customer-entry-reverse-title"
            className="relative w-full max-w-md space-y-4 rounded-xl border border-border bg-card p-6 text-foreground shadow-2xl"
          >
            <h3 id="customer-entry-reverse-title" className="font-display text-[16px] font-bold">
              {t("customerAccount.reverse.title", { name: customerName })}
            </h3>
            <p className="text-[14px] leading-relaxed">
              {t("customerAccount.reverse.body", {
                amount: formatCurrency(Math.abs(amountCents) / 100),
                entry: entryLabel,
                name: customerName,
                after: balancePhrase(balanceCents - amountCents),
              })}
            </p>
            <label className="block">
              <span className="text-[14px] font-medium text-muted-foreground">
                {t("customerAccount.reverse.reasonLabel")}
              </span>
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={t("customerAccount.reverse.reasonPlaceholder")}
                maxLength={500}
                className="mt-1 h-10 w-full rounded-xl border border-border bg-card px-3 text-[14px] outline-none focus:ring-2 focus:ring-primary/40"
              />
            </label>
            {error && (
              <div
                role="alert"
                className="rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-[14px] text-destructive"
              >
                {error}
              </div>
            )}
            <div className="flex justify-end gap-3">
              <button
                type="button"
                disabled={busy}
                onClick={() => setOpen(false)}
                className="h-9 rounded-xl border border-border px-4 text-[14px] font-medium hover:bg-surface disabled:opacity-60"
              >
                {t("customerAccount.confirm.cancel")}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={confirm}
                className="inline-flex h-9 items-center gap-2 rounded-xl bg-primary px-4 text-[14px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                {busy && <Loader2 className="h-4 w-4 motion-safe:animate-spin" />}
                {busy ? t("customerAccount.reverse.busy") : t("customerAccount.reverse.confirm")}
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}
