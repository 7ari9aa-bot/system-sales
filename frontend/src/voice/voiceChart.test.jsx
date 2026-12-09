// @vitest-environment jsdom
/** Voice+chat one system: the chart block on a voice turn floats over the
 *  call screen while the headline is spoken, from the same stored blocks
 *  the chat transcript renders. */
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { I18nProvider } from "@/lib/i18n";
import VoiceScreen from "./VoiceScreen";
import { parseTranscriptFrame } from "./browserCall";
import { appendLiveLine } from "./inactivity";

afterEach(cleanup);

const chartBlock = {
  type: "chart",
  chart_type: "donut",
  title: "المبيعات حسب القناة",
  unit: "currency",
  points: [
    { label: "المحل", value: 300 },
    { label: "واتساب", value: 150 },
  ],
};

describe("transcript frame blocks", () => {
  it("final frame carries blocks; partial never does", () => {
    const final = parseTranscriptFrame(
      JSON.stringify({
        type: "transcript", role: "assistant", status: "final",
        text: "المحل هو أكبر قناة.", blocks: [chartBlock, "junk", null],
      }),
    );
    expect(final.blocks).toEqual([chartBlock]);
    const partial = parseTranscriptFrame(
      JSON.stringify({
        type: "transcript", role: "assistant", status: "partial",
        text: "المحل…", blocks: [chartBlock],
      }),
    );
    expect(partial.blocks).toBeUndefined();
  });

  it("appendLiveLine keeps the blocks on the line", () => {
    const lines = appendLiveLine([], { role: "assistant", text: "تمام", blocks: [chartBlock] });
    expect(lines[0].blocks).toEqual([chartBlock]);
  });
});

describe("voice screen chart", () => {
  it("floats the newest assistant chart over the live call", async () => {
    render(
      <I18nProvider forceLang="ar">
        <VoiceScreen
          open
          state="live"
          transcript={[
            { role: "user", text: "القنوات عاملة إيه؟" },
            { role: "assistant", text: "المحل هو أكبر قناة بيع.", blocks: [chartBlock] },
          ]}
        />
      </I18nProvider>,
    );
    expect(await screen.findByTestId("voice-screen-chart")).toBeTruthy();
    expect(await screen.findByText("المبيعات حسب القناة")).toBeTruthy();
    expect(screen.getByText("67%")).toBeTruthy();
    // Orb screen furniture is untouched.
    expect(screen.getByTestId("voice-screen-state")).toBeTruthy();
    expect(screen.getByTestId("voice-screen-close")).toBeTruthy();
  });

  it("no chart blocks, no floating card", () => {
    render(
      <I18nProvider forceLang="ar">
        <VoiceScreen
          open
          state="live"
          transcript={[{ role: "assistant", text: "أهلاً بيك." }]}
        />
      </I18nProvider>,
    );
    expect(screen.queryByTestId("voice-screen-chart")).toBeNull();
  });
});
