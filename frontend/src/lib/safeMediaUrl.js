/**
 * Shared media-URL allowlist (audit F22).
 *
 * Inbox messages render `m.mediaUrl` straight into <img>/<video>/<audio>
 * src and <a href>. A stored `javascript:` or `data:` URL there is a click
 * away from running attacker code in the staff member's session, and HTML
 * escaping does not make a `javascript:` URL safe — the scheme is the
 * problem, not the characters around it. So every render site parses the
 * URL and allows only:
 *   - `https:` — the app's own Supabase signed URLs are https, and so is
 *     every attachment the gateway accepts (messenger_media.check_attachment);
 *   - `blob:` — the local object URLs the app itself creates for upload
 *     previews (whatsapp/mediaGallery.js).
 * Anything else — `javascript:`, `data:`, `http:`, `s3:` (internal only,
 * the send worker resolves it), relative paths, unparseable strings —
 * renders as nothing. The backend enforces the same rule at ingestion for
 * stored URLs (https + internal s3:); the frontend never renders s3:.
 */

export function isSafeMediaUrl(url) {
  if (typeof url !== "string" || url.length === 0) return false;
  // WHATWG URL normalises "https:evil" to "https://evil/" — a parsed
  // hostname cannot tell it from a real https URL, so the literal "//"
  // after the scheme is part of the check, not just the parsed scheme.
  if (/^https:\/\//i.test(url)) {
    try {
      return Boolean(new URL(url).hostname);
    } catch {
      return false;
    }
  }
  if (/^blob:/i.test(url)) {
    // A blob: URL the app itself creates is blob:<origin>/<uuid> — the part
    // after "blob:" is itself a scheme://host URL. "blob:foo" is not.
    try {
      const inner = new URL(url.slice("blob:".length));
      return /^[a-z][a-z0-9+.-]*:\/\//i.test(url.slice("blob:".length)) && Boolean(inner.hostname);
    } catch {
      return false;
    }
  }
  return false;
}

/** The URL to render, or null when it must not be rendered at all. */
export function safeMediaUrl(url) {
  return isSafeMediaUrl(url) ? url : null;
}

/**
 * File downloads open in a new tab, so a blob: preview URL must not become
 * a download link — only https: may be linked out.
 */
export function isSafeMediaLink(url) {
  if (typeof url !== "string" || url.length === 0) return false;
  // Same "//" requirement as isSafeMediaUrl: WHATWG URL normalises
  // "https:evil" to "https://evil/".
  if (!/^https:\/\//i.test(url)) return false;
  try {
    return Boolean(new URL(url).hostname);
  } catch {
    return false;
  }
}
