# Auth Layer Gap Inventory (system-sales)

- Repo state at audit: `origin/main` @ `f51427b` (2026-12-03 08:58 UTC)
- Scope: identity/auth/session/password/email layer, backend + auth frontend pages
- Method: static read of source on current `main`; every gap carries file:line evidence
- Companion document: `docs/reviews/auth-layer-map.md`

## Critical

| # | Gap | Evidence | User impact | How to prove |
|---|-----|----------|-------------|--------------|
| C1 | Auth email delivery is off in production, so no verification or reset email is ever sent, and login is hard-blocked for unverified accounts. A new signup is a dead end. | `backend/app/core/config.py:74` (`resend_api_key: str = ""`), `config.py:447-450` (`auth_email_delivery_configured` requires key + flag), `backend/app/modules/identity/email_delivery.py:59,100` (`"email delivery is not configured"`, `retryable=True`), `backend/app/modules/identity/services/auth.py:482` (`raise PermissionDeniedError("account email is not verified")`) | Every new registration can never sign in; every password reset is silently lost. | Register a fresh address in prod, wait, check the delivery queue row keeps retrying, then try login and get `account email is not verified` forever. |
| C2 | Bot gate is disabled because `TURNSTILE_SECRET_KEY` is empty, so `turnstile.verify` is a no-op on register/resend/login. | `backend/app/core/turnstile.py:3,31,40` ("Off unless TURNSTILE_SECRET_KEY is set"), `config.py:375` (`turnstile_secret_key: str = ""`) | Unlimited automated account creation and reset-email flooding. | POST `/api/v1/auth/register` in a loop without a captcha token; every call is accepted. |

## High

| # | Gap | Evidence | User impact | How to prove |
|---|-----|----------|-------------|--------------|
| H1 | No change-email flow exists at all: no endpoint, no service, no token. | Full route list in `backend/app/modules/identity/routers/auth.py` and `routers/google.py`; `grep -rn "change_email\|new_email\|email_change"` over `backend/app` returns nothing | A user who mistypes their email (or whose email dies) is permanently locked out; support has no tool. | Try to change email from settings: no UI and no API route to call. |
| H2 | No account closure or data-deletion flow: no endpoint, no purge job. | `grep -rn "delete_account\|close_account\|purge_user\|account_deletion"` over `backend/app` returns nothing; no matching route in the identity routers | A user asking to delete their account cannot be served; data stays forever. | Search the API surface for DELETE on a user/account: none. |
| H3 | All auth emails are plain English HTML with no RTL, no branding, no layout, and a bare subject line. | `backend/app/modules/identity/email_delivery.py:63-77` (reset: `<h1>Reset your password</h1>`, no `dir`/`lang`, no brand), `:108` (`"Confirm your email address"`) | Arabic-speaking merchants get an unbranded foreign-language email from an unfamiliar sender, so it reads as phishing and gets ignored or reported. | Trigger a reset email and open it: English, unstyled, no logo, no `dir="rtl"`. |
| H4 | User-facing auth responses and validation errors are English while the product UI is Arabic, so errors are mixed-language. | `backend/app/modules/identity/routers/auth.py:109,143,183` (three English `message` strings), `services/auth.py:77-82` (`"password must be at least 8 characters long"`, `"password must contain both letters and numbers"`) | Arabic users see English errors at the most sensitive moment (login, signup, reset). | Register with a 6-char password: the UI shows an English sentence. |
| H5 | No HTTP rate limiting on the pre-auth surface. Only login lockout and a 60s per-user reset throttle exist; register, resend-verification, invitation accept and reset-request-from-many-IPs are unbounded. | `routers/auth.py` has no limiter decorator/dependency anywhere; `main.py` registers no rate-limit middleware (only the `429` error code at `main.py:335`); the only throttles are `services/auth.py:636-647` (60s per user) and `app/core/auth_lockout.py:67-70` (per account+IP pair on login) | Distributed email bombing and mass fake signups; reset endpoint used as an email cannon against a victim address from many IPs. | Fire 100 `POST /auth/register` with distinct addresses: all succeed instantly. Fire reset for one address from many IPs: one per IP per 60s passes. |

## Medium

| # | Gap | Evidence | User impact | How to prove |
|---|-----|----------|-------------|--------------|
| M1 | Password policy is weak and fully switchable off: 8 chars with one letter and one digit, or literally any non-empty string when `security.require_strong_passwords` is off. No breached-password check, no blocklist. | `backend/app/modules/identity/services/auth.py:66-82` (`_validate_password_strength`), `:75-76` (`if not required: return`), `backend/app/modules/identity/schemas.py:98` (`new_password: str = Field(min_length=1, max_length=256)`) | `Password1` passes; a tenant admin can disable the check and allow `1`. | Set `require_strong_passwords=false` on a tenant and change the password to `1`: accepted. |
| M3 | Invitation tokens are stored and compared in plaintext, unlike reset/verification tokens which are SHA-256 hashed. | `backend/app/modules/identity/services/tenant.py:102` (creation), `:263` (`select(Invitation).where(Invitation.token == token)`) | A database or backup leak hands out working invite links directly. | Read the `invitations` table: the token column holds the raw 32-char secret. |
| M4 | Logout and session revoke kill the refresh chain only; an already-issued access JWT stays valid for its full 30 minutes unless the password-reset marker is set. | `backend/app/core/config.py:120` (`access_token_ttl_seconds = 60 * 30`), `backend/app/modules/identity/deps.py:191` (only `session revoked by password reset` is checked), revoke paths at `services/auth.py:788-798`, `:933-935` | A stolen access token survives "log out all devices" for up to 30 minutes. | Log in twice, revoke all sessions, then call `/auth/me` with the old access token: still 200. |
| M5 | The 60-second throttle on reset/resend is per user row, not per IP, so the same address can be hammered from many IPs and distinct addresses can be hammered from one IP. | `services/auth.py:636-647` (query filters by `user_id` only) | Mailbox flooding, sender reputation damage, provider quota burn. | 50 parallel requests for one address from 50 IPs: one per second per IP passes. |

