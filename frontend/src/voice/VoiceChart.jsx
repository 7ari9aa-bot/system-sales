/** The newest assistant turn's chart, floating as glass over the call scene —
 *  the same stored blocks the chat transcript renders (voice+chat one
 *  system), one chart at a time while the headline is spoken. Lazy-loaded
 *  from VoiceScreen: chart code stays out of the initial bundle. While a
 *  visual deck is open the deck owns the middle, so the chart waits; it is
 *  still in the transcript when the call ends. */
import React from "react";
import ChartBlocks from "@/components/salesAssistant/ChartBlocks";
import { chartBlocksOf } from "@/components/salesAssistant/chartBlock";

export default function VoiceChart({ transcript, deckOpen }) {
  const line = [...(Array.isArray(transcript) ? transcript : [])]
    .reverse()
    .find((l) => l?.role === "assistant" && chartBlocksOf(l.blocks).length > 0);
  const charts = deckOpen ? [] : chartBlocksOf(line?.blocks).slice(0, 1);
  if (charts.length === 0) return null;
  return (
    <div
      data-testid="voice-screen-chart"
      className="voice-card-in pointer-events-auto mt-auto max-h-[45dvh] w-full max-w-md overflow-y-auto"
    >
      <ChartBlocks blocks={charts} variant="voice" />
    </div>
  );
}
