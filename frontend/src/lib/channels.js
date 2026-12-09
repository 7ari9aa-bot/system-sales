// Static channel presentation metadata only. Connection status and all
// conversations/messages are loaded from the authenticated backend API.

// Messenger draws an outgoing bubble as a two-stop gradient (top-start → bottom-end) and uses the
// flat accent only for controls: the send button, the theme swatches and focus rings. Colours are
// read from Messenger's own web chat theme picker.
export const MESSENGER_CHAT_THEMES = [
  { id: "blue", name: { ar: "أزرق", en: "Blue" }, accent: "#0084FF", gradient: ["#00B2FF", "#006AFF"] },
  { id: "purple", name: { ar: "بنفسجي", en: "Purple" }, accent: "#8B5CF6", gradient: ["#A033FF", "#5E5CE6"] },
  { id: "pink", name: { ar: "وردي", en: "Pink" }, accent: "#E64980", gradient: ["#FF7AB2", "#E64980"] },
  { id: "teal", name: { ar: "تركواز", en: "Teal" }, accent: "#0F9D8A", gradient: ["#2BD9C2", "#0F9D8A"] },
  { id: "orange", name: { ar: "برتقالي", en: "Orange" }, accent: "#F47B20", gradient: ["#FFB13D", "#F47B20"] },
  { id: "indigo", name: { ar: "نيلي", en: "Indigo" }, accent: "#5B65D8", gradient: ["#8C93FF", "#5B65D8"] },
];

export const CHANNELS = [
  {
    id: "whatsapp",
    name: "WhatsApp",
    icon: "MessageCircle",
    accent: "#25D366",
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
    accent: "#E1306C",
    theme: {
      headerBg: "var(--ig-bg)",
      headerText: "var(--ig-text)",
      chatBg: "var(--ig-bg)",
      out: "#4A5DF9",
      outText: "#ffffff",
      in: "var(--ig-bubble-in)",
      inText: "var(--ig-text)",
      inputBg: "var(--ig-bg)",
      inputBorder: "var(--ig-border)",
      divider: "var(--ig-border)",
      // Tokens read from Instagram's own production CSS (static.cdninstagram.com):
      // --ig-outgoing-message-bubble 74,93,249 (flat, NOT a gradient), --ig-incoming-message-bubble
      // 243,245,247, --ig-primary-text #000, --ig-secondary-text #737373, --ig-separator #dbdbdb.
      secondaryText: "var(--ig-secondary)",
      darkOut: "#4A5DF9",
      darkIn: "#25292E",
      darkBg: "#0C1014",
      darkText: "#F5F5F5",
      bubbleRadius: 18, // pill-like corner as drawn by Instagram's own web chat (compared live, 2026-11-18)
      checkmarks: false,
      tail: false,
    },
  },
  {
    id: "messenger",
    name: "Messenger",
    icon: "MessagesSquare",
    accent: "#0084FF",
    theme: {
      headerBg: "var(--ms-bg)",
      headerText: "var(--ms-text)",
      chatBg: "var(--ms-bg)",
      out: "#0084FF",
      outText: "#ffffff",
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
    accent: "#2AABEE",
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
      checkColor: "#3390ec",
      checkmarks: true,
      tail: true,
    },
  },
  {
    id: "facebook",
    name: "Facebook",
    icon: "Facebook",
    accent: "#1877F2",
    theme: {
      headerBg: "#1877F2",
      headerText: "#ffffff",
      chatBg: "var(--fb-bg)",
      out: "#1877F2",
      outText: "#ffffff",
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
