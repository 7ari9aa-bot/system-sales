/** The floating voice circle: the same orb as the full-screen call, small.
 *
 *  HAMED's spec: the floating mark is a CIRCLE — the big circle from the middle
 *  of the full-screen voice page, but small — and it reacts to speech. The orb
 *  here is `VoiceOrb`, the same component the full-screen stage falls back to
 *  when WebGL is unavailable, with the same stage tint, so the two stay
 *  visually identical.
 *
 *  The small circle always uses the orb's CSS renderer (`forceFallback`): at
 *  56px the WebGL scene's detail is invisible, and the CSS orb already reads
 *  the same live level meter every frame and pulses with real speech — without
 *  fetching the three.js chunk on every dashboard page. The full-screen page
 *  keeps the 3D scene.
 */
import React from "react";

import VoiceOrb from "./orb/VoiceOrb";
import { STAGE_TINT } from "./agent/VoiceStage";

export default function VoiceCircle({ state = "idle", meter = null, className = "" }) {
  return (
    <div
      data-testid="voice-circle"
      data-state={state}
      aria-hidden
      className={`relative h-full w-full overflow-hidden rounded-full ${className}`}
    >
      <VoiceOrb state={state} meter={meter} tint={STAGE_TINT} forceFallback className="h-full w-full" />
    </div>
  );
}
