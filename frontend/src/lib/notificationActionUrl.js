/**
 * A notification's action_url is server data. Only a same-app absolute path
 * may deep-link from the bell/toast; an external, protocol-relative or
 * javascript: value must never reach navigate(). Returns the path or null.
 */
export function internalActionUrl(value) {
  if (typeof value !== "string") return null;
  if (!value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return null;
  return value;
}