## Low

| # | Gap | Evidence | User impact | How to prove |
|---|-----|----------|-------------|--------------|
| M2 | **خُفِّضت بعد المراجعة النقدية.** التسجيل لا يكشف وجود البريد: الراوتر يلتقط `EmailAlreadyRegistered` ويعيد نفس الـ202 المحايد لكل الحالات. المتبقي قناة توقيت فقط (المسار الموجود ياخد استعلامات زيادة). | `backend/app/modules/identity/routers/auth.py:93-95` (`except service.EmailAlreadyRegistered: pass`), `:109` (رسالة واحدة لكل الحالات), مقابل `services/auth.py:147` | تعداد بفارق توقيت مللي ثانية، مش بفارق رد | قس زمن الرد لـ٥٠ بريد موجود و٥٠ جديد: الفرق ثابت لكنه ضئيل |
| L1 | Reset/verify links carry the token in the URL fragment (correct), but the frontend reset page needs a no-referrer/no-store guarantee; not verified in this pass. | `email_delivery.py:62-65` (`#token=`), auth frontend pages | Token could leak through a third-party script on the reset page. | Inspect `Referrer-Policy` and third-party scripts on `/reset-password`. |
| L2 | Invitation expiry is enforced lazily on accept only, so expired rows linger as `pending` until someone clicks. | `services/tenant.py:267-271` | Cosmetic; no security impact. | List invitations older than expiry: status still `pending`. |

## تصحيحات المراجعة النقدية

1. **M2 نزلت من متوسطة إلى منخفضة.** أول ما كتبت الصف اعتمدت على `services/auth.py:147` بس،
   وده كان ادعاء بلا دليل كامل: الراوتر بيلتقط الاستثناء ويرجع نفس الـ202 المحايد
   (`routers/auth.py:93-95,109`). الفجوة الحقيقية توقيت فقط.
2. **ادعاء «مفيش حد بيفرّغ طابور البريد» اتشال.** `scheduler_worker.py` بيفرّغ الطابور كل ٥ ثوانٍ؛
   المشكلة إن الإرسال نفسه مقفول (C1) مش إن مفيش عامل.
3. **M4 خُفِّف وصفه**: الإبطال مش غايب تمامًا، فيه علامة إعادة تعيين باسورد
   (`deps.py:191`)؛ الناقص إبطال فوري عند revoke-all.

## Verified strengths (do not "fix")

- Cookies: `HttpOnly`, `Secure` auto-on outside local, `SameSite=None` paired with `Secure`, refresh cookie scoped to `/api/v1/auth` only (`backend/app/modules/identity/cookies.py:44-100`).
- CSRF: double-submit enforced for cookie callers only, the correct split (`deps.py:152-170`).
- Refresh rotation with reuse detection and whole-family revocation (`services/auth.py:565-576`, `:788-798`).
- Reset/verification tokens: random, SHA-256 hashed at rest, single use, 1h/24h TTL, neutral 202 responses (`services/auth.py:617-647`).
- Google OAuth: signed short-lived `state` token with `type`/`provider` claims, not an in-memory dict (`routers/google.py:117-149`).
- Login lockout: per account+IP pair, exponential backoff capped (`app/core/auth_lockout.py:55-70`).
- Access token invalidated on password reset (`deps.py:191`).

## Coverage check against the task's required areas

| Area | Covered |
|------|---------|
| Session management / revocation | M4, strengths |
| Cookie flags | strengths (cookies.py) |
| Rate limits / lockout | H5, M5, strengths |
| Account enumeration | M2 (توقيت فقط، بعد التصحيح), strengths (neutral reset + neutral register) |
| Password policy | M1 |
| Verify/reset tokens | strengths, M3 (invite contrast) |
| Resend limits | H5, M5 |
| Email verification | C1 (gate at auth.py:482) |
| Google login | strengths |
| Email change | H1 |
| Roles & permissions | `services/roles.py` — enforcement sweep is the next pass |
| Invitations | M3, L2 |
| Account closure / deletion | H2 |
| Email sending: silent failure, retry, templates, language, spam | C1, H3, H4, strengths (retry/attempt cap at `email_delivery.py:299`) |
| 500s / detail leaks | not yet swept — next pass |
