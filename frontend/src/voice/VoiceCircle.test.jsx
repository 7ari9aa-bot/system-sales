/** The shared voice circle: the same orb as the full-screen call, small.
 *
 *  HAMED's spec: the floating mark is a CIRCLE — the big circle from the middle
 *  of the full-screen voice page, but small — and it reacts to speech. The orb
 *  component is shared with the full-screen stage (which falls back to it when
 *  WebGL is unavailable), so the two stay visually identical.
 */
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

import VoiceCircle from "./VoiceCircle";

describe("VoiceCircle — the shared floating circle", () => {
  it("renders the orb as a circle, not a bar", () => {
    const out = renderToStaticMarkup(<VoiceCircle state="idle" />);
    expect(out).toContain('data-testid="voice-circle"');
    expect(out).toContain('data-testid="voice-orb"');
    expect(out).toMatch(/rounded-full/);
  });

  it("carries the call state so the orb can react to it", () => {
    expect(renderToStaticMarkup(<VoiceCircle state="live" />)).toContain('data-state="live"');
    expect(renderToStaticMarkup(<VoiceCircle state="idle" />)).toContain('data-state="idle"');
  });

  it("reacts to speech through the level meter (the fallback orb pulses with it)", () => {
    const meter = { read: () => ({ mic: 0.7, assistant: 0 }) };
    const out = renderToStaticMarkup(<VoiceCircle state="live" meter={meter} />);
    // In node there is no WebGL, so the CSS fallback renders — the same
    // fallback the full-screen stage uses, driven by the same meter.
    expect(out).toContain('data-testid="voice-orb-fallback"');
  });

  it("renders the orb's reactive halo ring — the same rings the 3D scene draws (HAMED 2026-12-07)", () => {
    const out = renderToStaticMarkup(<VoiceCircle state="live" />);
    expect(out).toContain('data-testid="voice-orb-halo-ring"');
  });

  it("fills the circle with the orb itself, not a dot inside a disc (HAMED 2026-12-07)", () => {
    const out = renderToStaticMarkup(<VoiceCircle state="idle" />);
    expect(out).toContain("h-[76%]");
    expect(out).not.toContain("h-[62%]");
  });
});
