import React from "react";
import { MessageCircle, Instagram, MessagesSquare, MessageSquare, Send, Facebook, Loader2, Lock } from "lucide-react";
import { CHANNELS } from "@/lib/channels";
import { useT } from "@/lib/i18n";
import { cn } from "@/lib/utils";
import { WhatsAppChannelBadge } from "@/components/inbox/whatsapp/icons";

const ICONS = { MessageCircle, Instagram, MessagesSquare, MessageSquare, Send, Facebook };

export default function ChannelSwitcher({ active, onSelect, channels = CHANNELS, unreadByChannel = {} }) {
  const t = useT();
  return (
    <nav aria-label={t("inbox.title")} className="flex w-full flex-col items-center gap-1.5 overflow-y-auto overflow-x-hidden py-2">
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
                  : "text-muted-foreground hover:bg-surface hover:text-foreground"
            )}
            style={isActive && !locked ? { background: ch.accent } : undefined}
          >
            {isWhatsAppChannel ? (
              // Active: the tile is already green, so the mark flips to white.
              <WhatsAppChannelBadge size={22} className={cn(isActive && !locked ? "text-white [&_path:last-child]:fill-[var(--wa-unread)]" : "text-[var(--wa-unread)]", locked && "opacity-50")} />
            ) : (
              <Icon className={cn("h-[18px] w-[18px]", locked && "opacity-50")} />
            )}
            {statusLoading && <Loader2 aria-hidden="true" data-testid="channel-status-loading" className="absolute bottom-1 right-1 h-2.5 w-2.5 animate-spin rounded-full bg-background p-px opacity-75" />}
            {locked && <Lock aria-hidden="true" className="absolute bottom-1 right-1 h-2.5 w-2.5 rounded-full bg-background p-px opacity-75" />}
            {unread > 0 && (
              <span aria-label={`${unread} unread`} className="absolute -right-0.5 -top-0.5 min-w-[17px] rounded-full bg-[var(--tg-accent)] px-1 text-center text-[9px] font-semibold leading-[17px] tabular-nums text-white shadow-sm">
                {unread}
              </span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
