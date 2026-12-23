/** The three cross-channel pages of section 12, each one addressable on its own URL.
 *
 * `Connected channels` and the per-channel pages are the existing ChannelsSettings screen, so
 * this file only adds what that screen does not answer: what is syncing, which integrations are
 * not channels, and the health of everything at once.
 */
import React from "react";
import { useT } from "@/lib/i18n";
import SectionTabs from "@/components/settings/SectionTabs";
import SettingsShell from "@/components/settings/SettingsShell";
import {
  ConnectionHealthPanel,
  DataSyncPanel,
  ExternalIntegrationsPanel,
} from "@/components/settings/ChannelSectionPanels";

const PANELS = {
  "data-sync": DataSyncPanel,
  "external-integrations": ExternalIntegrationsPanel,
  "connection-health": ConnectionHealthPanel,
};

const TITLES = {
  "data-sync": ["settings.channels.dataSync.title", "settings.channels.dataSync.desc"],
  "external-integrations": ["settings.channels.external.title", "settings.channels.external.desc"],
  "connection-health": ["settings.channels.health.title", "settings.channels.health.desc"],
};

export default function ChannelSectionPage({ page }) {
  const t = useT();
  const Panel = PANELS[page] || DataSyncPanel;
  const [titleKey, descKey] = TITLES[page] || TITLES["data-sync"];

  return (
    <SettingsShell title={t(titleKey)} subtitle={t(descKey)}>
      <SectionTabs section="channels" active={page} ariaLabel={t("settings.channels.pages")} />
      <Panel />
    </SettingsShell>
  );
}
