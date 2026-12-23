import React from "react";
import { AlertTriangle } from "lucide-react";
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
    <div role="alert" data-testid="facebook-relink-notice" className="mt-1 flex items-start gap-1.5 text-xs leading-relaxed text-[var(--ds-warning)]">
      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{t("channels.facebookRelink", { list })}</span>
    </div>
  );
}
