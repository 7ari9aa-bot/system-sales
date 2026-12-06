/**
 * The body of POST /auth/register. The shop name is REQUIRED server-side:
 * it names the tenant and the workspace, and a signup without one is refused
 * (422) instead of minting a store named after the owner's email address.
 * A blank shop name is not sent (the form's required field blocks it first),
 * and the terms are sent only when the box was ticked, so an old server and a
 * server that reads the new fields both get a payload they accept.
 */

/** The markets the platform serves today (backend: launch_status "live"). */
export const COUNTRIES = Object.freeze([
  { code: "EG", ar: "مصر", en: "Egypt" },
  { code: "SA", ar: "السعودية", en: "Saudi Arabia" },
]);

export function registerPayload({
  email,
  password,
  captchaToken,
  shopName,
  country,
  terms,
  fullName,
  phone,
  sector,
  branches,
  plan,
}) {
  const body = { email, password };
  if (captchaToken) body.captcha_token = captchaToken;
  const name = typeof shopName === "string" ? shopName.trim() : "";
  if (name) body.shop_name = name;
  if (typeof fullName === "string" && fullName.trim()) body.full_name = fullName.trim();
  if (typeof phone === "string" && phone.trim()) body.phone = phone.trim();
  if (typeof sector === "string" && sector.trim()) body.sector = sector.trim();
  if (typeof branches === "string" && branches.trim()) body.branches = branches.trim();
  if (typeof country === "string" && COUNTRIES.some((c) => c.code === country)) body.country_code = country;
  if (terms === true) body.terms_accepted = true;
  // F16: the pricing plan the visitor picked (?plan=<code>). Sent only when it
  // looks like a plan code; the server drops anything malformed and falls
  // back to starter for an unknown code, so a stale link never breaks signup.
  if (typeof plan === "string" && /^[a-z0-9-]{1,31}$/.test(plan.trim())) body.plan_code = plan.trim();
  return body;
}
