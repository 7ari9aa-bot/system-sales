import React, { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import { IgDefaultAvatar } from "@/components/instagram/IgAvatar";
import { customerInitials } from "@/lib/customerIdentity";

// No photo: initials on the channel disc (live defect: WhatsApp rows were
// identical generic glyphs, unlike Messenger/Instagram). The person glyph is
// only the fallback when a name yields no initials.
function PersonGlyph() {
  return (
    <svg viewBox="0 0 24 24" className="h-[62%] w-[62%]" fill="currentColor" aria-hidden="true">
      <path d="M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9Zm0 2c-4.1 0-8 2-8 5v1.5h16V19c0-3-3.9-5-8-5Z" />
    </svg>
  );
}

export default function ConversationAvatar({ conversation, className, initialsClassName }) {
  const [imageFailed, setImageFailed] = useState(false);
  const isWhatsApp = conversation?.channel === "whatsapp";
  const isInstagram = conversation?.channel === "instagram";
  const isWebChat = conversation?.channel === "webchat";
  const imageUrl = conversation?.avatarUrl || conversation?.profileImageUrl || conversation?.avatar || "";

  useEffect(() => {
    setImageFailed(false);
  }, [imageUrl]);

  return (
    <div
      aria-hidden="true"
      className={cn("relative grid shrink-0 place-items-center overflow-hidden rounded-full font-semibold", className)}
      style={isWhatsApp ? { background: "var(--wa-avatar-bg)", color: "var(--wa-avatar-fg)" } : { background: conversation?.color || "hsl(var(--primary))", color: isWebChat || !conversation?.color ? "hsl(var(--primary-foreground))" : "#fff" }}
    >
      {isInstagram ? <IgDefaultAvatar className="h-full w-full" /> : isWhatsApp && !(conversation?.initials || customerInitials(conversation?.customer || conversation?.name) !== "—") ? <PersonGlyph /> : <span data-testid="avatar-initials" className={initialsClassName}>{conversation?.initials || customerInitials(conversation?.customer || conversation?.name)}</span>}
      {imageUrl && !imageFailed && (
        <img
          src={imageUrl}
          alt=""
          className="absolute inset-0 h-full w-full object-cover"
          onError={() => setImageFailed(true)}
        />
      )}
    </div>
  );
}
