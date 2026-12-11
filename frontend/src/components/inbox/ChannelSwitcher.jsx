import React from "react";
import { MessageCircle, Instagram, MessagesSquare, MessageSquare, Send, Facebook, Lock, Loader2, LayoutGrid } from "lucide-react";
import { CHANNELS } from "@/lib/channels";
import { useT, useI18n } from "@/lib/i18n";
import { useNavigate } from "react-router-dom";
import { cn } from "@/lib/utils";
import { WhatsAppChannelBadge } from "@/components/inbox/whatsapp/icons";

const ICONS = { MessageCircle, Instagram, MessagesSquare, MessageSquare, Send, Facebook };

export default function ChannelSwitcher({ active, onSelect, channels = CHANNELS, unreadByChannel = {} }) {
  const t = useT();
  const { lang } = useI18n();
  const navigate = useNavigate();
  return (
    <nav aria-label={t("inbox.title")} className="flex w-full flex-col items-center gap-3 overflow-y-auto overflow-x-hidden px-0.5 pb-32 pt-2 md:pb-2">
      <button type="button" data-testid="channel-all" aria-pressed={active === "all"}
        aria-label={lang === "ar" ? "كل القنوات" : "All channels"} title={lang === "ar" ? "كل القنوات" : "All channels"}
        onClick={() => onSelect("all")}
        className={cn("relative flex w-[60px] shrink-0 flex-col items-center gap-1 rounded-xl px-0 py-2 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
          active === "all" ? "bg-primary text-primary-foreground shadow-sm" : "text-muted-foreground hover:bg-surface hover:text-foreground")}>
        <LayoutGrid className="h-[18px] w-[18px]" />
        <span className="w-full text-center text-[9px] font-medium leading-[1.15]">{lang === "ar" ? "كل القنوات" : "All"}</span>
      </button>
      {channels.map((ch) => {
        const Icon = ICONS[ch.icon] || MessageCircle;
        const isWhatsAppChannel = ch.id === "whatsapp";
        const isActive = active === ch.id;
        const statusLoading = Boolean(ch.statusLoading);
        const locked = !statusLoading && !ch.connected;
        const unread = Number(unreadByChannel[ch.id]) || 0;
        return (
          <button
            key={ch.id}
            type="button"
            // B-13: a locked channel is a door, not a dead end — tapping it
            // goes to the connect screen for that channel.
            disabled={statusLoading}
            aria-busy={statusLoading || undefined}
            onClick={() => { if (statusLoading) return; if (locked) navigate(`/settings/channels/${ch.id}`); else onSelect(ch.id); }}
            aria-pressed={isActive}
            aria-label={`${locked ? t("inbox.lockedChannel", { name: ch.name }) : ch.name}${unread > 0 ? (lang === "ar" ? ` — ${unread} غير مقروءة` : ` — ${unread} unread`) : ""}`}
            title={statusLoading ? (lang === "ar" ? `جارٍ التحقق من ${ch.name}` : `Checking ${ch.name}`) : locked ? (lang === "ar" ? `ربط ${ch.name}` : `Connect ${ch.name}`) : ch.name}
            className={cn(
              "group relative flex w-[60px] shrink-0 flex-col items-center gap-1 rounded-xl px-0 py-2 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
              locked
                ? "text-muted-foreground/60 hover:bg-surface"
                : isActive
                  ? ch.id === "webchat" ? "text-primary-foreground shadow-sm" : "text-white shadow-sm"
                  : "text-muted-foreground hover:bg-surface hover:text-foreground"
            )}
            style={isActive && !locked ? { background: ch.accent } : undefined}
          >
            {isWhatsAppChannel ? (
              // Active: the tile is already green, so the mark flips to white.
              <WhatsAppChannelBadge size={22} className={cn(isActive && !locked ? "text-white [&_path:last-child]:fill-[#25d366]" : "text-[#25d366]", locked && "opacity-50")} />
            ) : (
              <Icon className={cn("h-[18px] w-[18px]", locked && "opacity-50")} />
            )}
            <span data-testid={`channel-label-${ch.id}`} className="w-full break-words text-center text-[9px] font-medium leading-[1.15]">{ch.name}</span>
            {statusLoading && <Loader2 aria-hidden="true" data-testid="channel-status-loading" className="absolute left-1 top-1 h-3 w-3 animate-spin rounded-full bg-background p-px" />}
            {locked && <Lock aria-hidden="true" className="absolute right-1 top-1 h-2.5 w-2.5 rounded-full bg-background p-px opacity-75" />}
            {unread > 0 && (
              <span aria-hidden="true" className="absolute right-0 top-0 min-w-[17px] rounded-full bg-[#2aabee] px-1 text-center text-[9px] font-semibold leading-[17px] tabular-nums text-white shadow-sm">
                {unread > 99 ? "99+" : unread}
              </span>
            )}
          </button>
        );
      })}
    </nav>
  );
}
