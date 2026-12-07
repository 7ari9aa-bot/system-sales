import React, { useMemo } from "react";
import { Save } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import { SettingCard } from "@/components/settings/SettingsShell";
import { SettingField } from "@/components/settings/SettingField";
import { useSettings } from "@/components/settings/useSettings";
import ChannelLinkCard from "@/components/settings/NotificationPanels";

/**
 * The workspace's notifications, on ONE page (settings map G6, phase 6).
 *
 * They used to live in three places: the channel masters on `notification-channels`, the
 * event rules on `notification-rules`, and quiet hours + digest on `alerts-and-escalation` —
 * three tabs of the same seven keys, with no page saying how they fit together. This panel
 * renders on all three tabs, channel first, then event, then when: a rule decides WHETHER an
 * event notifies, the channels decide WHERE it arrives, quiet hours decide WHEN it waits.
 *
 * A per-channel-per-event matrix (email for low stock, push for orders, …) is NOT what this
 * page stores: the workspace has one on/off per event and one on/off per channel, and the
 * personal preferences have no per-event storage either. That matrix is a documented
 * partial, not a quiet lie — the page says what each toggle does, nothing more.
 *
 * The master-off rule (D6, carried from the personal page): an event toggle that cannot
 * reach anyone is disabled, not merely ignored. With no channel on, the event rules are
 * inert — the fieldset below is what enforces that, so the switch itself refuses the click.
 */
const CHANNEL_KEYS = ["notifications.email_enabled", "notifications.push_enabled"];
const EVENT_KEYS = ["notifications.low_stock_alert", "notifications.order_received"];
const TIMING_KEYS = [
  "notifications.quiet_hours_start",
  "notifications.quiet_hours_end",
  "notifications.digest_mode",
];

export default function NotificationCenterSettings() {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const s = useSettings({ domain: "notifications" });

  const defsByKey = useMemo(() => {
    const map = {};
    for (const defn of s.defs || []) map[defn.key] = defn;
    return map;
  }, [s.defs]);

  const emailOn = s.values["notifications.email_enabled"] === true;
  const pushOn = s.values["notifications.push_enabled"] === true;
  const anyChannel = emailOn || pushOn;

  if (s.loading) {
    return (
      <div className="py-8 text-center text-[13px] text-muted-foreground">
        {isAr ? "جارٍ التحميل…" : "Loading…"}
      </div>
    );
  }
  if (s.error) {
    return (
      <div className="py-8 text-center text-[13px] text-destructive">{s.error}</div>
    );
  }

  const field = (key) => {
    const defn = defsByKey[key];
    if (!defn) return null;
    return (
      <SettingField
        key={key}
        defn={defn}
        value={s.values[key]}
        onChange={s.setValue}
        isAr={isAr}
        source={s.sources?.[key]}
      />
    );
  };

  return (
    <>
      <SettingCard title={isAr ? "القنوات" : "Channels"}>
        {CHANNEL_KEYS.map(field)}
      </SettingCard>

      <SettingCard
        title={isAr ? "قواعد الأحداث" : "Event rules"}
        desc={
          isAr
            ? "القاعدة تقرر هل يصل إشعار عند الحدث أصلًا؛ والقنوات أعلاه تقرر أين يصل. لا توجد قاعدة لكل قناة على حدة بعد."
            : "A rule decides whether an event notifies at all; the channels above decide where it arrives. There is no per-channel rule yet."
        }
      >
        {/* No channel, no delivery: the rules below are inert until a channel is on.
            A plain fieldset (no display:contents — that breaks the disabled inheritance in
            some browsers) disables the switches inside it without touching the shared
            SettingField. */}
        <fieldset disabled={!anyChannel} className="m-0 border-0 p-0">
          {EVENT_KEYS.map(field)}
        </fieldset>
        {!anyChannel && (
          <p className="pt-2 text-[12.5px] text-muted-foreground">
            {isAr
              ? "لا توجد قناة مفعّلة، فلا يمكن لأي حدث أن يصل لأحد. فعّل البريد أو الـ Push أعلاه أولًا."
              : "No channel is on, so no event can reach anyone. Turn email or push on above first."}
          </p>
        )}
      </SettingCard>

      <SettingCard title={isAr ? "متى تصل" : "When they arrive"}>
        {TIMING_KEYS.map(field)}
      </SettingCard>

      {/* A person's own quiet hours and channels live with that person, not here.
          Was the my-account notifications address — a route that never existed (map D8):
          the card 404'd. The real personal page is /settings/notifications. */}
      <ChannelLinkCard
        titleKey="settings.notifications.recipients.title"
        descKey="settings.notifications.recipients.desc"
        to="/settings/notifications"
        linkKey="settings.notifications.recipients.link"
      />

      <div className="flex items-center gap-2 pt-2">
        <Button
          size="sm"
          onClick={s.save}
          disabled={!s.dirty || s.saving}
          data-testid="notification-center-save"
        >
          <Save className="h-3.5 w-3.5" />
          {s.saving ? "…" : isAr ? "حفظ" : "Save"}
        </Button>
        {s.notice && (
          <span className="text-[12.5px] text-muted-foreground">
            {s.notice === "saved"
              ? isAr
                ? "تم الحفظ"
                : "Saved"
              : s.notice}
          </span>
        )}
      </div>
    </>
  );
}
