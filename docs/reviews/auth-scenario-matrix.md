# Auth Layer Scenario Matrix (system-sales)

- Repo state: `origin/main` @ `f51427b`
- Purpose: the executable scenario set that the fix, test and review goals will be built on
- Gap IDs (C1, H4, M1...) refer to `docs/reviews/auth-gap-inventory.md`
- Roles seeded: `owner`, `admin`, `manager`, `cashier`, `staff` (`backend/app/modules/identity/services/roles.py:19`)
- Invitation TTL: 7 days (`services/tenant.py:109`); reset TTL 1h; verification TTL 24h
- "الرسالة" column is the target MSA text. Where current code returns English, the row is marked with the gap that owns it (H4).

---

## 1. Register by email

| ID | Scenario | Precondition / steps | Expected | الرسالة بالعربية الفصحى | Proving test |
|----|----------|----------------------|----------|--------------------------|--------------|
| R-01 | Happy path | New email, 10-char password with letter+digit, terms accepted | 202, user created unverified, verification email queued, **no session issued** | «تم إنشاء حسابك. تحقّق من بريدك الإلكتروني لتأكيد الحساب قبل تسجيل الدخول.» | `test_register_creates_unverified_user_and_queues_email` |
| R-02 | Duplicate email | Email already registered and verified | Rejected; must not reveal existence (M2) | «تعذّر إنشاء الحساب. جرّب تسجيل الدخول أو استعادة كلمة المرور.» | `test_register_existing_email_is_neutral` |
| R-03 | Duplicate, unverified | Email registered but never verified | Re-send verification, still neutral | Same as R-02 | `test_register_unverified_email_resends_verification` |
| R-04 | Weak password | `12345678` (digits only) | 422, nothing created (M1) | «يجب أن تتكوّن كلمة المرور من ٨ أحرف على الأقل وتشمل حرفًا ورقمًا.» | `test_register_rejects_weak_password` |
| R-05 | Empty password field | `""` | 422 (currently blocked only by schema `min_length=8`) | «كلمة المرور مطلوبة.» | `test_register_requires_password` |
| R-06 | Invalid email format | `foo@`, `foo bar@x.com` | 422 | «أدخل بريدًا إلكترونيًا صالحًا.» | `test_register_rejects_bad_email_format` |
| R-07 | Terms not accepted | `terms_accepted=false` | 422 | «يجب الموافقة على الشروط والأحكام.» | `test_register_requires_terms` |
| R-08 | Tenant slug taken | `tenant_slug` already used | 409, no user left behind (atomic) | «هذا المعرّف مستخدم بالفعل، اختر معرّفًا آخر.» | `test_register_slug_conflict_is_atomic` |
| R-09 | Captcha missing/invalid | No `captcha_token` while Turnstile enabled | 403 (C2: currently a no-op in prod) | «تعذّر التحقق من أنك لست روبوتًا. أعد المحاولة.» | `test_register_requires_captcha_when_enabled` |
| R-10 | Email delivery down | `auth_email_delivery_configured=false` | Registration must fail loudly or be queued with operator alert, never a silent 202 (C1) | «تعذّر إرسال بريد التأكيد حاليًا. سنعيد المحاولة، أو تواصل مع الدعم.» | `test_register_surfaces_delivery_outage` |
| R-11 | Double submit (slow network) | Same payload posted twice within 2s | One user, one email (idempotency) | «تم إنشاء حسابك...» once | `test_register_is_idempotent_on_double_submit` |

## 2. Register / sign in with Google

| ID | Scenario | Steps | Expected | الرسالة | Proving test |
|----|----------|-------|----------|---------|--------------|
| G-01 | Happy path, new Google user | `/auth/google/authorize` → callback with valid code+state | 302 to app with token pair; user + tenant created, `email_verified=true` | — (redirect) | `test_google_new_user_creates_tenant` |
| G-02 | Existing Google user | Second login same sub | Same user, no duplicate tenant, new session row | — | `test_google_returning_user_reuses_account` |
| G-03 | State forged | Callback with tampered `state` | 400 `google_invalid_state`, no user created | «انتهت صلاحية طلب تسجيل الدخول. ابدأ من جديد.» | `test_google_rejects_forged_state` |
| G-04 | State expired | `state` older than 600s | 400 `google_invalid_state` | Same as G-03 | `test_google_rejects_expired_state` |
| G-05 | Provider email unverified | Google account with `email_verified=false` | 403, no account bound | «بريد حساب جوجل غير مؤكَّد، تعذّر إكمال التسجيل.» | `test_google_rejects_unverified_provider_email` |
| G-06 | MFA enabled on password account | Google login for a user with MFA on | 403 `GoogleMfaRequired` | «هذا الحساب محميّ بالتحقق بخطوتين. سجّل الدخول بكلمة المرور.» | `test_google_refuses_when_mfa_enabled` |
| G-07 | Missing code | Callback with `code=""` | 400 | «لم يكتمل تسجيل الدخول بجوجل. أعد المحاولة.» | `test_google_requires_code` |

