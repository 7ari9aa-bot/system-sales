// UX-pass Part 1, findings 3+9 wiring contracts: terms/privacy are real
// links opening in a new tab (wizard state survives), and the verify
// screen states the real code expiry + spam hint. Expiry/cooldown numbers
// are pinned to the backend constants, not re-guessed in copy.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const register = readFileSync(new URL("./Register.jsx", import.meta.url), "utf8");
const verify = readFileSync(new URL("./VerifyEmail.jsx", import.meta.url), "utf8");
const emailLib = readFileSync(new URL("../lib/emailVerification.js", import.meta.url), "utf8");
const backend = readFileSync(
  new URL("../../../backend/app/modules/identity/services/verification_codes.py", import.meta.url),
  "utf8",
);

describe("finding 3: terms/privacy links", () => {
  it("both words are links to the legal routes, new tab, noopener", () => {
    expect(register).toMatch(/legalUrls\(/);
    expect(register).toMatch(/href=\{legal\.terms\}/);
    expect(register).toMatch(/href=\{legal\.privacy\}/);
    expect(register.match(/target="_blank"/g)?.length).toBeGreaterThanOrEqual(2);
    expect(register).toMatch(/rel="noopener noreferrer"/);
  });
  it("plan step renders the catalogue component, not name-only cards", () => {
    expect(register).toMatch(/<PlanChoice/);
    expect(register).not.toMatch(/PLAN_DESCRIPTIONS/);
  });
});

describe("finding 9: verify-email screen", () => {
  it("uses the 6-box entry", () => {
    expect(verify).toMatch(/<CodeBoxes/);
  });
  it("states expiry from the shared constant and hints at spam/promotions", () => {
    expect(verify).toMatch(/VERIFICATION_CODE_TTL_MINUTES/);
    expect(verify).toMatch(/غير المرغوب|المهملات|spam/i);
    expect(verify).not.toMatch(/لدقائق معدودة/);
  });
  it("frontend TTL/cooldown constants match the backend", () => {
    const ttl = backend.match(/VERIFICATION_CODE_TTL = timedelta\(minutes=(\d+)\)/);
    const cooldown = backend.match(/VERIFICATION_CODE_RESEND_COOLDOWN_SECONDS = (\d+)/);
    expect(ttl).not.toBeNull();
    expect(cooldown).not.toBeNull();
    expect(emailLib).toMatch(new RegExp(`VERIFICATION_CODE_TTL_MINUTES = ${ttl[1]}\\b`));
    expect(emailLib).toMatch(new RegExp(`RESEND_COOLDOWN_SECONDS = ${cooldown[1]}\\b`));
  });
});
