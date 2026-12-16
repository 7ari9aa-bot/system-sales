"""Identity auth HTTP routes: login, signup, tokens, MFA, reset, invitations."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.core import turnstile
from app.core.config import get_settings
from app.core.db import bind_tenant
from app.core.errors import PermissionDeniedError, UnauthenticatedError
from app.core.mfa import is_mfa_enabled
from app.core.preauth_limit import check_email_quota
from app.modules.identity import avatar, cookies, schemas, service
from app.modules.identity.deps import CurrentUserDep, DbSession
from app.modules.identity.errors import MissingRefreshCookieError
from app.modules.identity.routers._deps import _client_meta, bind_tenant_user

router = APIRouter(tags=["auth"])


async def _attach_apps(session: DbSession, pair: schemas.TokenPair, user_id: uuid.UUID) -> None:
    """Carry the sign-in context on the token pair: the person's apps and
    the last-used one, so the frontend goes straight to the last app and
    renders the switcher without a second round trip. Only sign-in
    responses carry them (refresh/switch leave them null)."""
    apps = await service.AuthService.apps_for_user(session, user_id=user_id)
    pair.apps = [schemas.UserAppOut(**app) for app in apps]
    pair.last_used_app_id = await service.AuthService.last_used_app_id(session, user_id=user_id)


# ---------- §146 MFA (TOTP) Models ----------


class MfaVerifyRequest(BaseModel):
    """Body for POST /auth/mfa/verify — the login challenge's second step.

    The code is a 6-digit TOTP *or* a 16-char hex recovery code (§146: backup
    codes must work when the authenticator is gone).
    """

    challenge_id: str = Field(min_length=1, max_length=255)
    code: str = Field(min_length=6, max_length=64)


class MfaEnrollOut(BaseModel):
    """The TOTP secret + provisioning URL, shown ONCE at enrollment."""

    secret: str
    otpauth_url: str


class MfaEnrollRequest(BaseModel):
    """Body for POST /auth/mfa/enroll — §146 step-up.

    Enrollment permanently changes how an account proves identity, so a
    bearer token alone must not be enough: with only a token, an attacker who
    stole a session could attach THEIR authenticator and lock the real user
    out at the next login.
    """

    password: str = Field(min_length=1)


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class MfaDisableRequest(BaseModel):
    code: str | None = Field(default=None, min_length=6, max_length=10)
    backup_code: str | None = Field(default=None, min_length=6, max_length=32)


# ---------- Auth Endpoints ----------


@router.post("/auth/register", status_code=202)
async def register(
    body: schemas.RegisterRequest, request: Request, session: DbSession, response: Response
):
    """Signup, neutral on purpose (external audit, account pre-hijack).

    The same 202 body is returned whether the address was fresh or already
    taken: a fresh registration creates an UNVERIFIED account + tenant and
    queues a verification email; a taken address re-queues that verification
    (throttled) and changes nothing. The previous 201 + CurrentUser response
    — and the 409 "email already registered" it replaced for duplicates —
    were a user-enumeration oracle, and the duplicate path was half of the
    pre-hijack attack (register a victim's address first, then let an
    invitation to that address bind the victim's role to the attacker's
    account). CONTRACT CHANGE: callers that read the registered user's id from
    this response must move to /auth/me after sign-in.

    The store/brand name (``shop_name``) is required: it names the tenant and
    its workspace, and a signup without one is refused (422) instead of
    minting a store named after the owner's email address.
    """
    # Bot gate BEFORE any work or any account lookup, and identical for every
    # address, so it can never reveal whether the address is already taken.
    await turnstile.verify(body.captcha_token, ip=_client_meta(request)[1])
    await check_email_quota(email=str(body.email), purpose="register")
    try:
        await service.AuthService.register(
            session,
            tenant_name=body.tenant_name or body.shop_name,
            tenant_slug=body.tenant_slug,
            email=body.email,
            password=body.password,
            full_name=body.full_name,
            phone=body.phone,
            sector=body.sector,
            vertical=body.vertical,
            branches=body.branches,
            visitor_id=body.visitor_id,
            country_code=body.country_code,
            terms_accepted=body.terms_accepted,
            plan_code=body.plan_code,
            offer_activity_setup=True,
        )
    except service.EmailAlreadyRegistered:
        # The service already queued the re-verification on its way out. The
        # response must not distinguish — that is the whole point.
        pass
    response.headers["Cache-Control"] = "no-store"
    # Answered in Arabic like every other message a person reads mid-flow. This
    # route returns a plain body rather than an error, so the translation layer
    # that localizes error messages never saw it and the raw English key reached
    # the screen that shows it. The wording also stays true: the sign-in gate
    # closes only once a confirmation link has actually been delivered, so it
    # asks the person to confirm, it does not promise a lockout that may not apply.
    return {"message": "تحقق من بريدك لتأكيد حسابك قبل تسجيل الدخول."}


@router.post("/auth/verify-email", response_model=schemas.VerifyEmailOut)
async def verify_email(
    body: schemas.VerifyEmailRequest, request: Request, session: DbSession, response: Response
):
    """Consume a verification code, mark the email proven, and sign in.

    Verification is what accept_invitation requires of an existing account
    before it will bind a membership to it — the fact that closes the
    account pre-hijack attack. The code is 6 digits, single-use, valid
    10 minutes; 5 wrong tries lock the account's guess budget for 15.

    Proving the inbox also opens the session (same pair + cookies as
    login) so a fresh signup lands in setup instead of re-typing its new
    password at the login door. When MFA, a tenant 2FA policy, or the
    workspace lifecycle refuses a code-only sign-in, the answer is
    ``sign_in_required`` with no session — verification still stands.
    """
    user = await service.AuthService.verify_email(session, email=str(body.email), code=body.code)
    user_agent, ip = _client_meta(request)
    pair, _tenant_id = await service.AuthService.issue_session_after_email_verification(
        session, user=user, user_agent=user_agent, ip=ip
    )
    response.headers["Cache-Control"] = "no-store"
    if pair is None:
        return schemas.VerifyEmailOut(verified=True, session=None, sign_in_required=True)
    await _attach_apps(session, pair, user.id)
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return schemas.VerifyEmailOut(verified=True, session=pair, sign_in_required=False)


@router.post("/auth/resend-verification", status_code=202)
async def resend_verification(
    body: schemas.ResendVerificationRequest,
    request: Request,
    session: DbSession,
    response: Response,
):
    """Re-queue the verification email — neutral, like password-reset/request.

    The same 202 is returned for known, unknown, inactive, verified and
    recently-throttled addresses, so the endpoint discloses nothing about
    account existence or verification state. Throttling (60s) lives in the
    service; the delivery worker picks the row up like any other code email.
    """
    await turnstile.verify(body.captcha_token, ip=_client_meta(request)[1])
    await check_email_quota(email=str(body.email), purpose="resend_verification")
    await service.AuthService.request_email_verification(session, email=str(body.email))
    response.headers["Cache-Control"] = "no-store"
    return {
        "message": "If the account needs verification, a verification code will be sent shortly."
    }


@router.post("/auth/login", response_model=schemas.TokenPair)
async def login(
    body: schemas.LoginRequest, request: Request, session: DbSession, response: Response
):
    user_agent, ip = _client_meta(request)
    # A challenge is demanded only once this (ip, email) has already failed a few
    # times, so a normal sign-in never sees one and the desktop/API clients keep
    # working. The count is the lockout counter, which sits below its threshold.
    if turnstile.enabled():
        failures = await service.AuthService.recent_login_failures(ip=ip, email=body.email)
        if failures >= get_settings().turnstile_login_after_failures:
            await turnstile.verify(body.captcha_token, ip=ip)
    pair, _user, _tenant_id = await service.AuthService.login(
        session, email=body.email, password=body.password, user_agent=user_agent, ip=ip
    )
    await _attach_apps(session, pair, _user.id)
    # The pair still rides the body (desktop/Bearer flow unchanged); the
    # cookies are the XSS-hardened delivery the dashboard adopts.
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair


@router.post("/auth/password-reset/request", status_code=202)
async def request_password_reset(
    body: schemas.PasswordResetRequest,
    request: Request,
    session: DbSession,
    response: Response,
):
    """Queue a single-use account recovery email.

    The same 202 response is returned for known, unknown, inactive, and
    recently-throttled accounts to avoid an email-address enumeration oracle.
    """
    await turnstile.verify(body.captcha_token, ip=_client_meta(request)[1])
    await check_email_quota(email=str(body.email), purpose="password_reset")
    await service.AuthService.request_password_reset(session, email=str(body.email))
    response.headers["Cache-Control"] = "no-store"
    return {"message": "If the account exists, password reset instructions will be sent shortly."}


@router.post("/auth/password-reset/confirm", status_code=204)
async def confirm_password_reset(
    body: schemas.PasswordResetConfirmRequest,
    session: DbSession,
    response: Response,
):
    """Consume a reset link and revoke all sessions issued before the reset."""
    await service.AuthService.reset_password(session, token=body.token, password=body.password)
    response.headers["Cache-Control"] = "no-store"
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


def _require_csrf_for_cookie_token(request: Request, body_token: str | None) -> None:
    """Cookie-sourced refresh/logout owe the double-submit CSRF check.

    These routes have no CurrentUserDep (the refresh token IS the
    credential), so the CSRF gate in get_current_user never ran for them:
    a cross-site form could log the victim out, or rotate their refresh
    chain, riding the SameSite=None refresh cookie. A token presented in
    the BODY (desktop/Bearer flow) cannot be attached cross-site and is
    exempt, exactly like a Bearer header.
    """
    if body_token or not request.cookies.get(cookies.REFRESH_COOKIE):
        # No cookie credential rides along: nothing for a cross-site form
        # to abuse (logout stays an idempotent 204, refresh a plain 401).
        return
    if not cookies.csrf_satisfied(request, cookie_authenticated=True):
        raise PermissionDeniedError("missing or mismatched csrf token")


@router.post("/auth/refresh", response_model=schemas.TokenPair)
async def refresh(
    body: schemas.RefreshRequest, request: Request, session: DbSession, response: Response
):
    _require_csrf_for_cookie_token(request, body.refresh_token)
    user_agent, ip = _client_meta(request)
    refresh_token = body.refresh_token or request.cookies.get(cookies.REFRESH_COOKIE)
    if not refresh_token:
        raise UnauthenticatedError("no refresh token supplied")
    pair, _user, _tenant_id = await service.AuthService.refresh(
        session, refresh_token=refresh_token, user_agent=user_agent, ip=ip
    )
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair


@router.post("/auth/logout", status_code=204)
async def logout(
    body: schemas.RefreshRequest, request: Request, session: DbSession, response: Response
):
    _require_csrf_for_cookie_token(request, body.refresh_token)
    refresh_token = body.refresh_token or request.cookies.get(cookies.REFRESH_COOKIE)
    if refresh_token:
        await service.AuthService.logout(session, refresh_token=refresh_token)
    cookies.clear_auth_cookies(response)
    response.status_code = 204
    return None


@router.get("/auth/me", response_model=schemas.CurrentUser)
async def me(user: CurrentUserDep, session: DbSession):
    # RLS: tenant_users uses the `app.user_id` OR-clause for self-discovery —
    # bind it before the membership query or the list comes back empty.
    await bind_tenant_user(session, user.id)
    full = await service.UserService.get(session, user.id)
    tenants = await service.TenantService.list_for_user(session, user.id)
    tenant_sectors: dict[uuid.UUID, str] = {}
    for t, _ in tenants:
        try:
            await bind_tenant(session, t.id)
            # The one vertical resolver (setting > sector >
            # application_key): the old query preferred sector over
            # vertical and knew nothing of legacy tenants, so /auth/me
            # could call an apparel shop general (or vice versa).
            from app.core.verticals import resolve_tenant_vertical

            res = await resolve_tenant_vertical(session, t.id, t.workspace_id)
            if res:
                tenant_sectors[t.id] = res
        except Exception:
            pass
    if user.tenant_id:
        try:
            await bind_tenant(session, user.tenant_id)
        except Exception:
            pass
    apps = await service.AuthService.apps_for_user(session, user_id=user.id)
    return schemas.CurrentUser(
        id=full.id,
        email=full.email,
        full_name=full.full_name,
        is_platform_admin=full.is_platform_admin,
        avatar_url=avatar.read_url(full.avatar_url),
        mfa_enabled=await is_mfa_enabled(session, user_id=user.id),
        # The proven-inbox flag is answered here too. It was left out of this
        # builder alone, so /auth/me reported every account as unverified even
        # when the row said otherwise: the schema default answered instead of
        # the row. The person's own screen reads this endpoint, not /users/me.
        email_verified=bool(full.email_verified),
        phone=full.phone,
        job_title=full.job_title,
        apps=[schemas.UserAppOut(**app) for app in apps],
        last_used_app_id=await service.AuthService.last_used_app_id(session, user_id=user.id),
        tenants=[
            schemas.CurrentTenant(
                id=t.id,
                name=t.name,
                slug=t.slug,
                role_code=role,
                currency=t.currency,
                sector=tenant_sectors.get(t.id),
                timezone=t.timezone,
            )
            for t, role in tenants
        ],
    )


@router.post("/auth/switch-tenant", response_model=schemas.TokenPair)
async def switch_tenant(
    body: schemas.SwitchTenantRequest,
    request: Request,
    user: CurrentUserDep,
    session: DbSession,
    response: Response,
):
    # Same token-supply contract as refresh/logout below: the body wins, the
    # refresh cookie (path=/api/v1/auth, which covers this route) is the
    # browser flow's fallback. Without it a cookie-only caller — body empty —
    # handed the service a None token, which died hashing (a 500) instead of
    # being refused (a 403).
    refresh_token = body.refresh_token or request.cookies.get(cookies.REFRESH_COOKIE)
    pair = await service.AuthService.switch_tenant(
        session, user=user, tenant_id=body.tenant_id, refresh_token=refresh_token
    )
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair


@router.post("/auth/mfa/verify", response_model=schemas.TokenPair)
async def mfa_verify(
    body: MfaVerifyRequest, request: Request, session: DbSession, response: Response
):
    """§146: complete an MFA-challenged login (challenge is single-use)."""
    user_agent, ip = _client_meta(request)
    pair, _user, _tenant_id = await service.AuthService.mfa_verify(
        session,
        challenge_id=body.challenge_id,
        code=body.code,
        user_agent=user_agent,
        ip=ip,
    )
    await _attach_apps(session, pair, _user.id)
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    return pair


@router.post("/auth/mfa/enroll", response_model=MfaEnrollOut, status_code=201)
async def mfa_enroll(body: MfaEnrollRequest, user: CurrentUserDep, session: DbSession):
    """§146: start TOTP enrollment — confirm with a code before it challenges.

    Step-up (§146): the password is re-verified before a secret is minted, so
    a stolen access token cannot be used to bind an attacker's authenticator.
    """
    from app.core.mfa import enroll_mfa
    from app.core.security import verify_password_async

    row = await service.UserService.get(session, user.id)
    if not await verify_password_async(body.password, row.password_hash):
        raise PermissionDeniedError("password step-up failed — re-authenticate first")

    enrolled = await enroll_mfa(session, user_id=user.id)
    return MfaEnrollOut(secret=enrolled.secret, otpauth_url=enrolled.otpauth_url)


@router.post("/auth/mfa/confirm")
async def mfa_confirm(
    body: MfaCodeRequest, request: Request, user: CurrentUserDep, session: DbSession
):
    """§146: prove possession → MFA enabled; backup codes are returned ONCE.

    Wrong codes are throttled (core/mfa) and every rejection emits a §67
    security event, so the request IP rides along for the audit trail.
    """
    from app.core.mfa import confirm_mfa

    _user_agent, ip = _client_meta(request)
    codes = await confirm_mfa(session, user_id=user.id, code=body.code, ip=ip)
    return {"backup_codes": codes}


@router.post("/auth/mfa/disable", status_code=204)
async def mfa_disable(
    body: MfaDisableRequest, request: Request, user: CurrentUserDep, session: DbSession
):
    """§146: disable with a current TOTP code OR a one-time backup code.

    Re-verification is mandatory and wrong codes are throttled (core/mfa);
    rejections emit §67 security events with the request IP.
    """
    from app.core.mfa import disable_mfa

    _user_agent, ip = _client_meta(request)
    await disable_mfa(session, user_id=user.id, code=body.code, backup_code=body.backup_code, ip=ip)
    return Response(status_code=204)


# ---------- changing the password, and the devices that are signed in -------


def _refresh_cookie(request: Request) -> str | None:
    return request.cookies.get(cookies.REFRESH_COOKIE)


def _current_token_hash(request: Request) -> str | None:
    """The caller's own chain, so a screen can say "this device" and keep it alive."""
    from app.modules.identity.services._common import _hash_token

    token = _refresh_cookie(request)
    return _hash_token(token) if token else None


