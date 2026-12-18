// The web till's F-key map: F2 completes (pay / return / exchange), F4
// holds the invoice. Only the plain key counts — Ctrl+F2 or Alt+F4 is
// someone else's chord and must never collect payment or hold a sale.
// Desktop mirrors this exact map and guard.
export function isPlainFunctionKey(e, key) {
  return e.key === key && !e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey;
}
