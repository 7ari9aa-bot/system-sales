/** L5: the call button's label says what a press will do in this state. */
import { describe, expect, it } from "vitest";
import { callButtonLabel } from "./Composer";

const t = (key) => key;

describe("callButtonLabel", () => {
  it("says start when idle, end while calling, collapse while expanded", () => {
    expect(callButtonLabel({ calling: false, expanded: false }, t)).toBe("salesAssistant.callStart");
    expect(callButtonLabel({ calling: true, expanded: false }, t)).toBe("salesAssistant.callStop");
    // Expanded wins over calling: the press only collapses the screen.
    expect(callButtonLabel({ calling: true, expanded: true }, t)).toBe("salesAssistant.callCollapse");
  });
});
