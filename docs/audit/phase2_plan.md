# Phase 2 — Remediation Plan (part 1: CONFIRMED P0 + P1)

Input: `reports/PHASE1_REPORT.md` (130 findings: 2 P0, 22 P1, 48 P2, 56 P3, 2 info).
Branch: `audit/remediation`, worktree `/app/conversations/6b11d896e76a175cd117099e/wt_remediate`
(base commit `8c5057f`). `main` is never touched. `wt_backend` (with its uncommitted
`tests/security/test_customer_accounts_authz.py` edit) and `wt_frontend` are not touched.
Out of scope for every fix below: identity / auth / mfa / security / break_glass / email_provider /
mail templates, and any file under `backend/tests/security/`.

## 0. Rules every fix in this plan follows

1. **Failing test first.** Add a targeted test (or extend the nearest existing one) that reproduces
   the finding, run it, record the red result, then fix.
2. **Root cause, not symptom.** No flag that hides the symptom; no widened exception handler.
3. **Targeted runs only.** Single CPU box: run the one test file plus its immediate neighbours
   (`test_einvoice_*` for einvoice, `test_customer_account*` for the ledger, `test_financial_*` for
   the ledger posting, `test_billing_*` for entitlements, `test_import*` for the runner). The full
   suite is never run.
4. **One commit per finding**, message ends with `Finding: F-XX-NNN`.
5. **Log after each fix** in `reports/phase2_remediation_log.md`:
   `Finding ID | fix | files | tests + real result | side effects | status`.
6. **No fabricated success.** If a fix cannot be completed locally (needs external credentials,
   an authority endpoint, or a product decision), it is logged `BLOCKED` with what is required.
   A placeholder that returns success is never the fix.

## 1. P0 — do first, blocking

### F-C-205 — ZATCA signature is a SHA-256 digest of the device serial, not ECDSA

- **Severity:** P0 (every ZATCA document is unsigned; the stamp is reproducible by anyone holding
  the serial printed on the till).
- **Root cause:** `providers/zatca/crypto.py:sign_invoice_hash` never touches a key pair. Two
  branches — `sha256(invoice_hash|private_key_pem)` and `sha256(invoice_hash|device_serial)` — both
  produce a digest and label it a signature. There is no `cryptography` import in the module.
- **Fix:** real ECDSA over secp256k1 with `cryptography`:
  - load the device private key from `device.credentials["private_key"]` (PEM, EC secp256k1);
  - sign the **decoded** invoice-hash digest with `ECDSA(Prehashed(SHA256()))`, return base64 DER;
  - **no key ⇒ raise `ZatcaNotConfiguredError`** (fail closed, clear message naming what is
    missing). The device-serial branch is deleted, not kept as a fallback;
  - add `verify_invoice_signature(invoice_hash, signature, public_key_pem)` so a test can prove the
    signature verifies against the public key and breaks when the hash changes;
  - keep the private key out of the DB: document that `credentials.private_key` is a stop-gap and
    the real deployment needs KMS/secret-store injection (**BLOCKED** item for real onboarding).
- **Dependencies:** none. **Side effects:** a tenant on the `zatca` provider with no key now gets a
  hard error instead of a fake stamp. Only `pos/eta_adapter.py` calls `issue_einvoice` today, so no
  live POS path regresses; any future ZATCA caller must handle `ZatcaNotConfiguredError`.
- **Tests:** `test_zatca_provider.py` — new: signature verifies against the device public key;
  signature fails verification for a different invoice hash; `sign_invoice_hash` raises with no key;
  a signature made with the serial (old behaviour) must not verify. Update
  `test_zatca_provider_lifecycle` to supply a generated key pair.

### F-C-206 — ZATCA `submit` fabricates a successful authority response

- **Severity:** P0 (rows written as `reported`/`cleared` with a random uuid; the authority never
  saw the invoice, and nothing downstream can tell those rows from real ones).
- **Root cause:** `providers/zatca/provider.py:submit` has no HTTP client at all: the
  sandbox/test branch invents `validationResults: PASS`, and the "production" branch returns
  `success=True, status="reported", uuid4()`.
