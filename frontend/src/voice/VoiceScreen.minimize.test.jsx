/** Full-screen voice page: the visible minimise control (d) and the shared
 *  timer (e). The page itself stays as-is — same layout, same content — plus
 *  one button that returns to the floating circle (today only Escape does).
 *
 *  Failing-first: the old screen has no minimise button, and its timer always
 *  restarts at 00:00 when the screen opens, even mid-call.
 */
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

import VoiceScreen from "./VoiceScreen";

describe("VoiceScreen — minimise (d)", () => {
  it("shows a visible minimise button that returns to the floating circle", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" onClose={() => {}} />);
    expect(html).toContain('data-testid="voice-screen-minimize"');
    expect(html).toContain("تصغير");
  });
});

describe("VoiceScreen — shared timer (e)", () => {
  it("shows the provider's elapsed time instead of restarting at 00:00", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" elapsed={65} />);
    expect(html).toContain("01:05");
    expect(html).not.toContain("00:00");
  });

  it("still starts at 00:00 when no elapsed time is passed (standalone use)", () => {
    const html = renderToStaticMarkup(<VoiceScreen open state="live" />);
    expect(html).toContain("00:00");
  });
});
