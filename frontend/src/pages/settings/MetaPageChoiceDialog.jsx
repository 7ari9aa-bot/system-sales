import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { DsButton, Notice } from "@/components/ds";
import "@/components/ds/ds.css";

/**
 * The owner ticked several Pages in Meta's dialog, but a channel holds one. Nothing is stored yet:
 * this asks which. No Page is pre-selected, so the first one is never taken without a choice.
 * Only each Page's id and name reach the browser; the tokens stay on the server.
 */
export default function MetaPageChoiceDialog({ choice, busy = false, error = "", onChoose, onCancel }) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const [selected, setSelected] = React.useState("");
  const pages = choice?.pages ?? [];
  const channelName = choice?.provider === "instagram" ? "Instagram" : choice?.provider === "messenger" ? "Messenger" : "Facebook";
  const title = t("channels.metaPage.title", { channel: channelName });

  // Escape is the safe exit, same as Cancel — but never mid-connect,
  // when the choice may already be on its way to the server.
  React.useEffect(() => {
    if (busy) return undefined;
    const onKey = (event) => { if (event.key === "Escape") onCancel?.(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);

  function submit(event) {
    event.preventDefault();
    if (selected && !busy) onChoose(selected);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--ds-overlay)] p-4" data-testid="meta-page-choice">
      <form
        role="dialog"
        aria-modal="true"
        aria-label={title}
        aria-describedby="meta-page-choice-desc"
        onSubmit={submit}
        className="w-full max-w-md rounded-xl border border-[var(--ds-line)] bg-[var(--ds-surface)] p-4 shadow-xl sm:p-5"
        dir={isAr ? "rtl" : "ltr"}
      >
        <h2 className="text-[15px] font-semibold leading-relaxed text-[var(--ds-ink)]">{title}</h2>
        <p id="meta-page-choice-desc" className="mt-1 text-[13px] leading-relaxed text-[var(--ds-ink-muted)]">
          {t("channels.metaPage.desc")}
        </p>

        <fieldset className="mt-4 space-y-2" disabled={busy}>
          <legend className="sr-only">{title}</legend>
          {pages.map((page) => (
            <label
              key={page.id}
              className={`flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border px-3 py-2 text-sm transition-colors focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[var(--ds-action)] ${
                selected === page.id
                  ? "border-[var(--ds-action)] bg-[var(--ds-action-soft)]"
                  : "border-[var(--ds-line-strong)] hover:bg-[var(--ds-surface-subtle)]"
              }`}
            >
              <input
                type="radio"
                name="meta-page"
                value={page.id}
                checked={selected === page.id}
                onChange={() => setSelected(page.id)}
              />
              <span className="min-w-0 break-words font-medium text-[var(--ds-ink)]"><bdi>{page.name}</bdi></span>
            </label>
          ))}
        </fieldset>

        {error ? (
          <div className="mt-3"><Notice tone="danger">{error}</Notice></div>
        ) : null}

        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <DsButton type="button" variant="secondary" onClick={onCancel} disabled={busy}>
            {t("ls.cancel")}
          </DsButton>
          <DsButton type="submit" variant="primary" loading={busy} disabled={!selected || busy}>
            {busy ? t("channels.metaPage.connecting") : t("channels.metaPage.connect")}
          </DsButton>
        </div>
      </form>
    </div>
  );
}
