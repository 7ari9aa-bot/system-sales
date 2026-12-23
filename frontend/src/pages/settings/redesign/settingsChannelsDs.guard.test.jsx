/**
 * Guard (frontend mission, settings batch C): the channels /
 * notifications / account / security pages stay on the teal ds system.
 *
 * - No raw <button>: every action is DsButton/IconButton (six designed
 *   states) or the settings-shell SettingsButton batch A owns.
 * - No window.confirm: destructive actions (channel disconnect, revoke
 *   devices, avatar removal) confirm through ds ProductDialog.
 * - No text below the 12px floor, and no legacy rs-btn/rs-pill/rs-play
 *   classes — status is ds StatusBadge (icon + word, never colour alone).
 */
import fs from "node:fs";
import path from "node:path";
import { describe, expect, test } from "vitest";

const here = path.dirname(new URL(import.meta.url).pathname);
const read = (rel) => fs.readFileSync(path.join(here, rel), "utf8");

const SCOPED = [
  "ChannelsSettings.jsx",
  "NotificationsSettings.jsx",
  "NotificationSoundPicker.jsx",
  "AccountSettings.jsx",
  "SecuritySettings.jsx",
  "../NotificationPreferences.jsx",
  "../ChannelDiagnostics.jsx",
  "../FacebookRelinkNotice.jsx",
  "../MetaPageChoiceDialog.jsx",
  "../../../components/settings/SignedInDevicesCard.jsx",
  "../../../components/settings/AccountClosureCard.jsx",
];

describe("settings batch C stays on ds", () => {
  test.each(SCOPED)("%s has no raw button, window.confirm, sub-12px text or legacy rs button/pill classes", (rel) => {
    const src = read(rel);
    expect(src).not.toMatch(/<button[\s>]/);
    expect(src).not.toContain("window.confirm");
    expect(src).not.toMatch(/text-\[1[01](\.\d+)?px\]/);
    expect(src).not.toMatch(/rs-(btn|pill|play-btn|inline-input)/);
  });

  test("destructive confirmations go through ProductDialog", () => {
    for (const rel of ["ChannelsSettings.jsx", "AccountSettings.jsx", "SecuritySettings.jsx"]) {
      expect(read(rel)).toContain("ProductDialog");
    }
  });
});
