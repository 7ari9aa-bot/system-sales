/**
 * A gate reason, in the language of the screen.
 *
 * The server's application gate refuses with the REASON as the message
 * (`PermissionDeniedError("not_entitled")`, and the Arabic catalogue has no
 * line for it, so the error body carries the raw code). A settings page that
 * prints that message verbatim shows a shop owner a code, not a reason. The
 * translations live under `workspace.apps.reason.<code>` — the same keys the
 * workspace applications card reads — so every locked surface says the same
 * thing for the same gate.
 *
 * A reason the screen does not know is shown as its code, never invented:
 * an invented description misleads the person who pays.
 */

/** A gate reason as the server writes it: ``code`` or ``code:detail``. */
export function splitReason(reason) {
  const [code, ...rest] = String(reason || "").split(":");
  return { code: code.trim(), detail: rest.join(":").trim() };
}

/** The reason in the screen's language, or the reason itself when unknown. */
export function gateReasonLabel(reason, t) {
  const { code, detail } = splitReason(reason);
  if (!code) return "";
  const key = `workspace.apps.reason.${code}`;
  // t(key, "") returns "" when the key is missing — the sign the reason is new.
  const translated = t(key, "");
  if (!translated) return detail ? `${code} (${detail})` : code;
  return detail ? t(key, { detail }) : translated;
}

/** True when the reason is one the screen can name — i.e. it is a gate refusal
 * and not some other failure wearing a message. Checked against the key
 * itself, not the label: an unknown reason WITH a detail labels as
 * "code (detail)", which differs from the raw reason but is still unknown. */
export function isKnownGateReason(reason, t) {
  const { code } = splitReason(reason);
  if (!code) return false;
  return Boolean(t(`workspace.apps.reason.${code}`, ""));
}
