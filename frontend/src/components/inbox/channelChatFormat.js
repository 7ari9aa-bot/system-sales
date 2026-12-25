import { assigneeLabel } from "@/lib/inboxAssignment";

// Pure formatting/context helpers for the inbox chat surface, extracted
// from ChannelChat.jsx (maintainer MNT-01, staged split): no state, no
// rendering — the component keeps messages/composer/channel behaviour.

// Voice Note Player inside message bubble
/** Format seconds as m:ss — the length the audio element actually reports. */
export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export function getMessageDayKey(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}

export function formatWhatsAppDay(iso, lang, _t) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = (today.getTime() - target.getTime()) / 86400000;
  if (diff === 0) return lang === "ar" ? "اليوم" : "Today";
  if (diff === 1) return lang === "ar" ? "أمس" : "Yesterday";
  // WhatsApp Web: a weekday name for the last week, then a plain dd/mm/yyyy.
  if (diff > 1 && diff < 7) return date.toLocaleDateString(lang === "ar" ? "ar-EG" : "en-US", { weekday: "long" });
  const dd = String(date.getDate()).padStart(2, "0");
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  return `${dd}/${mm}/${date.getFullYear()}`;
}

// B-14: the header subtitle is operational context from real fields —
// status, assignment, SLA clock, handle/phone — never a channel cliché
// ("bot" for every Telegram customer, B-01).
export function headerContextLine(conversation, channel, lang, t, assignees = [], currentUserId = null) {
  const ar = lang === "ar";
  const parts = [];
  if (conversation.handle) parts.push(conversation.handle);
  else if (conversation.phone) parts.push(conversation.phone);
  parts.push(t(`inbox.status.${conversation.status}`, conversation.status));
  parts.push(assigneeLabel(assignees, conversation.assigneeUserId, currentUserId, lang));
  if (conversation.slaMinutesRemaining != null && conversation.slaStatus !== "resolved") {
    const minutes = conversation.slaMinutesRemaining;
    parts.push(
      minutes < 0
        ? (ar ? `تجاوزت مهلة الرد بـ${Math.abs(minutes)} د` : `SLA breached by ${Math.abs(minutes)}m`)
        : (ar ? `مهلة الرد: ${minutes} د` : `Reply SLA: ${minutes}m`),
    );
  }
  if (!parts.length) return channel.name;
  return parts.join(" · ");
}

