"""Identity module — pydantic request/response schemas."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

# Same shape the telemetry ingest accepts (platform/services/telemetry.py). Always
# used with fullmatch: a "$" anchor would let a trailing newline through.
_VISITOR_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
_PLAN_CODE_RE = re.compile(r"[a-z0-9-]{1,31}")

# The sectors the product actually serves — the same live flags the register
# page's SECTORS list carries (apparel, retail). Restaurants/pharmacies are
# waitlist-only until they launch.
LIVE_SECTORS = frozenset({"apparel", "retail"})


def _canonical_signup_phone(phone: str | None, country_code: str | None) -> str | None:
    """The signup phone/WhatsApp as canonical E.164, refusing junk.

    Optional at the API layer (the wizard requires it), but a supplied number
    must be a real mobile for its dial code — "123" used to register fine
    (UX pass finding 2). The client shows the Arabic sentence inline; this
    422 is the backstop for every other caller.
    """
    from app.core.contact_norm import ContactNormalizationError, validate_mobile_phone

    try:
        return validate_mobile_phone(phone, country_code=country_code)
    except ContactNormalizationError as exc:
        raise ValueError(str(exc)) from exc


class RegisterRequest(BaseModel):
    """email + password + the store/brand name is the minimal signup contract.

    The store name is REQUIRED (``shop_name`` on the sign-up form, with the
    legacy ``tenant_name`` accepted as an alias): it names the tenant and its
    workspace, and the tenant slug is derived from it. Shopify and Slack both
    ask for the store/workspace name as a required signup step — neither
    invents one from the email address, and neither do we. The display name
    is derived server-side from the email only as a last resort for the
    USER's own name, never for the store or workspace."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    tenant_name: str | None = Field(default=None, max_length=255)
    tenant_slug: str | None = Field(default=None, max_length=63, pattern=r"^[a-z0-9-]+$")
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    sector: str | None = Field(default=None, max_length=64)
    # The app (vertical) the owner chose on the signup card — the canonical
    # choice. ``sector`` is the older word for the same decision and stays
    # accepted: when both arrive, ``vertical`` wins; when only ``sector``
    # arrives it maps onto the vertical (apparel -> apparel, retail -> the
    # general shop). Validated against the one live-vertical list.
    vertical: str | None = Field(default=None, max_length=64)
    branches: str | None = Field(default=None, max_length=64)

    @field_validator("vertical", mode="before")
    @classmethod
    def _refuse_not_live_vertical(cls, value):
        # The card the owner clicked must name a vertical the product
        # actually runs today. Anything else is refused with 422, never
        # silently replaced by the default — a wrong early choice is the
        # most dangerous decision in the system. The frontend's
        # general-shop card is "retail", which normalises to "general".
        if value is None:
            return None
        from app.core.verticals import normalize_vertical

        normalized = normalize_vertical(value)
        if normalized is not None:
            return normalized
        raise ValueError("vertical is not live yet")

    @field_validator("sector", mode="before")
    @classmethod
    def _refuse_not_live_sector(cls, value):
        # H3: the live-sector set is the frontend's (Register.jsx SECTORS live
        # flags: apparel, retail). The select only hides the rest, and the URL
        # can still carry one (?sector=restaurants) — refuse it here with 422
        # instead of registering into an apparel-only dashboard. Enforced at
        # the HTTP layer only, deliberately: AuthService.register still stores
        # any sector value, and test_signup_shop_choices pins that an unknown
        # sector is stored without a vertical at the service level.
        if value is None:
            return None
        if isinstance(value, str) and value.strip().lower() in LIVE_SECTORS:
            return value.strip().lower()
        raise ValueError("sector is not live yet")

    # The anonymous id the website tracker keeps in localStorage. Optional, and
    # a malformed value is DROPPED, never a reason to refuse a signup: attribution
    # must not be able to break registration.
    visitor_id: str | None = Field(default=None, max_length=64)

    @field_validator("visitor_id", mode="before")
    @classmethod
    def _drop_bad_visitor_id(cls, value):
        if value is None:
            return None
        return value if isinstance(value, str) and _VISITOR_ID_RE.fullmatch(value) else None

    captcha_token: str | None = Field(default=None, max_length=2048)

    # The shop's own name is REQUIRED (see the model validator below): it is
    # what names the tenant and the workspace. The market it trades in and
    # whether the owner accepted the terms stay optional.
    shop_name: str | None = Field(default=None, max_length=255)
    country_code: str | None = Field(default=None, max_length=2)
    terms_accepted: bool | None = None
    # F16: the pricing plan the visitor picked (?plan=<code> on the pricing
    # page). Carried to the tenant's trial; an unknown code falls back to
    # starter in billing, and a malformed one is DROPPED, never a reason to
    # refuse a signup — a stale pricing link must not break registration.
    plan_code: str | None = Field(default=None, max_length=31)

    @field_validator("plan_code", mode="before")
    @classmethod
    def _drop_bad_plan_code(cls, value):
        if value is None:
            return None
        return value if isinstance(value, str) and _PLAN_CODE_RE.fullmatch(value) else None

    @field_validator("shop_name", mode="before")
    @classmethod
    def _blank_shop_name_is_none(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("tenant_name", mode="before")
    @classmethod
    def _blank_tenant_name_is_none(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @model_validator(mode="after")
    def _store_name_is_required(self):
        # A signup without a store name used to mint a tenant named after the
        # owner's email address. Refused (422) instead: the name is the
        # store's identity, and only the person creating it can supply it.
        if not (self.shop_name or self.tenant_name):
            raise ValueError(
                "shop_name is required: the store/brand name names the tenant "
                "and its workspace, and is never derived from the email address"
            )
        return self

    @model_validator(mode="after")
    def _phone_must_be_a_real_mobile(self):
        self.phone = _canonical_signup_phone(self.phone, self.country_code)
        return self

    @field_validator("country_code", mode="after")
    @classmethod
    def _country_must_be_a_market_we_serve(cls, value):
        # A wrong country is refused (422), never silently replaced by a default: the owner would
        # otherwise be set up for a market they did not choose.
        if value is None:
            return None
        from app.core.country import get_country

        spec = get_country(value)
        if spec is None or spec.launch_status != "live":
            raise ValueError("country is not a market we serve yet")
        return spec.code


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    captcha_token: str | None = Field(default=None, max_length=2048)


class PasswordResetRequest(BaseModel):
    email: EmailStr
    captcha_token: str | None = Field(default=None, max_length=2048)


class VerifyEmailRequest(BaseModel):
    """Body for POST /auth/verify-email — the 6-digit code from the email.

    The link system is cancelled: the address identifies the account (a code
    alone is not unique across accounts — a million values shared by every
    signup), and the code proves inbox control. A 32-char link token is not
    a code and is refused by the shape itself.
    """

    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ChangePasswordRequest(BaseModel):
    """Body for POST /auth/password/change — a signed-in account, proven twice.

    `current_password` is what makes this safe to expose without a token: an
    unlocked laptop is not enough to change the credential. `new_password` is
    checked against the tenant's strength policy in the service, not here, so the
    rule has exactly one home.
    """

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class SignedInDeviceOut(BaseModel):
    """One live refresh-token chain, as the account's own screen shows it."""

    id: uuid.UUID
    device: str
    user_agent: str | None = None
    ip: str | None = None
    signed_in_at: datetime
    last_used_at: datetime
    expires_at: datetime
    current: bool


class RevokedSessionsOut(BaseModel):
    """How many chains a revoke call closed — never who they were.

    ``access_token`` and ``refresh_token`` are answered only by the call that
    signs out *other* devices. Closing other chains moves the account's auth
    version, which retires every access token issued before it, the caller's
    included; so the route hands the caller a fresh pair instead of leaving the
    device that asked holding a token it just invalidated.
    """

    revoked: int
    access_token: str | None = None
    refresh_token: str | None = None
    expires_in: int | None = None


class ResendVerificationRequest(BaseModel):
    """Body for POST /auth/resend-verification — an address, nothing else.

    Shape-identical to PasswordResetRequest on purpose: both endpoints answer
    with the same neutral response regardless of account state. It stays its
    own type so the two contracts can evolve independently.
    """

    email: EmailStr
    captcha_token: str | None = Field(default=None, max_length=2048)


class PasswordResetConfirmRequest(BaseModel):
    token: str = Field(min_length=32, max_length=128)
    # 12 = the password policy floor (see AcceptInvitationRequest, A16).
    password: str = Field(min_length=12, max_length=128)


class UserAppOut(BaseModel):
    """One app (workspace) the person belongs to, as the switcher lists it.

    The app IS the workspace's vertical: ``id`` is the workspace id, and the
    tenant is the store that app was born with. The switcher sends this id
    to ``POST /api/v1/apps/{app_id}/switch``.
    """

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    vertical: str | None = None
    tenant_id: uuid.UUID | None = None
    tenant_name: str | None = None
    role_code: str | None = None
    is_default: bool = False
    # The frontend's session context requires the workspace id under its
    # own name (``apps.js`` normaliseApp falls back to tenant_id when it
    # is absent, but the real workspace id is what switching needs): it
    # is always the same value as ``id`` — the app IS the workspace.
    workspace_id: uuid.UUID | None = None
    # When this app was last entered (the newest live refresh-token chain
    # for it), so the frontend can order multi-app choice by recency.
    last_used_at: datetime | None = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    # The sign-in moment's session context: the person's apps (workspaces) and
    # the last-used one, so the client goes straight to the last app and
    # renders the switcher without a second round trip. Present only on the
    # sign-in responses (login, MFA verify); refresh/switch answers leave
    # them null — /auth/me is the canonical session context after sign-in.
    apps: list[UserAppOut] | None = None
    last_used_app_id: uuid.UUID | None = None


class VerifyEmailOut(BaseModel):
    """Answer for POST /auth/verify-email.

    Proving inbox control with the single-use code also signs the person
    in (design elevation phase 1): ``session`` carries the same token pair
    (with apps context) a password login returns, so a fresh signup lands
    in setup instead of being sent back to the login door. The session is
    withheld — ``sign_in_required`` — whenever a code alone must not be
    enough: MFA enrolled, a tenant 2FA policy the account has not met, or
    a workspace lifecycle that refuses sign-in. Verification itself has
    still succeeded in that case; only the session waits for sign-in.
    """

    verified: bool = True
    session: TokenPair | None = None
    sign_in_required: bool = False


class RefreshRequest(BaseModel):
    # Optional since the cookie wave: the refresh cookie (path=/api/v1/auth)
    # supplies the token when the body omits it — the browser flow's shape.
    refresh_token: str | None = None


class SwitchTenantRequest(RefreshRequest):
    """§125: tenancy is the request context's, never a URL parameter.

    The target tenant rides the typed body — a query string is logged, cached
    and echoed by every hop between here and the user's finger — and the
    service still verifies membership server-side before minting anything.
    """

    tenant_id: uuid.UUID


class CurrentTenant(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    role_code: str | None = None
    # The one currency this shop trades in (ISO 4217), so a screen writes amounts in it.
    currency: str | None = None
    # Sector / industry application this tenant belongs to (apparel, restaurant, pharmacy, general).
    sector: str | None = None
    # IANA zone this shop counts its days in (tenants.timezone), so a client
    # can compute "today" on the shop's calendar instead of the device's.
    timezone: str | None = None


class MyAccessOut(BaseModel):
    """What the CALLER may do in the active tenant.

    The Settings Center used to decide what to show from a role code alone, so a staff member
    with no settings grant was offered every section and only found out when a save came back
    403. The server already computes the answer on every request (``TenantContext
    .permission_codes``, read from ``role_permissions``); this exposes it to the caller's own
    screen.

    Readable by anyone signed in, deliberately: it describes the caller's own membership and
    nothing else. Requiring ``settings:read`` to ask "may I read settings?" would be circular,
    and the alternative — guessing from the role name — is exactly the bug.
    """

    model_config = ConfigDict(from_attributes=True)

    role_code: str | None = None
    # Sorted so the payload is stable and a diff means a real change.
    permissions: list[str] = []


class CurrentUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    is_platform_admin: bool
    # A short-lived read URL for the account's own picture, or None.
    avatar_url: str | None = None
    # Whether two-step verification is CONFIRMED and therefore challenges logins.
    # The security screen used to apologise that it could not read this; it is one
    # flag on the row the account already loads, so it is answered with the account.
    mfa_enabled: bool = False
    # Proven-inbox flag. The profile screen shows it beside the address instead of
    # implying an unverified account is verified.
    email_verified: bool = False
    # Optional contact/display facts the person fills in themselves.
    phone: str | None = None
    job_title: str | None = None
    tenants: list[CurrentTenant] = []
    # The person's apps (workspaces) + the last-used one: the session context
    # the client needs to go straight to the last app and render the
    # switcher. Tenants are the stores; apps are the workspaces that own
    # them — one app per workspace, one vertical per app.
    apps: list[UserAppOut] = []
    last_used_app_id: uuid.UUID | None = None


class CreateAppRequest(BaseModel):
    """Body for POST /api/v1/apps — "+ new app" re-runs signup steps 2–3 only.

    The account already exists, so there is no email, no password, no new
    person: just the app choice (the card) and the shop data. The plan is
    NOT chosen here — a new app always starts on the starter trial, and the
    price rides in the response (and in GET /api/v1/apps/plan-preview, which
    the creation screen reads before confirming).

    The frontend sends ``vertical`` AND ``sector`` together (``apps.js``
    ``createApp``): registration speaks ``sector`` today, the pack system
    speaks ``vertical``; the server reads both and they must agree — an
    explicit ``vertical`` wins, a ``sector`` alone maps the same way it
    does at signup. The optional shop-data fields (``city``, ``branches``,
    ``tables``, ``service_model``, ``licence_number``) are the vertical's
    setup questions, stored as ``business.*`` settings on the new tenant.
    """

    vertical: str = Field(min_length=1, max_length=64)
    sector: str | None = Field(default=None, max_length=64)
    shop_name: str | None = Field(default=None, max_length=255)
    tenant_name: str | None = Field(default=None, max_length=255)
    country_code: str | None = Field(default=None, max_length=2)
    city: str | None = Field(default=None, max_length=128)
    phone: str | None = Field(default=None, max_length=32)
    branches: str | None = Field(default=None, max_length=64)
    tables: str | None = Field(default=None, max_length=64)
    service_model: str | None = Field(default=None, max_length=64)
    licence_number: str | None = Field(default=None, max_length=128)
    plan_code: str | None = Field(default=None, max_length=31)

    @field_validator("vertical", mode="before")
    @classmethod
    def _refuse_not_live_vertical(cls, value):
        if value is None:
            return None
        from app.core.verticals import normalize_vertical

        normalized = normalize_vertical(value)
        if normalized is not None:
            return normalized
        raise ValueError("vertical is not live yet")

    @field_validator("sector", mode="before")
    @classmethod
    def _normalise_sector(cls, value):
        # Sent alongside vertical with the same value; stored as
        # business.sector. A sector is the shop's trade as the owner
        # described it — any non-empty value is kept, the vertical is
        # what gates the choice.
        if value is None:
            return None
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
        return None

    @field_validator("plan_code", mode="before")
    @classmethod
    def _drop_bad_plan_code(cls, value):
        if value is None:
            return None
        return value if isinstance(value, str) and _PLAN_CODE_RE.fullmatch(value) else None

    @field_validator("shop_name", mode="before")
    @classmethod
    def _blank_shop_name_is_none(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("tenant_name", mode="before")
    @classmethod
    def _blank_tenant_name_is_none(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("country_code", mode="after")
    @classmethod
    def _country_must_be_a_market_we_serve(cls, value):
        if value is None:
            return None
        from app.core.country import get_country

        spec = get_country(value)
        if spec is None or spec.launch_status != "live":
            raise ValueError("country is not a market we serve yet")
        return spec.code

    @model_validator(mode="after")
    def _store_name_is_required(self):
        if not (self.shop_name or self.tenant_name):
            raise ValueError(
                "shop_name is required: the store/brand name names the tenant "
                "and its workspace, and is never derived from the email address"
            )
        return self

    @model_validator(mode="after")
    def _phone_must_be_a_real_mobile(self):
        self.phone = _canonical_signup_phone(self.phone, self.country_code)
        return self


class AppCreatedOut(BaseModel):
    """The new app, with the plan/price the creation screen must show.

    A new app is a new tenant + a new subscription (starter trial per the
    existing logic) — never a surprise bill, and never a copy of the first
    app's data. The trial price is what the owner pays now; ``price`` is the
    monthly price after the trial, in ``currency``.
    """

    app_id: uuid.UUID
    workspace_id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    slug: str
    vertical: str
    plan_code: str
    plan_name: str | None = None
    price: Decimal
    currency: str
    trial_days: int
    trial_ends_at: datetime | None = None


class PlanPreviewOut(BaseModel):
    """What a new app costs, read BEFORE confirming its creation.

    The second-app creation screen shows this price before the owner
    confirms — a new app is a new subscription, and billing per app must
    never be a surprise.
    """

    plan_code: str
    plan_name: str | None = None
    price: Decimal
    currency: str
    trial_days: int


class UserPreferences(BaseModel):
    """What the person's own screen reads: their choices, and what applies now.

    A NULL field means "follow the default", which is why the response also carries
    the resolved values. Without them the screen would have to guess what a NULL
    timezone means, and a guess in a clock is a wrong time, not a blank one.
    """

    locale: str | None = None
    theme: str | None = None
    timezone: str | None = None
    date_format: str | None = None
    default_page: str | None = None
    #: The zone the account actually counts in: the person's own, or the shop's.
    effective_timezone: str
    #: The shop's zone, so the screen can say "following the shop" honestly.
    tenant_timezone: str | None = None


class PreferencesUpdate(BaseModel):
    """A partial rewrite of the caller's preferences.

    ``None`` leaves a field alone; an empty string clears it back to the default.
    That is the same contract ``PATCH /users/me`` uses for the phone and the job
    title, so one screen can save one control at a time without resending the rest.
    """

    locale: str | None = Field(default=None, max_length=8)
    theme: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)
    date_format: str | None = Field(default=None, max_length=8)
    default_page: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _something_to_change(self) -> PreferencesUpdate:
        if all(
            value is None
            for value in (
                self.locale,
                self.theme,
                self.timezone,
                self.date_format,
                self.default_page,
            )
        ):
            raise ValueError("nothing to update")
        return self


class ProfileUpdate(BaseModel):
    """The parts of an account its owner may rewrite about themselves.

    Deliberately narrow: the display name, the phone and the job title are the
    personal facts the API owns. Email is not here — changing it is a
    verified-identity operation (prove the inbox, then move the login), not a
    field edit, and the address is the key invitations bind to. The workspace
    name is not here either: it belongs to the shop (``PUT /tenants/{id}/name``),
    not to the person.

    Every field is optional so the screen can save one row at a time; an empty
    body is refused rather than answered with a no-op 200.
    """

    # Trimmed and collapsed by the service, which also refuses a name that is only whitespace
    # (400 — a domain rule about an invisible identity). An EXPLICIT empty string is a field-level
    # violation and stops here (422), so the form gets a message on the field itself.
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    # Free-form as people write numbers ("+20 100 123 4567"). The service keeps
    # the digits and the leading + and refuses anything that is not a phone.
    phone: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _something_to_change(self) -> ProfileUpdate:
        if self.full_name is None and self.phone is None and self.job_title is None:
            raise ValueError("nothing to update")
        return self


class InviteRequest(BaseModel):
    email: EmailStr
    #: When omitted, the tenant's ``team.default_role`` setting decides
    #: (falling back to the registry default "cashier").
    role_code: str | None = None


class EmailChangeRequest(BaseModel):
    """Changing the address needs the password: an unlocked laptop is not enough."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class EmailChangeConfirm(BaseModel):
    """Confirm one side of an address change with the code that inbox got.

    ``email`` is the inbox the code arrived in — the current address for the
    "old" side, the new address for the "new" side. It is REQUIRED, the
    same shape as verify-email: the 5-attempt guess budget belongs to the
    inbox, and a code presented with no inbox named belonged to no
    account, so wrong guesses were never counted and a correct guess
    confirmed a side outright (review team 1, security). Naming the inbox
    is what makes the budget — and the lockout — real.
    """

    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    email: EmailStr


class EmailChangeResendRequest(BaseModel):
    """Body for POST /auth/email-change/resend — a fresh code for the
    pending new address.

    ``email`` is the pending new address the code goes to (the frontend
    sends the address the change is moving to). The endpoint is
    authenticated and neutral: an unknown address, or no pending change at
    all, answers the same 202 as a real resend.
    """

    email: EmailStr


class InvitationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    role_code: str | None
    status: str
    expires_at: datetime
    token: str  # shown once to the inviting admin


class MemberRoleUpdate(BaseModel):
    """A role change on an existing membership.

    One field, because that is the whole operation: the person, the workspace and
    the caller's rank are all server-side facts.
    """

    role_code: str = Field(min_length=1, max_length=63)


class RolePermissionOut(BaseModel):
    code: str
    resource: str
    action: str


class RoleOut(BaseModel):
    """A role and the permission codes it carries, read from role_permissions."""

    code: str
    name: str
    description: str | None = None
    permissions: list[str]


class PermissionMatrixOut(BaseModel):
    """The whole matrix: the roles, every permission, and who holds what.

    Sent as one payload because a matrix split across requests is a matrix that
    renders half-decided: a column arriving late looks like "no permissions".
    """

    roles: list[RoleOut]
    permissions: list[RolePermissionOut]


class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=512)


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=512)


class TeamOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    member_count: int = 0


class TeamListOut(BaseModel):
    items: list[TeamOut]


class TeamMemberOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str


class TeamMemberListOut(BaseModel):
    items: list[TeamMemberOut]


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=16, max_length=64)
    # 12 = the password policy floor the signup form already states; the
    # schema floor was 8, so an 8-11 char password passed the browser and
    # failed server-side as a generic error (deep-audit A16).
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)

    @field_validator("full_name", mode="before")
    @classmethod
    def _trim_full_name(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value


class InvitationPreviewRequest(BaseModel):
    token: str = Field(min_length=16, max_length=64)


class InvitationPreviewOut(BaseModel):
    workspace_name: str
    email: str
    role_code: str | None = None
    inviter_name: str | None = None
    expires_at: datetime


# --- §151 hierarchy (workspaces / locations / location access) -------------


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str = Field(min_length=1, max_length=63, pattern=r"^[a-z0-9-]+$")

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value):
        """Strip the name before the length check (round 5, UX-L5): a
        whitespace-only name passed min_length=1 and created a
        blank-named workspace. Stripped to "" it now fails the bound."""
        if isinstance(value, str):
            return value.strip()
        return value


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = None


class WorkspaceMemberOut(BaseModel):
    """One member of a workspace, with the role they hold in it.

    The roster is what makes the owner and the roles visible on the workspace
    pages instead of a bare member count: a workspace whose owner and roles
    cannot be seen is one nobody can tell apart from any other.
    """

    user_id: uuid.UUID
    display_name: str
    role_code: str | None = None


class WorkspaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    # NULL for a standalone workspace (fe2026120313): it belongs to no tenant
    # yet, and stores attach to it later.
    tenant_id: uuid.UUID | None = None
    name: str
    slug: str
    is_active: bool
    # Who owns this workspace, and who works in it with which role. The
    # hierarchy endpoints attach these (see HierarchyService details); the
    # ORM row alone carries only owner_user_id.
    owner_user_id: uuid.UUID | None = None
    owner_display_name: str | None = None
    members: list[WorkspaceMemberOut] = Field(default_factory=list)


class WorkspaceListOut(BaseModel):
    items: list[WorkspaceOut]


class LocationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: str | None = Field(default=None, min_length=1, max_length=31)


DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class BranchDayHours(BaseModel):
    """One day of a branch's week. `closed` wins over any open/close it carries."""

    model_config = ConfigDict(extra="forbid")

    closed: bool = False
    open: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    close: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def _open_needs_close(self):
        if not self.closed and bool(self.open) != bool(self.close):
            raise ValueError("اليوم المفتوح يحتاج وقت فتح ووقت إغلاق معًا")
        if not self.closed and self.open and self.close and self.close <= self.open:
            raise ValueError("وقت الإغلاق لازم يكون بعد وقت الفتح")
        return self


class LocationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    code: str | None = Field(default=None, min_length=1, max_length=31)
    is_active: bool | None = None
    # None leaves the hours untouched; an empty object clears them back to
    # "follows the store", which is a real choice and must stay reachable.
    hours: dict[str, BranchDayHours] | None = None


class LocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    code: str | None
    is_active: bool
    hours: dict | None = None


class LocationListOut(BaseModel):
    items: list[LocationOut]


class LocationAccessGrant(BaseModel):
    """PUT body — role_override is the only mutable grant attribute."""

    role_override: str | None = Field(default=None, max_length=63)


class LocationAccessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    location_id: uuid.UUID
    role_override: str | None
    granted_by: uuid.UUID | None


class LocationAccessListOut(BaseModel):
    items: list[LocationAccessOut]


class AccountClosureRequestIn(BaseModel):
    """Ask to close the account, or to erase the personal data as well."""

    # close: stop using the account, keep the rows the shops still need.
    # delete: erase the personal data too.
    mode: str = Field(pattern="^(close|delete)$")
    reason: str | None = Field(default=None, max_length=1000)
    # Closing an account is an identity action: the password proves it is the
    # owner at the keyboard and not a session someone left open.
    password: str = Field(min_length=1, max_length=256)


class AccountClosureBlocker(BaseModel):
    """One membership that stops the request: the person owns this shop alone."""

    tenant_id: uuid.UUID
    tenant_name: str
    role_code: str | None = None


class AccountClosureRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mode: str
    reason: str | None = None
    status: str
    created_at: datetime
    effective_at: datetime | None = None
    decided_at: datetime | None = None


class AccountClosureState(BaseModel):
    """What the profile screen needs to draw the "close my account" card.

    ``blockers`` is not decoration: a sole owner cannot walk away from a shop
    that would be left without one, so the screen disables the request and names
    the shop instead of letting the person submit something that must fail.
    """

    request: AccountClosureRequestOut | None = None
    blockers: list[AccountClosureBlocker] = []
    memberships: int = 0


class WorkspaceMembershipOut(BaseModel):
    """One workspace the person belongs to, as the switcher lists it."""

    id: uuid.UUID
    name: str
    slug: str
    role_code: str | None = None
    lifecycle_state: str
    is_active: bool
    # Who owns this workspace, and who works in it with which role, so the
    # switcher can show the owner and the roles instead of a bare name.
    owner_user_id: uuid.UUID | None = None
    owner_display_name: str | None = None
    members: list[WorkspaceMemberOut] = Field(default_factory=list)


class WorkspaceOverviewOut(BaseModel):
    """The account workspace: the container, its region, its size, and your role.

    ``role_code`` is the caller's own role, not the workspace's: the same container
    looks different to its owner and to its cashier.
    """

    id: uuid.UUID
    name: str
    slug: str
    role_code: str | None = None
    lifecycle_state: str
    is_active: bool
    status_reason: str | None = None
    currency: str
    timezone: str | None = None
    country_code: str
    dialect: str | None = None
    member_count: int
    created_at: datetime
    # Who owns this workspace, and who works in it with which role.
    owner_user_id: uuid.UUID | None = None
    owner_display_name: str | None = None
    members: list[WorkspaceMemberOut] = Field(default_factory=list)


class WorkspaceAdminsOut(BaseModel):
    """Who runs the workspace. Empty for a caller without ``settings:read``."""

    owner_user_id: uuid.UUID | None = None
    admin_user_ids: list[uuid.UUID] = Field(default_factory=list)
