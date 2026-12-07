/** The one static note left in section 17: a page whose engine does not exist yet.
 *
 * The data section is gone (2026-12-07): RetentionPanel and GenericListPanel went with
 * it. What stays is the note the billing-details page renders — a page whose engine
 * does not exist yet, saying so plainly instead of showing an empty editor that
 * would write nothing.
 */
import { useT } from "@/lib/i18n";
import { SettingCard } from "@/components/settings/SettingsShell";

/** A page whose engine does not exist yet. It says what is missing and why it is not a switch. */
export function StaticNotePanel({ titleKey, descKey, bodyKey }) {
  const t = useT();
  return (
    <SettingCard title={t(titleKey)} desc={t(descKey)}>
      <p className="text-[13px] text-muted-foreground">{t(bodyKey)}</p>
    </SettingCard>
  );
}
