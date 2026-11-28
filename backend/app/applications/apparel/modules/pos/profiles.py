"""POS profile service — the terminal configuration (§189 expansion).

A profile is the ERPNext `POS Profile` idea on our stack: one place that says
which warehouse a terminal sells from, who the walk-in customer is, which
payment methods it accepts, and how large a discount a cashier may give without
a second pair of eyes. It owns configuration and the access grants only — it
never touches a sale, an order, or a ledger.

Services are flush-only; the caller owns the transaction (§186).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.applications.apparel.modules.pos.models import (
    PosProfile,
    PosProfileUser,
    PosRegister,
    PosSession,
)
from app.modules.errors import ConflictError, NotFoundError, ValidationError

#: The closed payment vocabulary — must match ``orders/service._PAYMENT_METHODS``.
PAYMENT_METHODS = ("cash", "card", "wallet", "bank_transfer")


def _clean_code(code: object) -> str:
    cleaned = str(code).strip()
    if not cleaned or len(cleaned) > 31:
        raise ValidationError("profile code must be 1-31 characters")
    return cleaned


def _clean_methods(methods: object) -> list[str]:
    if methods is None:
        return list(PAYMENT_METHODS)
    if not isinstance(methods, (list, tuple)) or not methods:
        raise ValidationError("allowed_payment_methods must be a non-empty list")
    unknown = [m for m in methods if m not in PAYMENT_METHODS]
    if unknown:
        raise ValidationError(
            f"unknown payment methods {sorted(set(unknown))}; allowed {sorted(PAYMENT_METHODS)}"
        )
    # Deduplicate while preserving the caller's order.
    seen: list[str] = []
    for method in methods:
        if method not in seen:
            seen.append(method)
    return seen


def _clean_default_method(value: object) -> str | None:
    """The till's preselected tender — a member of the closed vocabulary."""
    if value is None:
        return None
    method = str(value)
    if method not in PAYMENT_METHODS:
        raise ValidationError(f"default_payment_method must be one of {sorted(PAYMENT_METHODS)}")
    return method


def _clean_max_discount(value: object) -> Decimal:
    """The owner's discount ceiling: a percent from 0 to 100 with at most two decimals.

    Clearing it is a separate, explicit act (``clear_max_discount``), so a blank or a missing
    value here is an error rather than a silent "no ceiling".
    """
    text = str(value).strip() if value is not None else ""
    try:
        pct = Decimal(text)
    except InvalidOperation:
        raise ValidationError("max_discount_pct must be a number from 0 to 100") from None
    if not pct.is_finite() or pct < 0 or pct > 100:
        raise ValidationError("max_discount_pct must be a number from 0 to 100")
    if pct != pct.quantize(Decimal("0.01")):
        raise ValidationError("max_discount_pct takes at most two decimal places")
    return pct.quantize(Decimal("0.01"))


