/** Advanced (developer): the diagnostics that used to sit on the client chat.
 *
 *  Response speed ("سرعة الردود") is a developer diagnostic, not an owner
 *  setting — it moved here from the /sales-assistant top bar instead of being
 *  deleted, because support still reads it. Nothing in this section is a client
 *  setting: model, latency, streaming and VAD numbers live in server config,
 *  never in the UI.
 */

import React from "react";
import { ChevronDown } from "lucide-react";
import { useT } from "@/lib/i18n";
import TimingPanel from "@/components/salesAssistant/TimingPanel";

export default function AdvancedSection() {
  const t = useT();
  const [open, setOpen] = React.useState(false);
  return (
    <section id="agent-advanced" data-testid="agent-advanced" className="rs-section-rail scroll-mt-24">
      <div className="rs-section-rail-head">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="rs-fold-toggle"
        >
          <span className="rs-section-rail-title">{t("agentSettings.sections.advanced")}</span>
          <ChevronDown className={`rs-fold-chevron${open ? " rs-fold-chevron-open" : ""}`} />
        </button>
        <p className="rs-section-rail-desc">{t("agentSettings.advanced.desc")}</p>
      </div>
      {open ? (
        <div className="rs-section-card px-4 py-4">
          <p className="mb-3 text-[12.5px] leading-6 text-muted-foreground">
            {t("agentSettings.advanced.timingNote")}
          </p>
          <div className="max-h-[480px] overflow-hidden rounded-xl border border-border">
            <TimingPanel />
          </div>
        </div>
      ) : (
        <div className="rs-section-card">
          <button type="button" aria-expanded={false} onClick={() => setOpen(true)} className="rs-fold-closed-row">
            <span>{t("agentSettings.sections.advanced")}</span>
            <span className="rs-fold-closed-hint">مطوي — اضغط للإظهار</span>
            <ChevronDown aria-hidden="true" className="rs-fold-chevron" />
          </button>
        </div>
      )}
    </section>
  );
}
