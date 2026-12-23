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
    <section id="agent-advanced" data-testid="agent-advanced" data-open={open} className="rs-folded-section">
      <div className="rs-section-card">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="rs-fold-header min-h-11 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-focus)]"
        >
          <span className="rs-fold-title">{t("agentSettings.sections.advanced")}</span>
          <span className="rs-fold-desc">{t("agentSettings.advanced.desc")}</span>
          <ChevronDown aria-hidden="true" className={`rs-fold-chevron${open ? " rs-fold-chevron-open" : ""}`} />
        </button>
        {open ? (
          <div className="rs-folded-body rs-card-pad">
            <p className="mb-3 text-[12.5px] leading-6 text-muted-foreground">
              {t("agentSettings.advanced.timingNote")}
            </p>
            <div className="max-h-[480px] overflow-hidden rounded-[var(--ds-radius-lg)] border border-[var(--ds-line)]">
              <TimingPanel />
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