def _clean_item_groups(value: object) -> list[str]:
    """Category ids this terminal serves (ERPNext `POS Item Group`); empty
    list = the tenant's whole catalog."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValidationError("item_group_ids must be a list")
    cleaned: list[str] = []
    for raw in value:
        try:
            group_id = str(UUID(str(raw)))
        except ValueError:
            raise ValidationError("each item_group_ids entry must be a UUID") from None
        if group_id not in cleaned:
            cleaned.append(group_id)
    return cleaned


class PosProfileService:
    """Profile CRUD and access grants."""

    # ------------------------------------------------------------ CRUD ----

    @staticmethod
    async def create(
        session: AsyncSession,
        tenant_id: UUID,
        *,
        name: str,
        code: str,
        warehouse_id: UUID,
        default_customer_id: UUID | None = None,
        allowed_payment_methods: object = None,
        require_customer: bool = False,
        default_payment_method: object = None,
        item_group_ids: object = None,
        max_discount_pct: object = None,
    ) -> PosProfile:
        from app.applications.apparel.modules.customers.service import CustomerService
        from app.applications.apparel.modules.inventory.service import InventoryService

        cleaned_code = _clean_code(code)
        # Fail with a sentence before the unique index does (§189 discipline).
        await InventoryService.get_warehouse(session, tenant_id, warehouse_id)
        if default_customer_id is not None:
            # Refuses a tombstoned/merged customer — never a fake id.
            await CustomerService.get(session, tenant_id, default_customer_id)

        cleaned_groups = _clean_item_groups(item_group_ids)
        if cleaned_groups:
            await PosProfileService._ensure_categories_exist(session, tenant_id, cleaned_groups)

        profile = PosProfile(
            tenant_id=tenant_id,
            name=str(name).strip() or cleaned_code,
            code=cleaned_code,
            warehouse_id=warehouse_id,
            default_customer_id=default_customer_id,
            allowed_payment_methods=_clean_methods(allowed_payment_methods),
            require_customer=bool(require_customer),
            default_payment_method=_clean_default_method(default_payment_method),
            item_group_ids=cleaned_groups,
            max_discount_pct=(
                None if max_discount_pct is None else _clean_max_discount(max_discount_pct)
            ),
        )
        session.add(profile)
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError:
            raise ConflictError(f"profile code '{cleaned_code}' already exists") from None
        return profile

    @staticmethod
    async def list_profiles(session: AsyncSession, tenant_id: UUID) -> list[PosProfile]:
        rows = (
            (
                await session.execute(
                    select(PosProfile)
                    .where(PosProfile.tenant_id == tenant_id)
                    .order_by(PosProfile.created_at.asc(), PosProfile.id.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def get(session: AsyncSession, tenant_id: UUID, profile_id: UUID) -> PosProfile:
        profile = (
            await session.execute(
                select(PosProfile).where(
                    PosProfile.tenant_id == tenant_id,
                    PosProfile.id == profile_id,
                )
            )
        ).scalar_one_or_none()
        if profile is None:
            raise NotFoundError(f"pos profile {profile_id} not found")
        return profile

    @staticmethod
    async def update(
        session: AsyncSession,
        tenant_id: UUID,
        profile_id: UUID,
        *,
        name: str | None = None,
        warehouse_id: UUID | None = None,
        default_customer_id: UUID | None = None,
        clear_default_customer: bool = False,
        allowed_payment_methods: object = None,
        require_customer: bool | None = None,
        is_active: bool | None = None,
        default_payment_method: object = None,
        item_group_ids: object = None,
        max_discount_pct: object = None,
        clear_max_discount: bool = False,
    ) -> PosProfile:
        from app.applications.apparel.modules.customers.service import CustomerService
        from app.applications.apparel.modules.inventory.service import InventoryService

        profile = await PosProfileService.get(session, tenant_id, profile_id)
        if name is not None:
            cleaned = str(name).strip()
            if not cleaned:
                raise ValidationError("name must not be blank")
            profile.name = cleaned
        if warehouse_id is not None:
            await InventoryService.get_warehouse(session, tenant_id, warehouse_id)
            # The till's own warehouse is what a sale draws from, so a profile cannot quietly
            # point somewhere else: moving a till's stock pool is a decision about that till.
            stranded = (
                await session.execute(
                    select(func.count())
                    .select_from(PosRegister)
                    .where(
                        PosRegister.tenant_id == tenant_id,
                        PosRegister.profile_id == profile.id,
                        PosRegister.warehouse_id != warehouse_id,
                    )
                )
            ).scalar_one()
            if stranded:
                raise ConflictError(
                    f"{stranded} register(s) on this profile sell from a different warehouse; "
                    "move or detach them first"
                )
            profile.warehouse_id = warehouse_id
        if clear_default_customer:
            # An explicit ``null``: the profile goes back to "no default customer".
            profile.default_customer_id = None
        elif default_customer_id is not None:
            await CustomerService.get(session, tenant_id, default_customer_id)
            profile.default_customer_id = default_customer_id
        if allowed_payment_methods is not None:
            profile.allowed_payment_methods = _clean_methods(allowed_payment_methods)
        if require_customer is not None:
            profile.require_customer = bool(require_customer)
        if default_payment_method is not None:
            profile.default_payment_method = _clean_default_method(default_payment_method)
        if clear_max_discount:
            # An explicit ``null``: the shop owner removes the ceiling.
            profile.max_discount_pct = None
        elif max_discount_pct is not None:
            profile.max_discount_pct = _clean_max_discount(max_discount_pct)
        if item_group_ids is not None:
            cleaned_groups = _clean_item_groups(item_group_ids)
            if cleaned_groups:
                await PosProfileService._ensure_categories_exist(session, tenant_id, cleaned_groups)
            profile.item_group_ids = cleaned_groups
        if is_active is not None:
            if not bool(is_active) and profile.is_active:
                # ERPNext `validate_disabled`: a terminal with a live shift
                # cannot be switched off from under the cashier holding it.
                open_session = (
                    await session.execute(
                        select(PosSession.id).where(
                            PosSession.tenant_id == tenant_id,
                            PosSession.profile_id == profile.id,
                            PosSession.status == "OPEN",
                        )
                    )
                ).scalar_one_or_none()
                if open_session is not None:
                    raise ConflictError(
                        "this profile has an open session; close it before disabling"
                    )
            profile.is_active = bool(is_active)
        await session.flush()
        return profile

    # --------------------------------------------------------- access -----

    @staticmethod
    async def grant_user(
        session: AsyncSession, tenant_id: UUID, profile_id: UUID, user_id: UUID
    ) -> PosProfileUser:
        await PosProfileService.get(session, tenant_id, profile_id)
        row = PosProfileUser(tenant_id=tenant_id, profile_id=profile_id, user_id=user_id)
        session.add(row)
        try:
            async with session.begin_nested():
                await session.flush()
        except IntegrityError:
            raise ConflictError("this user already operates this profile") from None
        return row

    @staticmethod
    async def revoke_user(
        session: AsyncSession, tenant_id: UUID, profile_id: UUID, user_id: UUID
    ) -> None:
        row = (
            await session.execute(
                select(PosProfileUser).where(
                    PosProfileUser.tenant_id == tenant_id,
                    PosProfileUser.profile_id == profile_id,
                    PosProfileUser.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFoundError("this user does not operate this profile")
        await session.delete(row)

    @staticmethod
    async def list_users(
        session: AsyncSession, tenant_id: UUID, profile_id: UUID
    ) -> list[PosProfileUser]:
        rows = (
            (
                await session.execute(
                    select(PosProfileUser)
                    .where(
                        PosProfileUser.tenant_id == tenant_id,
                        PosProfileUser.profile_id == profile_id,
                    )
                    .order_by(PosProfileUser.created_at.asc(), PosProfileUser.id.asc())
                )
            )
            .scalars()
            .all()
        )
        return list(rows)

    @staticmethod
    async def can_operate(
        session: AsyncSession, tenant_id: UUID, profile_id: UUID, user_id: UUID
    ) -> bool:
        """A predicate that returns, never raises (AGENT_BRIEF §6).

        A profile with NO grants is open to any ``orders:write`` holder — the
        router's permission gate is the only gate for an ungranted profile. The
        moment one user is granted, the profile is restricted to its grantees.
        """
        granted = (
            await session.execute(
                select(func.count())
                .select_from(PosProfileUser)
                .where(
                    PosProfileUser.tenant_id == tenant_id,
                    PosProfileUser.profile_id == profile_id,
                )
            )
        ).scalar_one()
        if granted == 0:
            return True
        return (
            await session.execute(
                select(PosProfileUser.id).where(
                    PosProfileUser.tenant_id == tenant_id,
                    PosProfileUser.profile_id == profile_id,
                    PosProfileUser.user_id == user_id,
                )
            )
        ).scalar_one_or_none() is not None

    @staticmethod
    async def _ensure_categories_exist(
        session: AsyncSession, tenant_id: UUID, group_ids: list[str]
    ) -> None:
        """A scoped terminal pointing at a missing category would silently
        serve an empty catalog — refuse the id, never the sale. The check
        rides the catalog's own service, never its tables."""
        from app.applications.apparel.modules.catalog.service import CatalogService

        ok = await CatalogService.categories_exist(session, tenant_id, [UUID(g) for g in group_ids])
        if not ok:
            raise ValidationError("item_group_ids contains a category this tenant does not have")

    # --------------------------------------------------------- policy -----
