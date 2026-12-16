/** Server error text, trimmed to something a person can act on. */
export function serverErrorText(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim()) {
    // HttpRequestError messages carry "HTTP Error <status>: <body>"; the body
    // is where the server explains itself (often in Arabic already).
    const body = error.message.replace(/^HTTP Error \d+:\s*/, '').trim()
    try {
      const parsed = JSON.parse(body) as { detail?: unknown; message?: unknown }
      const detail = typeof parsed.detail === 'string' ? parsed.detail : parsed.message
      // Only a server sentence written for the shop (Arabic) is shown as-is;
      // machine codes and English internals stay out of the product copy.
      if (typeof detail === 'string' && /[\u0600-\u06FF]/.test(detail)) return detail.trim()
    } catch {
      // Not JSON — fall through to the raw text below.
    }
    if (body && body.length <= 300 && !body.startsWith('{') && /[\u0600-\u06FF]/.test(body)) return body
  }
  return fallback
}
