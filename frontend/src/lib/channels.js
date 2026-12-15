// Static channel presentation metadata only. Connection status and all
// conversations/messages are loaded from the authenticated backend API.

// Messenger draws an outgoing bubble as a two-stop gradient (top-start → bottom-end) and uses the
// flat accent only for controls: the send button, the theme swatches and focus rings. Colours are
// read from Messenger's own web chat theme picker.
export const MESSENGER_CHAT_THEMES = [
  { id: "blue", name: { ar: "أزرق", en: "Blue" }, accent: "var(--ms-theme-blue)", gradient: ["var(--ms-theme-blue-1)", "var(--ms-theme-blue-2)"] },
  { id: "purple", name: { ar: "بنفسجي", en: "Purple" }, accent: "var(--ms-theme-purple)", gradient: ["var(--ms-theme-purple-1)", "var(--ms-theme-purple-2)"] },
  { id: "pink", name: { ar: "وردي", en: "Pink" }, accent: "var(--ms-theme-pink)", gradient: ["var(--ms-theme-pink-1)", "var(--ms-theme-pink-2)"] },
  { id: "teal", name: { ar: "تركواز", en: "Teal" }, accent: "var(--ms-theme-teal)", gradient: ["var(--ms-theme-teal-1)", "var(--ms-theme-teal-2)"] },
  { id: "orange", name: { ar: "برتقالي", en: "Orange" }, accent: "var(--ms-theme-orange)", gradient: ["var(--ms-theme-orange-1)", "var(--ms-theme-orange-2)"] },
  { id: "indigo", name: { ar: "نيلي", en: "Indigo" }, accent: "var(--ms-theme-indigo)", gradient: ["var(--ms-theme-indigo-1)", "var(--ms-theme-indigo-2)"] },
];

export const CHANNELS = [
  {
    id: "whatsapp",
    name: "WhatsApp",
    icon: "MessageCircle",
    accent: "var(--wa-unread)",
    theme: {
      // CSS variables (whatsapp-theme.css), so the dark mode is one block there.
      headerBg: "var(--wa-bg-panel)",
      headerText: "var(--wa-text)",
      chatBg: "var(--wa-bg-chat)",
      out: "var(--wa-bubble-out)",
      outText: "var(--wa-text)",
      in: "var(--wa-bubble-in)",
      inText: "var(--wa-text)",
      inputBg: "var(--wa-bg-input)",
      inputBorder: "var(--wa-bg-chip)",
      divider: "var(--wa-divider)",
      secondaryText: "var(--wa-text-secondary)",
      checkmarks: true,
      tail: true,
    },
  },
  {
    id: "instagram",
    name: "Instagram",
    icon: "Instagram",
    accent: "var(--ig-pink)",
    theme: {
      headerBg: "var(--ig-bg)",
      headerText: "var(--ig-text)",
      chatBg: "var(--ig-bg)",
      out: "var(--ig-out)",
      outText: "var(--ch-on-accent)",
      in: "var(--ig-bubble-in)",
      inText: "var(--ig-text)",
      inputBg: "var(--ig-bg)",
      inputBorder: "var(--ig-border)",
      divider: "var(--ig-border)",
      // Tokens read from Instagram's own production CSS (static.cdninstagram.com):
      // --ig-outgoing-message-bubble 74,93,249 (flat, NOT a gradient), --ig-incoming-message-bubble
      // 243,245,247, ig primary/secondary text and separator tokens.
      secondaryText: "var(--ig-secondary)",
      darkOut: "var(--ig-out)",
      darkIn: "var(--ig-bubble-in)",
      darkBg: "var(--ig-bg)",
      darkText: "var(--ig-text)",
      bubbleRadius: 18, // pill-like corner as drawn by Instagram's own web chat (compared live, 2026-11-18)
      checkmarks: false,
      tail: false,
    },
  },
  {
    id: "messenger",
    name: "Messenger",
    icon: "MessagesSquare",
    accent: "var(--ms-accent)",
    theme: {
      headerBg: "var(--ms-bg)",
      headerText: "var(--ms-text)",
      chatBg: "var(--ms-bg)",
      out: "var(--ms-accent)",
      outText: "var(--ch-on-accent)",
      in: "var(--ms-bubble-in)",
      inText: "var(--ms-text)",
      inputBg: "var(--ms-bg)",
      inputBorder: "var(--ms-divider)",
      divider: "var(--ms-divider)",
      secondaryText: "var(--ms-secondary)",
      // Messenger prints no delivery ticks: a sent message carries its time only, and the reader's
      // avatar on the last read bubble is the one receipt it draws.
      checkmarks: false,
      tail: false,
    },
  },
  {
    id: "webchat",
    name: "Web Chat",
    icon: "MessageSquare",
    accent: "hsl(var(--primary))",
    theme: "app",
  },
  {
    id: "telegram",
    name: "Telegram",
    icon: "Send",
    accent: "var(--tg-accent)",
    theme: {
      headerBg: "var(--tg-panel)",
      headerText: "var(--tg-text)",
      chatBg: "var(--tg-bg)",
      out: "var(--tg-bubble-out)",
      outText: "var(--tg-text)",
      in: "var(--tg-bubble-in)",
      inText: "var(--tg-text)",
      inputBg: "var(--tg-panel)",
      inputBorder: "var(--tg-divider)",
      divider: "var(--tg-divider)",
      secondaryText: "var(--tg-secondary)",
      checkColor: "var(--tg-check)",
      checkmarks: true,
      tail: true,
    },
  },
  {
    id: "facebook",
    name: "Facebook",
    icon: "Facebook",
    accent: "var(--fb-accent)",
    theme: {
      headerBg: "var(--fb-accent)",
      headerText: "var(--ch-on-accent)",
      chatBg: "var(--fb-bg)",
      out: "var(--fb-accent)",
      outText: "var(--ch-on-accent)",
      in: "var(--fb-bubble)",
      inText: "var(--fb-text)",
      inputBg: "var(--fb-card)",
      inputBorder: "var(--fb-divider)",
      checkmarks: true,
      tail: false,
    },
  },
];

export function getChannel(id) {
  return CHANNELS.find((c) => c.id === id) || CHANNELS[0];
}