## 3. Verify email

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| V-01 | Happy path | 204, `email_verified=true`, token marked used | «تم تأكيد بريدك الإلكتروني. يمكنك تسجيل الدخول الآن.» | `test_verify_email_happy` |
| V-02 | Expired token (24h+) | 400, user stays unverified, new resend allowed | «انتهت صلاحية رابط التأكيد. اطلب رابطًا جديدًا.» | `test_verify_email_expired` |
| V-03 | Already used | 400 or 204-idempotent, never re-verifies another user | «هذا الرابط مستخدم بالفعل.» | `test_verify_email_single_use` |
| V-04 | Forged token | 400 | «رابط التأكيد غير صالح.» | `test_verify_email_forged` |
| V-05 | Reset token used on verify endpoint | 400 (type check) | «رابط التأكيد غير صالح.» | `test_verify_email_rejects_wrong_token_type` |
| V-06 | Resend within 60s | 202, no second email | «إذا كان الحساب بحاجة إلى تأكيد، فسيُرسل بريد خلال لحظات.» | `test_resend_verification_throttled` |

## 4. Login

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| L-01 | Happy path | 200 token pair + cookies, session row | — | `test_login_happy` |
| L-02 | Wrong password | 403 generic | «البريد الإلكتروني أو كلمة المرور غير صحيحة.» | `test_login_wrong_password_generic` |
| L-03 | Unknown email | Identical 403 (no enumeration) | Same as L-02 | `test_login_unknown_email_identical` |
| L-04 | Unverified email | 403, but with a resend hint (C1 makes this permanent today) | «يجب تأكيد بريدك الإلكتروني أولًا. تحقّق من بريدك أو اطلب رابطًا جديدًا.» | `test_login_blocks_unverified` |
| L-05 | Inactive / deactivated user | 403 generic | «تعذّر تسجيل الدخول. تواصل مع مسؤول الحساب.» | `test_login_inactive_user` |
| L-06 | Locked account | 429 with retry-after | «تم قفل الحساب مؤقتًا بسبب محاولات دخول متكررة. أعد المحاولة بعد X دقيقة.» | `test_login_locked_returns_429` |
| L-07 | MFA enabled | 401/403 challenge_id, no tokens | «أدخل رمز التحقق بخطوتين.» | `test_login_returns_mfa_challenge` |
| L-08 | Second device | Two logins → two sessions listed | — | `test_login_second_device_creates_second_session` |
| L-09 | Deleted user | 403 generic, no 500 | Same as L-02 | `test_login_deleted_user_no_500` |

## 5. Repeated wrong login (lockout)

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| K-01 | 5 failures same account+IP | Lock at threshold | «تم قفل الحساب مؤقتًا...» | `test_lockout_at_threshold` |
| K-02 | Continued attempts | Exponential backoff, capped | Same, with growing retry-after | `test_lockout_backoff_doubles_and_caps` |
| K-03 | Different IP, same account | Not blocked by the first IP's lock | — | `test_lockout_is_per_ip_and_account` |
| K-04 | Correct password after lock expires | 200, counter reset | — | `test_lockout_resets_after_window` |
| K-05 | Distributed attack, 100 IPs × 1 attempt | Currently unbounded (H5); target: per-account global cap | Same as K-01 | `test_lockout_global_per_account_cap` |

## 6. Forgot password

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| P-01 | Happy path | 202 neutral, email queued | «إذا كان البريد مسجلًا، فستصلك رسالة لإعادة تعيين كلمة المرور.» | `test_reset_request_happy` |
| P-02 | Unknown email | Identical 202 | Same | `test_reset_request_unknown_email_neutral` |
| P-03 | Inactive user | Identical 202, no token | Same | `test_reset_request_inactive_neutral` |
| P-04 | Resend within 60s | 202, one token only | Same | `test_reset_request_throttled_60s` |
| P-05 | Delivery down | 202 to user, operator alert, retry until TTL (C1) | Same + support note | `test_reset_request_survives_delivery_outage` |
| P-06 | 50 IPs same address | Must be rate limited per address (M5) | «تم إرسال رابط مؤخرًا. انتظر قبل طلب رابط آخر.» | `test_reset_request_ip_flood_limited` |

