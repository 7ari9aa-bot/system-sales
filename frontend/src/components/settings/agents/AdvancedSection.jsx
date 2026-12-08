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
    <section id="agent-advanced" data-testid="agent-advanced" data-open={open} className="rs-folded-section scroll-mt-24">
      <div className="rs-section-card">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="rs-fold-header"
        >
          <span className="rs-fold-title">{t("agentSettings.sections.advanced")}</span>
          <ChevronDown aria-hidden="true" className={`rs-fold-chevron${open ? " rs-fold-chevron-open" : ""}`} />
          {!open ? <span className="rs-fold-closed-hint">{t("settings.folded.hint")}</span> : null}
          <span className="rs-fold-desc">{t("agentSettings.advanced.desc")}</span>
        </button>
        {open ? (
          <div className="px-4 py-4">
            <p className="mb-3 text-[12.5px] leading-6 text-muted-foreground">
              {t("agentSettings.advanced.timingNote")}
            </p>
            <div className="max-h-[480px] overflow-hidden rounded-xl border border-border">
              <TimingPanel />
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
