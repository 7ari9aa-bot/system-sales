// Original SVG icons for the WhatsApp-style inbox.
//
// These are drawn from scratch (simple geometry, 24px grid, 1.8 stroke) to sit
// in the same visual family as a chat app's toolbar. They are NOT copies of
// Meta's artwork: those files are Meta's property and cannot be redistributed.
import React from "react";

function Svg({ size = 24, children, className, ...rest }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={className}
      {...rest}
    >
      {children}
    </svg>
  );
}

export const PlusIcon = (p) => (
  <Svg {...p}>
    <path d="M12 5v14M5 12h14" />
  </Svg>
);

export const PaperclipIcon = (p) => (
  <Svg {...p}>
    <path d="m21.4 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" />
  </Svg>
);

export const ImageIcon = (p) => (
  <Svg {...p}>
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <circle cx="8.5" cy="10" r="1.6" />
    <path d="m5 19 5-5 3 3 3-3 3 3" />
  </Svg>
);

export const StickerIcon = (p) => (
  <Svg {...p}>
    <path d="M5 3h9l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z" />
    <path d="M14 3v5h5" />
    <circle cx="9" cy="11" r=".6" fill="currentColor" />
    <circle cx="14" cy="11" r=".6" fill="currentColor" />
    <path d="M8.5 15c1 1.2 2.2 1.8 3.5 1.8s2.5-.6 3.5-1.8" />
  </Svg>
);

export const EmojiIcon = (p) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M8.5 14.2c.8 1.2 2 1.9 3.5 1.9s2.7-.7 3.5-1.9" />
    <circle cx="9" cy="9.8" r=".6" fill="currentColor" />
    <circle cx="15" cy="9.8" r=".6" fill="currentColor" />
  </Svg>
);

export const MicIcon = (p) => (
  <Svg {...p}>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
  </Svg>
);

// A paper plane, pointing right (flipped for RTL by the caller when needed).
export const SendIcon = (p) => (
  <Svg {...p} fill="currentColor" stroke="none">
    <path d="M3.4 20.4 21 12 3.4 3.6l-.02 6.5L15 12 3.38 13.9z" />
  </Svg>
);

export const SearchIcon = (p) => (
  <Svg {...p}>
    <circle cx="11" cy="11" r="6.5" />
    <path d="m20 20-4.2-4.2" />
  </Svg>
);

export const BackIcon = (p) => (
  <Svg {...p}>
    <path d="M15 5 8 12l7 7" />
  </Svg>
);

export const MoreIcon = (p) => (
  <Svg {...p} fill="currentColor" stroke="none">
    <circle cx="12" cy="5.5" r="1.7" />
    <circle cx="12" cy="12" r="1.7" />
    <circle cx="12" cy="18.5" r="1.7" />
  </Svg>
);

export const ChevronDownIcon = (p) => (
  <Svg {...p}>
    <path d="m6 9 6 6 6-6" />
  </Svg>
);

export const ReplyIcon = (p) => (
  <Svg {...p}>
    <path d="M10 8 4 13l6 5v-3.2c5 0 8 1.2 10 4.2-.6-5.6-3.6-9-10-9.2z" />
  </Svg>
);

export const ClockIcon = (p) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 7.5V12l3 2" />
  </Svg>
);

export const AlertIcon = (p) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7.5v5.5M12 16.4v.2" />
  </Svg>
);

export const BlockedIcon = (p) => (
  <Svg {...p}>
    <circle cx="12" cy="12" r="8" />
    <path d="m6.4 6.4 11.2 11.2" />
  </Svg>
);

export const CameraIcon = (p) => (
  <Svg {...p}>
    <path d="M4 8h3l1.5-2h7L17 8h3v11H4z" />
    <circle cx="12" cy="13" r="3.5" />
  </Svg>
);

export const FileIcon = (p) => (
  <Svg {...p}>
    <path d="M6 3h8l4 4v14H6z" />
    <path d="M14 3v4h4" />
  </Svg>
);

export const PinIcon = (p) => (
  <Svg {...p}>
    <path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z" />
    <circle cx="12" cy="10" r="2.3" />
  </Svg>
);

export const UserIcon = (p) => (
  <Svg {...p}>
    <circle cx="12" cy="8.5" r="3.5" />
    <path d="M5 20c.8-3.5 3.5-5.5 7-5.5s6.2 2 7 5.5" />
  </Svg>
);