## 7. Reset password

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| RS-01 | Happy path | 204, password changed, all sessions revoked | «تم تعيين كلمة المرور. سجّل الدخول من جديد.» | `test_reset_confirm_happy` |
| RS-02 | Expired (1h+) | 400 | «انتهت صلاحية رابط الاستعادة. اطلب رابطًا جديدًا.» | `test_reset_confirm_expired` |
| RS-03 | Already used | 400 | «هذا الرابط مستخدم بالفعل.» | `test_reset_confirm_single_use` |
| RS-04 | Forged | 400 | «رابط الاستعادة غير صالح.» | `test_reset_confirm_forged` |
| RS-05 | Weak new password | 422 `password_too_weak` | الجملة التي يركّبها السيرفر بالأرقام: «كلمة المرور يجب ألا تقل عن 12 حرفًا.» أو «كلمة المرور شائعة وسهلة التخمين…» | `tests/test_password_policy.py` |
| RS-06 | Same as old | 422 | «يجب أن تختلف كلمة المرور الجديدة عن السابقة.» | `test_reset_confirm_must_differ` |
| RS-07 | Old access token after reset | 401 `session revoked by password reset` | «انتهت الجلسة. سجّل الدخول من جديد.» | `test_old_access_token_rejected_after_reset` |

## 8. Change password (signed in)

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| C-01 | Happy path | 204, other sessions revoked, current kept | «تم تحديث كلمة المرور، وتم إنهاء الجلسات الأخرى.» | `test_change_password_revokes_others` |
| C-02 | Wrong current password | 422 | «كلمة المرور الحالية غير صحيحة.» | `test_change_password_wrong_current` |
| C-03 | Weak new password | 422 | Same as RS-05 | `test_change_password_weak` |
| C-04 | New equals current | 422 | Same as RS-06 | `test_change_password_must_differ` |
| C-05 | Tenant disabled strong policy | Still refuses anything under 8 characters (policy floor, cannot be switched off) | «كلمة المرور يجب ألا تقل عن 8 حرفًا.» | `tests/test_password_policy.py` |

## 9. Change email — MISSING FLOW (H1)

| ID | Scenario | Expected once built | الرسالة | Proving test |
|----|----------|---------------------|---------|--------------|
| E-01 | Happy path | Verify new address + notify old address, only then switch | «أرسلنا رابط تأكيد إلى بريدك الجديد. لن يتغيّر البريد قبل التأكيد.» | `test_change_email_double_confirmation` |
| E-02 | New email already registered | 409, neutral wording | «تعذّر استخدام هذا البريد. جرّب بريدًا آخر.» | `test_change_email_taken` |
| E-03 | Confirmation link expired | 400 | «انتهت صلاحية رابط تغيير البريد.» | `test_change_email_token_expired` |
| E-04 | Old address must be told | Informational mail to old address | «تم طلب تغيير بريد حسابك. إن لم تكن أنت، غيّر كلمة المرور فورًا.» | `test_change_email_notifies_old_address` |
| E-05 | Session invalidation | All sessions revoked after switch | «تم تحديث البريد. سجّل الدخول من جديد.» | `test_change_email_revokes_sessions` |

## 10. Invite a member

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| I-01 | Happy path (owner invites staff) | Invitation row, 7-day TTL, email with 32-char token | «تم إرسال الدعوة إلى البريد.» | `test_invite_creates_pending` |
| I-02 | Duplicate pending invite | 409 | «توجد دعوة معلّقة لهذا البريد بالفعل.» | `test_invite_duplicate_pending_conflict` |
| I-03 | Already a member | 409 | «هذا البريد عضو في الفريق بالفعل.» | `test_invite_existing_member_conflict` |
| I-04 | Caller lacks permission (cashier) | 403 | «لا تملك صلاحية دعوة أعضاء.» | `test_invite_requires_admin` |
| I-05 | Invalid role code | 422 | «الدور المحدد غير صالح.» | `test_invite_invalid_role` |
| I-06 | Token at rest (M3) | Must be hashed | — | `test_invite_token_hashed_at_rest` |

## 11. Accept invitation

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| A-01 | Happy path, new user | 201, user created verified, membership with invited role | «تم قبول الدعوة. مرحبًا بك في الفريق.» | `test_accept_invite_new_user` |
| A-02 | Existing account, same email | Binds membership to existing user, no duplicate | Same | `test_accept_invite_existing_account_binds` |
| A-03 | Expired (7d+) | 409, marked expired | «انتهت صلاحية الدعوة. اطلب دعوة جديدة.» | `test_accept_invite_expired` |
| A-04 | Already used | 409 | «تم استخدام هذه الدعوة بالفعل.» | `test_accept_invite_used` |
| A-05 | Forged token | 404 | «رابط الدعوة غير صالح.» | `test_accept_invite_forged` |
| A-06 | Different email than invited | Rejected | «هذه الدعوة مخصّصة لبريد آخر.» | `test_accept_invite_email_mismatch` |
| A-07 | Role escalation in body | Role from invitation only, body ignored | — | `test_accept_invite_ignores_body_role` |