- **Fix:** real Fatoora call, transport-injectable like the ETA provider (`httpx.AsyncClient`,
  `MockTransport` in tests):
  - `POST {api_url}/invoices/reporting/single` for simplified (B2C), `.../clearance/single` for
    standard (B2B), body `{invoiceHash, uuid, invoice: base64(xml)}`, headers
    `Authorization: Basic <binary_security_token>`, `Accept-Version: V2`, `Content-Type: application/json`;
  - map the response: 200/202 → `cleared`/`reported` **only from the authority's own body**
    (`clearanceStatus`/`reportingStatus`, `validationResults` warnings), stored verbatim as
    `raw_response`; 4xx → `rejected` + the authority errors; 5xx/timeout → `failed` (retryable);
  - **not configured** (no `api_url` or no CSID token) → `success=False, status="failed"` with an
    explicit `warnings=["zatca_not_configured: ..."]` — never a fabricated success. `check_status`
    gets the same treatment (no endpoint ⇒ failed, not "reported").
- **Dependencies:** F-C-205 (never submit an unsigned document — `submit` refuses a payload whose
  signature is missing).
- **Side effects:** any ZATCA document now records `failed` instead of `reported` until a real CSID
  is configured. That is the intended visible behaviour change; it must be called out in release
  notes. No schema change.
- **Tests:** `test_zatca_provider.py` — mock transport 200 → `reported` and stored body is the
  transport body; 400 → `rejected`, `success=False`; 500 → `failed`, retryable; no `api_url` →
  `failed` + `zatca_not_configured`; assert no `uuid4` appears in any non-2xx path.
- **BLOCKED (documented, not faked):** end-to-end clearance against the real ZATCA sandbox needs a
  tenant CSID (compliance CSID from the Fatoora portal), a real secp256k1 CSR key pair and the
  ZATCA-issued certificate. None exist in this environment, so the live round trip cannot be
  executed here; the mock-transport tests are the local proof.

## 2. P1 — ordered by risk × blast radius

