import React from "react";
import { useI18n, useT } from "@/lib/i18n";

/** Permissions Facebook has not granted this connection. Chat keeps working without them; posting,
 *  comment moderation and insights do not, so the owner is asked to connect again. */
export function facebookNeedsRelink(channel) {
  return channel?.id === "facebook" && channel.connected === true && (channel.missingScopes?.length ?? 0) > 0;
}

export default function FacebookRelinkNotice({ channel }) {
  const t = useT();
  const { lang } = useI18n();
  if (!facebookNeedsRelink(channel)) return null;
  const list = channel.missingScopes.join(lang === "ar" ? "، " : ", ");
  return (
    <div role="alert" data-testid="facebook-relink-notice" className="mt-1 text-[11.5px] text-[var(--st-warning)]">
      {t("channels.facebookRelink", { list })}
    </div>
  );
}
