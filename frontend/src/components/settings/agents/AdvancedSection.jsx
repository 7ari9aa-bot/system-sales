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
    <section id="agent-advanced" data-testid="agent-advanced" className="scroll-mt-24 rounded-xl border border-border bg-card shadow-sm">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-4 py-3.5 text-start sm:px-5"
      >
        <span>
          <span className="block text-[15px] font-semibold">{t("agentSettings.sections.advanced")}</span>
          <span className="mt-0.5 block text-[12.5px] text-muted-foreground">
            {t("agentSettings.advanced.desc")}
          </span>
        </span>
        <ChevronDown className={`h-4 w-4 shrink-0 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open ? (
        <div className="border-t border-border px-4 py-4 sm:px-5">
          <p className="mb-3 text-[12.5px] leading-6 text-muted-foreground">
            {t("agentSettings.advanced.timingNote")}
          </p>
          <div className="max-h-[480px] overflow-hidden rounded-xl border border-border">
            <TimingPanel />
          </div>
        </div>
      ) : null}
    </section>
  );
}
