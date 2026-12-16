import React from "react";
import { SettingsButton } from "@/components/settings/ui";

/**
 * HAMED (2026-12-16): the channels page stays uncluttered — one simple
 * connect button. Clicking it opens this FIHRIST screen with the two
 * WhatsApp options explained in formal Arabic; the choice routes to the
 * correct Meta linking path (coexistence vs standard Cloud API).
 */
export default function WhatsAppMethodDialog({ t, isAr, onChoose, onCancel }) {
  React.useEffect(() => {
    const onKey = (event) => {
      if (event.key === "Escape") onCancel();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onCancel]);
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={t("channels.whatsapp.method")}
      data-testid="whatsapp-method-dialog"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <div
        className="w-full max-w-lg rounded-2xl bg-[var(--st-surface)] p-6 shadow-xl"
        style={{ direction: isAr ? "rtl" : "ltr" }}
      >
        <h2 className="text-[16px] font-semibold">{t("channels.whatsapp.method")}</h2>
        <p className="mt-1 text-[13px] leading-6 text-muted-foreground">
          {t("channels.whatsapp.chooseHint")}
        </p>
        <div className="mt-4 grid gap-3">
          <button
            type="button"
            autoFocus
            data-testid="whatsapp-choice-coexistence"
            className="rounded-xl border border-border p-4 text-start hover:border-primary"
            onClick={() => onChoose("coexistence")}
          >
            <span className="block text-[14px] font-semibold">
              {t("channels.whatsapp.methodCoexistence")}
            </span>
            <span className="mt-1 block text-[12.5px] leading-6 text-muted-foreground">
              {t("channels.whatsapp.coexistence")}
            </span>
          </button>
          <button
            type="button"
            data-testid="whatsapp-choice-cloud"
            className="rounded-xl border border-border p-4 text-start hover:border-primary"
            onClick={() => onChoose("cloud_api")}
          >
            <span className="block text-[14px] font-semibold">
              {t("channels.whatsapp.methodCloudApi")}
            </span>
            <span className="mt-1 block text-[12.5px] leading-6 text-muted-foreground">
              {t("channels.whatsapp.cloudApi")}
            </span>
          </button>
        </div>
        <div className="mt-4 flex justify-end">
          <SettingsButton type="button" variant="secondary" size="sm" onClick={onCancel}>
            {t("ls.cancel")}
          </SettingsButton>
        </div>
      </div>
    </div>
  );
}