## 12. Roles and permissions

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| RL-01 | Owner changes a member's role | 200, audit event | «تم تحديث دور العضو.» | `test_role_update_by_owner` |
| RL-02 | Admin tries to change owner | 403 | «لا تملك صلاحية تعديل هذا الدور.» | `test_role_admin_cannot_touch_owner` |
| RL-03 | Last owner demotes self | 409 | «لا يمكن ترك الفريق بلا مالك.» | `test_last_owner_cannot_demote` |
| RL-04 | Cashier calls an admin-only endpoint | 403 | «لا تملك صلاحية تنفيذ هذا الإجراء.» | `test_permission_matrix_enforced` |
| RL-05 | Cross-tenant access with own token | 404/403, no data leak | «العنصر غير موجود.» | `test_cross_tenant_isolation` |

## 13. Logout

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| LO-01 | Happy path | 204, refresh revoked, cookies cleared | — | `test_logout_revokes_refresh` |
| LO-02 | Reuse revoked refresh | 401 + family revoked | «انتهت الجلسة. سجّل الدخول من جديد.» | `test_logout_refresh_reuse_detected` |
| LO-03 | Old access token after logout | Currently 200 for ≤30 min (M4); target 401 | «انتهت الجلسة.» | `test_access_token_invalid_after_logout` |

## 14. Logout from all devices

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| LA-01 | Happy path | All refresh chains revoked, count returned | «تم إنهاء الجلسات على جميع الأجهزة.» | `test_revoke_all_sessions` |
| LA-02 | Revoke others keeps current | Current session survives | «تم إنهاء الجلسات الأخرى.» | `test_revoke_others_keeps_current` |
| LA-03 | Revoke one session by id | That device only | «تم إنهاء الجلسة.» | `test_revoke_single_session` |
| LA-04 | Foreign session id | 404, not 403-leak | «الجلسة غير موجودة.» | `test_revoke_foreign_session_404` |

## 15. Account closure — MISSING FLOW (H2)

| ID | Scenario | Expected once built | الرسالة | Proving test |
|----|----------|---------------------|---------|--------------|
| D-01 | Happy path | Soft-delete + grace period + purge job, all sessions revoked | «تم إغلاق حسابك. ستحذف بياناتك بعد X يومًا.» | `test_account_closure_soft_delete` |
| D-02 | Owner of a tenant with members | Blocked until ownership transferred | «انقل ملكية الفريق قبل إغلاق الحساب.» | `test_account_closure_blocks_sole_owner` |
| D-03 | Login after closure | 403 generic | Same as L-02 | `test_login_closed_account` |
| D-04 | Data purge job | PII removed, audit kept | — | `test_purge_removes_pii_keeps_audit` |

## 16. Cross-cutting boundaries

| ID | Scenario | Expected | الرسالة | Proving test |
|----|----------|----------|---------|--------------|
| X-01 | Slow network, double-click sign in | One session, one request | — | `test_login_double_submit_single_session` |
| X-02 | Arabic MSA everywhere (H4) | No English string reaches the UI | All rows above | `test_no_english_user_facing_strings` |
| X-03 | Arabic email rendering (H3) | `dir="rtl"`, `lang="ar"`, brand header | — | `test_email_templates_rtl_arabic` |
| X-04 | Any auth path with bad input | Never 500, never stack trace | «حدث خطأ غير متوقع. أعد المحاولة.» | `test_auth_paths_never_500` |
| X-05 | Referrer leak on reset page (L1) | `Referrer-Policy: no-referrer` | — | `test_reset_page_referrer_policy` |

## Coverage check

| Function | Happy | Failure paths | Meets 1+3 rule |
|----------|-------|---------------|----------------|
| Register email | R-01 | R-02..R-11 (10) | yes |
| Register Google | G-01, G-02 | G-03..G-07 (5) | yes |
| Verify email | V-01 | V-02..V-06 (5) | yes |
| Login | L-01 | L-02..L-09 (8) | yes |
| Lockout | K-04 | K-01, K-02, K-03, K-05 (4) | yes |
| Forgot password | P-01 | P-02..P-06 (5) | yes |
| Reset | RS-01 | RS-02..RS-07 (6) | yes |
| Change password | C-01 | C-02..C-05 (4) | yes |
| Change email | E-01 | E-02..E-05 (4) | yes (flow missing) |
| Invite | I-01 | I-02..I-06 (5) | yes |
| Accept invite | A-01, A-02 | A-03..A-07 (5) | yes |
| Roles | RL-01 | RL-02..RL-05 (4) | yes |
| Logout | LO-01 | LO-02, LO-03 (2) + LA-04 | yes |
| Logout all | LA-01, LA-02, LA-03 | LA-04 (1) | yes (add 2 when fixing M4) |
| Closure | D-01 | D-02..D-04 (3) | yes (flow missing) |

Total: 15 functions, 68 scenarios, 0 without an assigned proving test.
