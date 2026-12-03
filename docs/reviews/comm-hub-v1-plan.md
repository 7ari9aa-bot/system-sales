# FIHRIST Communication Hub — V1 execution plan

Scope of V1: email only. FIHRIST owns the data, rules and policies; Resend and
Brevo only execute sends. WhatsApp, SMS and push are out of scope.

Provider split agreed with the owner:

| Purpose | Provider | Sender |
| --- | --- | --- |
| Security, account, transactional, operational, support | Resend | `noreply@auth.fihrist.world` (isolated subdomain) |
| Marketing | Brevo | `support@fihrist.world`, tracking on `updates.fihrist.world` |

## Decisions taken before any code

1. **One transport.** The existing durable queue (`password_reset_tokens`,
   `email_verification_tokens`, `email_change_tokens`, invitation queue) plus
   `outbox`/`jobs` stays the only delivery path. No second queue, no second
   retry semantic. New purposes are added to the existing sweepers.
2. **No new schema.** Provider, domain, sender and policy tables go to
   `platform`; tenant-scoped rows go to `public`. A `communication` schema would
   need `search_path`, grants and RLS re-proved for every table, and buys
   nothing that a prefix does not.
3. **A dispatch attempt is written before the provider is called**, and no
   failover is allowed once an attempt exists without a definitive answer.
   `UNKNOWN` goes to reconciliation, never to a second provider.
4. **Idempotency is a unique index**, not application logic:
   `(tenant_id, source_system, source_event_id, message_type)`.
5. **Suppression is two tables.** `address_status` (global: hard bounce,
   complaint, invalid) and `suppression` (tenant and topic scoped: unsubscribe,
   manual). Unsubscribe never suppresses security or account mail.
6. **The platform console cannot address a merchant's customers in V1.** Only
   FIHRIST-owned contacts. Support access to a tenant's recipients needs a
   documented grant.
7. **Marketing can never starve security.** Separate worker capacity, separate
   provider credential, separate domain, and a per-tenant complaint/bounce
   threshold that suspends that tenant's marketing automatically.

## Waves

### Wave 0 — foundation (no keys needed)

- [x] **Provider interface plus Resend adapter plus a dry-run adapter.**
  `backend/app/core/email_provider.py` holds `EmailProvider`, `EmailMessage`,
  `ProviderCapabilities`, `ResendProvider` and `DryRunProvider`. The live account
  mail path (`ResendEmailSender._send`) now renders copy and hands an
  `EmailMessage` to `ResendProvider`, so the interface is on the production path
  and not a parallel abstraction. Failure classification is explicit:
  `retryable` for backpressure (408/409/425/429/5xx), terminal for a refusal
  (4xx), and `unknown=True` for a network error, which is the case that must
  never be retried through a second provider. `verify_connection()` reads
  `GET /domains` instead of sending mail. 17 tests in
  `backend/tests/test_email_provider.py`, plus the existing account-mail suites
  (54 passed, 17 skipped) still pass. Production check pending the deploy.
- [ ] `EMAIL_MODE=dry_run|allowlist|live` so staging and tests cannot mail a real
  address. `DryRunProvider` exists and is tested; the switch that selects it is
  the next item.

- `purpose` and `priority` on the existing queue; dispatch attempt table;
  idempotency index.

### Wave 1 — prove delivery

- Resend key and verified sender in production (done 2026-12-03, both
  `system-sales` and `system-workers`).
- Verification and reset messages actually arriving (in progress: the app's own
  queue is not sending, diagnosis open).
- Webhook receiver with signature verification; delivery events; message
  lifecycle.
- Split suppression tables.

### Wave 2 — who and why

Contact projection keyed by `(tenant, normalized_email)`, consent ledger with
text and version, segments built from real `apparel` queries, manual single send
with preview and test send.

### Wave 3 — campaigns

Audience and template snapshot at launch, campaign state machine with
pause/resume, Brevo adapter as transport only, per-tenant quotas and usage,
abuse thresholds.

### Wave 4 — automations

Single step with delay and re-check, no branching, unique constraint on
`(automation_version, trigger_event_id, contact_id)`, driven only by events the
backend really emits: sale, return, low stock, new customer.

## Standing rules for this work

- The interface is built on endpoints that exist. No screen without a real API.
- All user-facing text in Modern Standard Arabic.
- Test locally, then merge. CI is never run.
- Verify on the real browser before calling anything done.