// Single tick, and the double tick used for delivered / read.
export const TickIcon = ({ size = 16, ...p }) => (
  <svg width={size} height={size * 0.75} viewBox="0 0 16 12" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...p}>
    <path d="m2 6.5 3.2 3.2L12 2.5" />
  </svg>
);

export const DoubleTickIcon = ({ size = 18, ...p }) => (
  <svg width={size} height={size * 0.667} viewBox="0 0 18 12" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...p}>
    <path d="m1.5 6.5 3.2 3.2L11 2.5M7 9.7l.7.7L14.5 2.5" />
  </svg>
);

// The channel badge: a speech bubble with a handset, in the channel's green.
// An original mark that evokes "a phone chat" — not Meta's logo.
export function WhatsAppChannelBadge({ size = 20, className, title }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" role={title ? "img" : undefined} aria-label={title} aria-hidden={title ? undefined : "true"} focusable="false" className={className}>
      <path d="M12 1.8a10.2 10.2 0 0 0-8.7 15.5L1.8 22.2l5-1.3A10.2 10.2 0 1 0 12 1.8z" fill="currentColor" />
      {/* A bold handset: thick enough to stay legible at 20px. */}
      <path d="M8.3 6.2c.5-.5 1.3-.3 1.6.3l1.1 2.3c.2.4.1.9-.2 1.2l-.8.8c.8 1.7 2 2.9 3.7 3.7l.8-.8c.3-.3.8-.4 1.2-.2l2.3 1.1c.6.3.8 1.1.3 1.6-1 1.2-2.4 1.8-3.9 1.4-4.1-1-6.7-3.6-7.7-7.7-.3-1.5.2-2.9 1.6-3.7z" fill="#fff" />
    </svg>
  );
}

export const CopyIcon = (p) => (
  <Svg {...p}>
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M15 9V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h3" />
  </Svg>
);

export const CloseIcon = (p) => (
  <Svg {...p}>
    <path d="M6 6l12 12M18 6 6 18" />
  </Svg>
);

export const DownloadIcon = (p) => (
  <Svg {...p}>
    <path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14" />
  </Svg>
);

// ---- chat list actions (original geometry) ----

// A pushpin: the "pinned chat" mark. (PinIcon above is a map location pin.)
export const PushPinIcon = (p) => (
  <Svg {...p}>
    <path d="M9 3h6l-1 6 3 3v2H7v-2l3-3z" />
    <path d="M12 14v7" />
  </Svg>
);

export const MuteIcon = (p) => (
  <Svg {...p}>
    <path d="M4 9.5v5h3.5l5 4v-13l-5 4z" />
    <path d="M16.5 9.5l4 5M20.5 9.5l-4 5" />
  </Svg>
);

export const ArchiveIcon = (p) => (
  <Svg {...p}>
    <rect x="3.5" y="4" width="17" height="4.5" rx="1" />
    <path d="M5 8.5V19a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8.5" />
    <path d="M10 12.5h4" />
  </Svg>
);

export const UnreadIcon = (p) => (
  <Svg {...p}>
    <rect x="3.5" y="5.5" width="17" height="13" rx="2" />
    <path d="M4 7l8 6 8-6" />
  </Svg>
);

export const PlayIcon = (p) => (
  <Svg {...p}>
    <path d="M8 5.5v13l11-6.5z" fill="currentColor" stroke="none" />
  </Svg>
);

export const ListIcon = (p) => (
  <Svg {...p}>
    <path d="M8 6h12M8 12h12M8 18h12" />
    <circle cx="4" cy="6" r=".8" fill="currentColor" />
    <circle cx="4" cy="12" r=".8" fill="currentColor" />
    <circle cx="4" cy="18" r=".8" fill="currentColor" />
  </Svg>
);

export const LinkOutIcon = (p) => (
  <Svg {...p}>
    <path d="M14 4h6v6" />
    <path d="M20 4l-9 9" />
    <path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4" />
  </Svg>
);

export const PhoneIcon = (p) => (
  <Svg {...p}>
    <path d="M5 4h4l1.5 4.5L8 10a12 12 0 0 0 6 6l1.5-2.5L20 15v4a2 2 0 0 1-2.2 2A16.5 16.5 0 0 1 3 6.2 2 2 0 0 1 5 4z" />
  </Svg>
);