| # | Finding | Sev | Fix shape | Depends on | Side effects | Tests |
|---|---|---|---|---|---|---|
| 1 | F-C-201 | P1 | PUT account: distinguish "omitted" from "explicit null" (sentinel / `model_fields_set`); omitted ⇒ leave the stored limit alone | — | API keeps `null` = clear limit (explicit), only omission changes | `test_customer_accounts.py`: PUT without `credit_limit` keeps the limit; explicit null clears it |
| 2 | F-C-200 | P1 | Lock the account row (`_locked`) **before** reading the balance in `reverse_unpaid_return`, pass the locked row's balance to `_post` | — | Adds a row lock on returns; concurrent returns serialize (intended) | `test_customer_accounts.py`: balance never goes negative under two returns; lock taken before read |
| 3 | F-C-219 | P1 | `post_transaction` resolves **every** entry's account by code **inside the tenant** and rejects a caller `account_id` that does not belong to the tenant; response built from the resolved rows | — | Callers passing a foreign `account_id` now get 422/404 instead of a silently wrong entry | `test_financial_ledger.py`: foreign account id rejected; response code comes from the tenant's account |
| 4 | F-B-004 | P1 | Budget refusal must not re-enter the advisory lock: on `pg_try_advisory_xact_lock` failure raise a dedicated non-retryable error (no 429) so the caller backs off without self-deadlock | — | Refusals become a hard 4xx/409-class signal, not a retryable 429 | `test_ai_budget*`: refusal does not deadlock; status is not 429 |
| 5 | F-B-207 | P1 | `applications/repository.py:87`: resolve the session instead of dereferencing `None` (order idempotency path) | — | Idempotent replay works instead of AttributeError | the 3 tests named in `phase1_test_failures_C.md` |
| 6 | F-B-208 | P1 | Order writer must resolve/create the customer or fail with a domain error instead of writing `customer_id=NULL` | — | Orders for anonymous customers must go through the documented guest path | the 3 tests named in `phase1_test_failures_C.md` |
| 7 | F-C-226 | P1 | `run_batch`: a batch that claims zero rows must not mark the session COMPLETED — leave it running / requeue and only complete when a claimed row count proves exhaustion | — | Twin runs no longer abandon rows; completion is evidence-based | `test_import*`: zero-row batch stays pending; twin run completes only after real exhaustion |
| 8 | F-F-001..004 | P1 | Frontend route strings: `/automation`→`/workflows`, `/catalog/apparel/options`→`/apparel/options`, `/catalog/categories`→`/categories`, drop the nonexistent `/hierarchy/locations` call and use the served hierarchy route | — | Four screens stop 404-ing; no backend change | frontend unit/lint check of the four modules (backend suite unaffected) |
| 9 | F-M-200 | P1 | Sales-chat SSE route must go through the same `ai.business_intelligence` gate as the rest of the AI router | — | Tenant without the entitlement gets 403 instead of a stream | `test_ai_*` gate-wiring test for the SSE route |
| 10 | F-C-213 / F-C-214 | P1 | Add the three missing capabilities to the capability→feature map; a tenant with no live subscription falls back to the free tier, not to unlimited | #1–#3 unrelated | Existing tenants on expired trials lose "unlimited" — intended, needs release note | `test_billing_gates.py` / `test_billing_metering.py` |
| 11 | F-M-301 | P1 | Erasure: overwrite name/phone/email, clear channel handles and addresses in the same transaction as the erasure record | — | Irreversible data change — must run only inside the existing erasure flow, never a migration | `test_privacy_*` erasure completeness |
| 12 | F-M-300 | P1 | Settings defaults: align the 25 divergent keys to the master spec (tax 0→14, session timeout 0→60, VAT-inclusive flag, AI opt-in→opt-out, …) | product confirmation per key | Changes defaults for **new** tenants only; existing rows untouched. Needs the spec table as the source of truth | `test_settings*` default assertions |
| 13 | F-C-209 | P1 | ICV/document advance must commit independently of the caller's transaction (own session/outbox) so a rollback cannot reuse an ICV | F-C-205/206 (signature + submit semantics) | Higher blast radius: touches the issuance transaction boundary | `test_einvoice_core.py` / `test_einvoice_tracking.py` ICV-gap test |
| 14 | F-C-100 / F-C-101 | P1 | Wire `PricingService.resolve`/`quote` into the POS sale line pricing | F-C-102, F-C-103 (same resolver) | Changes POS prices for tenants with price lists — highest commercial blast radius, needs an explicit product decision on precedence | `test_pricing*` + POS sale regression |
| 15 | F-C-232 | P1 | Move whole-file validation out of the request into the import runner | F-C-226 | New async contract for `validate_session`; frontend must poll | `test_import*` |
| 16 | F-B-006 | P1 | `provision.py` re-grant EXECUTE on the 5 maintenance functions | — | Deploy-script only; no runtime change | `test_provision*` / grants test |
| 17 | F-B-205 | P1 | Regression tests for F-B-004 (duplicate finding) | F-B-004 | — | same tests as F-B-004 |

### Explicitly deferred in this part

- **F-C-100 / F-C-101 / F-C-232** — not a bug fix but a wiring/product decision with commercial
  blast radius (they change what a merchant is charged and the import HTTP contract). Fixing them
  blind is riskier than leaving them; they need a product call on precedence and on the async
  contract. Recommended for part 2 with an owner sign-off.
- **F-M-300** — 25 keys; needs the master spec table pinned as the source of truth before touching
  defaults. Part 2.
- **P2/P3 findings** — out of scope for this pass by the task definition.

## 3. Sequencing

1. P0: F-C-205 → F-C-206 (same module, one commit each, tests together).
2. Cheap, low-blast-radius P1s: F-C-201, F-C-200, F-C-219, F-B-207, F-B-208, F-B-004, F-C-226,
   F-F-001..004, F-M-200.
3. Larger P1s with product/spec dependencies: F-C-213/214, F-M-301, F-M-300, F-C-209.
4. Deferred: F-C-100/101/232, F-B-006 if the deploy-script test cannot be run locally.

Each step is time-boxed (~8 min per worker run); the worker stops cleanly, appends the exact
stopping point to `phase2_remediation_log.md`, and the next worker resumes from that line.