@router.post("/auth/password/change", status_code=204)
async def change_password(
    body: schemas.ChangePasswordRequest,
    request: Request,
    user: CurrentUserDep,
    session: DbSession,
):
    """Change the password of the signed-in account and sign out everywhere else.

    Deliberately not a reset: the current password must be presented, so a
    borrowed session cannot lock the owner out. The device that asked stays
    signed in; every other chain is closed.
    """
    await service.AuthService.change_password(
        session,
        user_id=user.id,
        current_password=body.current_password,
        new_password=body.new_password,
        keep_token_hash=_current_token_hash(request),
        ip=_client_meta(request)[1],
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/auth/sessions", response_model=list[schemas.SignedInDeviceOut])
async def list_sessions(request: Request, user: CurrentUserDep, session: DbSession):
    """Every device signed in to this account, with the caller's own one marked."""
    devices = await service.SignedInDeviceService.list_devices(
        session, user.id, current_token_hash=_current_token_hash(request)
    )
    return devices


@router.post("/auth/sessions/revoke-others", response_model=schemas.RevokedSessionsOut)
async def revoke_other_sessions(
    request: Request, response: Response, user: CurrentUserDep, session: DbSession
):
    """Sign out every device except the one asking, and keep that one signed in.

    The caller's own chain is recognised by the refresh cookie. Without it the
    route cannot tell which device is asking, and the earlier behaviour was to
    close every chain — signing the caller out too while the screen believed it
    had kept this device. Refusing is the honest answer.
    """
    current_hash = _current_token_hash(request)
    if current_hash is None:
        raise MissingRefreshCookieError()
    revoked = await service.SignedInDeviceService.revoke_others(
        session, user.id, current_token_hash=current_hash
    )
    # Closing the other chains moved auth_version, so the access token in this
    # very request is now retired. The caller gets a fresh pair for the chain it
    # kept, which is what "this device stays signed in" has to mean in practice.
    full = await service.UserService.get(session, user.id)
    tenant_id = user.tenant_id
    ua, ip = _client_meta(request)
    pair = service.AuthService._issue_pair(session, full, tenant_id, user_agent=ua, ip=ip)
    cookies.set_auth_cookies(response, pair.access_token, pair.refresh_token)
    response.headers["Cache-Control"] = "no-store"
    return schemas.RevokedSessionsOut(
        revoked=revoked,
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.expires_in,
    )


@router.post("/auth/sessions/revoke-all", response_model=schemas.RevokedSessionsOut)
async def revoke_all_sessions(
    request: Request, response: Response, user: CurrentUserDep, session: DbSession
):
    """Sign out everywhere, this device included, and clear the session cookies."""
    revoked = await service.SignedInDeviceService.revoke_all(session, user.id)
    cookies.clear_auth_cookies(response)
    return schemas.RevokedSessionsOut(revoked=revoked)


@router.post("/auth/sessions/{session_id}/revoke", status_code=204)
async def revoke_one_session(
    session_id: uuid.UUID, user: CurrentUserDep, session: DbSession
) -> Response:
    """Close one chain. A chain that is not this account's is a 404."""
    await service.SignedInDeviceService.revoke_one(session, user.id, session_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/invitations/preview", response_model=schemas.InvitationPreviewOut)
async def preview_invitation(
    body: schemas.InvitationPreviewRequest, session: DbSession, response: Response
):
    """Public: what the accept page shows before asking for a password —
    workspace, invited address, role, inviter (deep-audit A17). The token
    is the credential, exactly as on accept; nothing is consumed."""
    preview = await service.TenantService.preview_invitation(session, token=body.token)
    response.headers["Cache-Control"] = "no-store"
    return schemas.InvitationPreviewOut(**preview)


@router.post("/invitations/accept", response_model=schemas.CurrentUser, status_code=201)
async def accept_invitation(body: schemas.AcceptInvitationRequest, session: DbSession):
    """Public endpoint: redeem an invitation token (no auth — the token is the credential)."""
    user, _invitation = await service.TenantService.accept_invitation(
        session, token=body.token, password=body.password, full_name=body.full_name
    )
    tenants = await service.TenantService.list_for_user(session, user.id)
    return schemas.CurrentUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_platform_admin=user.is_platform_admin,
        email_verified=bool(user.email_verified),
        phone=user.phone,
        job_title=user.job_title,
        tenants=[
            schemas.CurrentTenant(
                id=t.id,
                name=t.name,
                slug=t.slug,
                role_code=role,
                currency=t.currency,
                timezone=t.timezone,
            )
            for t, role in tenants
        ],
    )


@router.post("/auth/email-change/request", status_code=202)
async def request_email_change(
    body: schemas.EmailChangeRequest,
    request: Request,
    session: DbSession,
    user: CurrentUserDep,
    response: Response,
):
    """Send one code to the current address and one to the new address.

    The change applies only when both are confirmed. The current password is
    required because a change moves the account's identity, and the swap signs
    every other device out.
    """
    await service.EmailChangeService.request(
        session,
        user_id=user.id,
        current_password=body.password,
        new_email=str(body.email),
    )
    response.headers["Cache-Control"] = "no-store"
    return {"message": "Confirmation codes were sent to both addresses."}


@router.post("/auth/email-change/confirm")
async def confirm_email_change(
    body: schemas.EmailChangeConfirm, session: DbSession, response: Response
):
    """Confirm one side with the code that inbox received; the swap runs when
    the other side is already confirmed. ``email`` (the inbox) is required:
    it is whose guess budget the attempt counts against."""
    status = await service.EmailChangeService.confirm(
        session, code=body.code, email=str(body.email)
    )
    response.headers["Cache-Control"] = "no-store"
    return {"status": status}


@router.post("/auth/email-change/resend", status_code=202)
async def resend_email_change(
    body: schemas.EmailChangeResendRequest,
    session: DbSession,
    user: CurrentUserDep,
    response: Response,
):
    """Re-issue fresh codes for the pending address change.

    Frontend ``emailVerification.js`` ``resendEmailChangeCode``: the code
    never arrived (or expired) while the owner is on the change-confirm
    screen. Authenticated and neutral — no pending change, a wrong
    address, or the 60-second cooldown all answer the same 202 as a real
    resend. The delivery worker picks the fresh rows up like any other
    code email.
    """
    await service.EmailChangeService.resend(session, user_id=user.id, email=str(body.email))
    response.headers["Cache-Control"] = "no-store"
    return {"message": "If an address change is pending, a confirmation code will be sent."}
