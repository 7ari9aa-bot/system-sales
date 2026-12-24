import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MessageCircle, Instagram, MessagesSquare, MessageSquare, Send, Facebook, Loader2, Lock, SlidersHorizontal } from "lucide-react";
import { CHANNELS } from "@/lib/channels";
import { api } from "@/lib/api";
import { translate } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { WhatsAppChannelBadge } from "@/components/inbox/whatsapp/icons";

const ICONS = { MessageCircle, Instagram, MessagesSquare, MessageSquare, Send, Facebook };

/**
 * The channel rail. HAMED's defect (2026-12-23): icons at the top and a
 * huge empty column under them. The rail now earns its height: every
 * channel carries its connection status dot and unread count, and the
 * foot of the rail shows how many channels are connected, whether the
 * shop is inside its business hours, and the door to the inbox tools
 * (saved replies, greeting/away, report). Warm tint, never plain white;
 * it scrolls (thin) only when the channel list itself overflows.
 */
export default function ChannelSwitcher({ active, onSelect, channels = CHANNELS, unreadByChannel = {}, lang = "ar" }) {
  const t = React.useCallback((key, vars) => translate(lang, key, vars), [lang]);
  const [openNow, setOpenNow] = useState(null);
  useEffect(() => {
    let live = true;
    api("/inbox/automation")
      .then((data) => live && setOpenNow(Boolean(data.open_now)))
      .catch(() => live && setOpenNow(null));
    return () => { live = false; };
  }, []);
  const connectedCount = channels.filter((ch) => ch.connected).length;
  const totalUnread = Object.values(unreadByChannel).reduce((sum, v) => sum + (Number(v) || 0), 0);
  return (
    <div className="flex min-h-0 w-full flex-1 flex-col bg-[var(--warm-bg)] dark:bg-card" data-testid="channel-rail">
    <nav aria-label={t("inbox.title")} className="scrollbar-thin flex flex-col items-center gap-1.5 overflow-y-auto overflow-x-hidden px-1 py-2">
      {channels.map((ch) => {
        const Icon = ICONS[ch.icon] || MessageCircle;
        const isWhatsAppChannel = ch.id === "whatsapp";
        const isActive = active === ch.id;
        // Status still loading is unknown, never disconnected: no lock,
        // no click until the answer lands (provider marks statusLoading).
        const statusLoading = Boolean(ch.statusLoading);
        const locked = !statusLoading && !ch.connected;
        const unread = Number(unreadByChannel[ch.id]) || 0;
        return (
          <button
            key={ch.id}
            type="button"
            onClick={() => !locked && !statusLoading && onSelect(ch.id)}
            disabled={statusLoading || locked}
            aria-pressed={isActive}
            aria-label={statusLoading ? `${ch.name} — ${t("common.loading")}` : locked ? t("inbox.lockedChannel", { name: ch.name }) : ch.name}
            title={statusLoading ? `${ch.name} — ${t("common.loading")}` : locked ? t("inbox.lockedChannel", { name: ch.name }) : ch.name}
            className={cn(
              "group relative grid h-10 w-10 shrink-0 place-items-center rounded-xl transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
              locked
                ? "text-muted-foreground/60 cursor-not-allowed"
                : isActive
                  ? "text-white shadow-sm"
                  : "text-muted-foreground hover:bg-[var(--warm-hover)] hover:text-foreground dark:hover:bg-surface"
            )}
            style={isActive && !locked ? { background: ch.accent } : undefined}
          >
            {isWhatsAppChannel ? (
              // Active: the tile is already green, so the mark flips to white.
              <WhatsAppChannelBadge size={22} className={cn(isActive && !locked ? "text-white [&_path:last-child]:fill-[var(--wa-unread)]" : "text-[var(--wa-unread)]", locked && "opacity-50")} />
            ) : (
              <Icon className={cn("h-[18px] w-[18px]", locked && "opacity-50")} />
            )}
            {statusLoading ? (
              <Loader2 aria-hidden="true" data-testid="channel-status-loading" className="absolute bottom-1 right-1 h-2.5 w-2.5 animate-spin rounded-full bg-background p-px opacity-75" />
            ) : locked ? (
              <Lock aria-hidden="true" className="absolute bottom-1 right-1 h-2.5 w-2.5 rounded-full bg-background p-px opacity-75" />
            ) : (
              <span aria-hidden="true" data-testid={`channel-status-${ch.id}`} className="absolute bottom-1 right-1 h-2 w-2 rounded-full bg-[var(--warm-success-dot)] ring-2 ring-[var(--warm-bg)] dark:ring-card" />
            )}
            {unread > 0 && (
              <span aria-label={`${unread} unread`} className="absolute -right-0.5 -top-0.5 min-w-[17px] rounded-full bg-[var(--tg-accent)] px-1 text-center text-[9px] font-semibold leading-[17px] tabular-nums text-white shadow-sm">
                {unread}
              </span>
            )}
          </button>
        );
      })}
    </nav>
    <div className="mt-auto flex flex-col items-center gap-2 border-t border-[var(--warm-border-rail)] px-1 py-2.5 text-center dark:border-border">
      <span data-testid="rail-connected-count" title={t("inboxTools.rail.connected", { count: connectedCount })} className="text-[10px] font-semibold leading-4 text-[var(--warm-text)] dark:text-muted-foreground">
        {connectedCount}/{channels.length}
        <span className="block font-normal">{t("channels.connected")}</span>
      </span>
      {totalUnread > 0 && (
        <span data-testid="rail-total-unread" className="min-w-[20px] rounded-full bg-[var(--tg-accent)] px-1.5 text-[10px] font-semibold leading-[18px] tabular-nums text-white">{totalUnread}</span>
      )}
      {openNow !== null && (
        <span data-testid="rail-open-now" title={openNow ? t("inboxTools.openNow") : t("inboxTools.closedNow")} className={cn("flex items-center gap-1 text-[10px] font-medium leading-4", openNow ? "text-[var(--warm-success)]" : "text-[var(--warm-warning)]")}>
          <span aria-hidden="true" className={cn("h-1.5 w-1.5 rounded-full", openNow ? "bg-[var(--warm-success-dot)]" : "bg-[var(--warm-warning-dot)]")} />
          {openNow ? t("inboxTools.rail.open") : t("inboxTools.rail.closed")}
        </span>
      )}
      <Link to="/settings/channels/inbox-tools" data-testid="rail-inbox-tools" title={t("inboxTools.rail.tools")} aria-label={t("inboxTools.rail.tools")} className="grid h-9 w-9 place-items-center rounded-xl text-[var(--warm-text)] transition-colors hover:bg-[var(--warm-hover)] hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:text-muted-foreground dark:hover:bg-surface">
        <SlidersHorizontal className="h-[17px] w-[17px]" />
      </Link>
    </div>
    </div>
  );
}
