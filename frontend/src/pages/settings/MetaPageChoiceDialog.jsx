import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { SettingsButton, SettingsNotice } from "@/components/settings/ui";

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

  function submit(event) {
    event.preventDefault();
    if (selected && !busy) onChoose(selected);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" data-testid="meta-page-choice">
      <form
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onSubmit={submit}
        className="w-full max-w-md rounded-2xl bg-[var(--st-surface)] p-5 shadow-xl"
        dir={isAr ? "rtl" : "ltr"}
      >
        <h2 className="text-[15px] font-semibold text-[var(--st-text)]">{title}</h2>
        <p className="mt-1 text-[12.5px] text-[var(--st-text-muted)]">
          {t("channels.metaPage.desc")}
        </p>

        <fieldset className="mt-3 space-y-2" disabled={busy}>
          <legend className="sr-only">{title}</legend>
          {pages.map((page) => (
            <label
              key={page.id}
              className={`flex cursor-pointer items-center gap-3 rounded-xl border px-3 py-2.5 text-[13.5px] ${
                selected === page.id
                  ? "border-[var(--st-accent)] bg-[var(--st-surface-muted)]"
                  : "border-[var(--st-border)] hover:bg-[var(--st-surface-muted)]"
              }`}
            >
              <input
                type="radio"
                name="meta-page"
                value={page.id}
                checked={selected === page.id}
                onChange={() => setSelected(page.id)}
              />
              <span className="font-medium text-[var(--st-text)]">{page.name}</span>
            </label>
          ))}
        </fieldset>

        {error ? (
          <SettingsNotice tone="error" className="mt-3">{error}</SettingsNotice>
        ) : null}

        <div className="mt-4 flex justify-end gap-2">
          <SettingsButton type="button" variant="secondary" onClick={onCancel} disabled={busy}>
            {t("ls.cancel")}
          </SettingsButton>
          <SettingsButton type="submit" variant="primary" disabled={!selected || busy}>
            {busy ? t("channels.metaPage.connecting") : t("channels.metaPage.connect")}
          </SettingsButton>
        </div>
      </form>
    </div>
  );
}
