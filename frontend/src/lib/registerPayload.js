/**
 * The body of POST /auth/register. An email and a password alone send exactly what they always
 * sent; the shop name, the country and the terms are added only when the person filled them in.
 * A blank shop name is not sent, and the terms are sent only when the box was ticked, so an old
 * server and a server that reads the new fields both get a payload they accept.
 */

/** The markets the platform serves today (backend: launch_status "live"). */
export const COUNTRIES = Object.freeze([
  { code: "EG", ar: "مصر", en: "Egypt" },
  { code: "SA", ar: "السعودية", en: "Saudi Arabia" },
]);

/** What kind of shop it is, and who it dresses — the same closed lists the server accepts. */
export const STORE_TYPES = ["shop", "multi_branch", "online", "showroom"];
export const PRODUCT_FOCUS = ["men", "women", "kids", "mixed"];

export function registerPayload({ email, password, captchaToken, shopName, country, terms, fullName, phone, applicationKey, branchesCount, storeType, productFocus }) {
  const body = { email, password };
  if (captchaToken) body.captcha_token = captchaToken;
  const name = typeof shopName === "string" ? shopName.trim() : "";
  if (name) body.shop_name = name;
  // Who is signing up, and which application the account opens on. Sent only when present so a
  // server that predates these fields still gets a body it accepts.
  const person = typeof fullName === "string" ? fullName.trim() : "";
  if (person) body.full_name = person;
  const digits = typeof phone === "string" ? phone.replace(/[^0-9+]/g, "") : "";
  if (digits) body.phone = digits;
  if (typeof applicationKey === "string" && applicationKey) body.application_key = applicationKey;
  if (typeof country === "string" && COUNTRIES.some((c) => c.code === country)) body.country_code = country;
  if (terms === true) body.terms_accepted = true;
  // The three answers that shape the store. The server refuses a signup without the shop, the
  // market, the phone, the application and the accepted terms; these three are what it uses to
  // build the store instead of assuming, so the form always sends them.
  const branches = Number.parseInt(branchesCount, 10);
  if (Number.isFinite(branches) && branches >= 1) body.branches_count = branches;
  if (STORE_TYPES.includes(storeType)) body.store_type = storeType;
  if (PRODUCT_FOCUS.includes(productFocus)) body.product_focus = productFocus;
  return body;
}
