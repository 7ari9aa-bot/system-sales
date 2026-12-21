"""CUSTOMER_VALUE routes — store credit, gift cards, loyalty, RFM, consent centre.

Apparel-only rollout (HAMED, 2026-12-20): a non-apparel workspace gets the
same 404 as a surface that does not exist, exactly like Brand Marketing —
the vertical is judged first so the entitlement answer never leaks that
the surface exists. Reads require ``customers:read``; ordinary writes
``customers:write`` or ``orders:write`` (till redemption); money-creating
manager actions (issuing credit, issuing or voiding a gift card,
adjusting points, a no-receipt return) require ``pos:override``. No new
permission codes are invented.

Money schemas refuse a fraction of a cent and anything past the door's
cap at the edge (422), and every money door requires an idempotency key
the client keeps stable across retries of one attempt. Currency is the
tenant's own (§47) unless the caller states it — and then it must match.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, field_validator

from app.core.customer_value import is_reserved_client_idempotency_key
from app.core.verticals import resolve_tenant_vertical
from app.modules.applications.dependencies import workspace_gate
from app.modules.customer_value.service import (
    MAX_GIFT_CARD_AMOUNT,
    MAX_MOVEMENT_AMOUNT,
    MAX_NO_RECEIPT_CREDIT,
    MAX_POINTS_MOVEMENT,
    GiftCardService,
    LoyaltyService,
    NoReceiptReturnService,
    PreferenceService,
    RfmService,
    StoreCreditService,
)
from app.modules.identity.deps import TenantContext, get_tenant_ctx, require_permission


async def _apparel_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """Apparel vertical first (404), then retail core entitlement."""
    vertical = await resolve_tenant_vertical(
        ctx.session, ctx.tenant_id, getattr(ctx, "workspace_id", None)
    )
    if vertical != "apparel":
        raise HTTPException(status_code=404, detail="Not found")
    await workspace_gate("retail.core", ctx)


router = APIRouter(
    prefix="/customer-value", tags=["customer-value"], dependencies=[Depends(_apparel_gate)]
)

ReadCtx = Annotated[TenantContext, Depends(require_permission("customers:read"))]
WriteCtx = Annotated[TenantContext, Depends(require_permission("customers:write"))]
TillCtx = Annotated[TenantContext, Depends(require_permission("orders:write"))]
ManagerCtx = Annotated[TenantContext, Depends(require_permission("pos:override"))]

# --------------------------------------------------------------- schemas ----

Currency = Annotated[str | None, Field(default=None, pattern=r"^[A-Za-z]{3}$")]


def _client_key_not_reserved(key: str) -> str:
    # Internal movements write predictable keys (sys:loyalty-earn:{order}
    # and the bare legacy shapes) into the same unique column. A client
    # key in that namespace could poison an earn/clawback replay or
    # collide with a restore insert, so it is refused at the edge.
    if is_reserved_client_idempotency_key(key):
        raise ValueError("مفتاح منع التكرار هذا محجوز لحركات النظام الداخلية")
    return key


IdempotencyKey = Annotated[
    str, Field(min_length=8, max_length=127), AfterValidator(_client_key_not_reserved)
]
MovementAmount = Annotated[Decimal, Field(gt=0, le=MAX_MOVEMENT_AMOUNT, decimal_places=2)]
_CHANNEL_PATTERN = r"^(whatsapp|instagram|messenger|facebook|telegram|webchat|in_store|email|sms)$"
_PURPOSE_PATTERN = r"^(service_messages|marketing|ai_processing|analytics|personalization)$"


class CreditIssue(BaseModel):
    customer_id: uuid.UUID
    amount: MovementAmount
    currency: Currency = None
    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: IdempotencyKey


class CreditRedeem(BaseModel):
    customer_id: uuid.UUID
    order_id: uuid.UUID
    amount: MovementAmount
    currency: Currency = None
    idempotency_key: IdempotencyKey


class CreditAdjust(BaseModel):
    customer_id: uuid.UUID
    amount: Decimal = Field(ge=-MAX_MOVEMENT_AMOUNT, le=MAX_MOVEMENT_AMOUNT, decimal_places=2)
    currency: Currency = None
    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: IdempotencyKey


class GiftCardIssue(BaseModel):
    amount: Decimal = Field(gt=0, le=MAX_GIFT_CARD_AMOUNT, decimal_places=2)
    currency: Currency = None
    purchaser_customer_id: uuid.UUID | None = None
    recipient_customer_id: uuid.UUID | None = None
    recipient_name: str | None = Field(default=None, max_length=255)
    expires_at: AwareDatetime | None = None
    idempotency_key: IdempotencyKey

    @field_validator("expires_at")
    @classmethod
    def _expiry_must_be_future(cls, value: datetime | None) -> datetime | None:
        if value is not None and value <= datetime.now(UTC):
            raise ValueError("تاريخ انتهاء البطاقة يجب أن يكون في المستقبل")
        return value


class GiftCardCheck(BaseModel):
    code: str = Field(min_length=4, max_length=64)


class GiftCardRedeem(BaseModel):
    code: str = Field(min_length=4, max_length=64)
    order_id: uuid.UUID
    amount: MovementAmount
    idempotency_key: IdempotencyKey


class GiftCardVoid(BaseModel):
    reason: str = Field(min_length=1, max_length=255)


class LoyaltyProgramIn(BaseModel):
    currency: Currency = None
    enabled: bool
    points_per_currency_unit: Decimal = Field(gt=0, le=Decimal("1000"), decimal_places=4)
    points_per_credit_unit: int = Field(ge=1, le=1_000_000)
    min_redeem_points: int = Field(ge=1, le=MAX_POINTS_MOVEMENT)


class LoyaltyEarn(BaseModel):
    order_id: uuid.UUID


class LoyaltyAdjust(BaseModel):
    customer_id: uuid.UUID
    points: int = Field(ge=-MAX_POINTS_MOVEMENT, le=MAX_POINTS_MOVEMENT)
    reason: str = Field(min_length=1, max_length=255)
    idempotency_key: IdempotencyKey


class LoyaltyRedeem(BaseModel):
    customer_id: uuid.UUID
    points: int = Field(ge=1, le=MAX_POINTS_MOVEMENT)
    currency: Currency = None
    idempotency_key: IdempotencyKey


class PreferenceIn(BaseModel):
    preferred_size: str | None = Field(default=None, max_length=15)
    preferred_colors: list[Annotated[str, Field(max_length=63)]] = Field(
        default_factory=list, max_length=20
    )
    occasions: list[Annotated[str, Field(max_length=63)]] = Field(
        default_factory=list, max_length=20
    )


class ConsentGrantIn(BaseModel):
    channel: str = Field(pattern=_CHANNEL_PATTERN)
    purpose: str = Field(pattern=_PURPOSE_PATTERN)
    source: str | None = Field(default=None, max_length=63)


class ConsentRevokeIn(BaseModel):
    purpose: str = Field(pattern=_PURPOSE_PATTERN)
    channel: str | None = Field(default=None, pattern=_CHANNEL_PATTERN)


class NoReceiptReturnIn(BaseModel):
    customer_id: uuid.UUID
    item_description: str = Field(min_length=1, max_length=255)
    quantity: int = Field(default=1, ge=1, le=1000)
    condition: str = Field(default="sellable", pattern="^(sellable|damaged)$")
    credit_amount: Decimal = Field(gt=0, le=MAX_NO_RECEIPT_CREDIT, decimal_places=2)
    currency: Currency = None
    variant_id: uuid.UUID | None = None
    warehouse_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)
    idempotency_key: IdempotencyKey


# ----------------------------------------------------------------- dicts ----


def _credit_entry_dict(entry) -> dict:
    return {
        "id": str(entry.id),
        "customer_id": str(entry.customer_id),
        "kind": entry.kind,
        "amount": str(entry.amount),
        "balance_after": str(entry.balance_after),
        "currency": entry.currency,
        "reason": entry.reason,
        "reference_type": entry.reference_type,
        "reference_id": str(entry.reference_id) if entry.reference_id else None,
        "created_at": entry.created_at.isoformat(),
    }


def _gift_card_dict(card) -> dict:
    return {
        "id": str(card.id),
        "code_last4": card.code_last4,
        "initial_amount": str(card.initial_amount),
        "balance": str(card.balance),
        "currency": card.currency,
        "status": GiftCardService.effective_status(card),
        "purchaser_customer_id": (
            str(card.purchaser_customer_id) if card.purchaser_customer_id else None
        ),
        "recipient_customer_id": (
            str(card.recipient_customer_id) if card.recipient_customer_id else None
        ),
        "recipient_name": card.recipient_name,
        "expires_at": card.expires_at.isoformat() if card.expires_at else None,
        "created_at": card.created_at.isoformat(),
    }


def _loyalty_entry_dict(entry) -> dict:
    return {
        "id": str(entry.id),
        "customer_id": str(entry.customer_id),
        "kind": entry.kind,
        "points": entry.points,
        "balance_after": entry.balance_after,
        "reference_type": entry.reference_type,
        "reference_id": str(entry.reference_id) if entry.reference_id else None,
        "reason": entry.reason,
        "created_at": entry.created_at.isoformat(),
    }


def _program_dict(program) -> dict | None:
    if program is None:
        return None
    return {
        "currency": program.currency,
        "enabled": program.enabled,
        "points_per_currency_unit": str(program.points_per_currency_unit),
        "points_per_credit_unit": program.points_per_credit_unit,
        "min_redeem_points": program.min_redeem_points,
    }


def _currency(ctx: TenantContext, stated: str | None) -> str:
    """The stated currency, or the tenant's own from the request context."""
    return stated or ctx.currency


# ----------------------------------------------------------- store credit ----


@router.get("/store-credit/accounts")
async def list_credit_accounts(
    ctx: ReadCtx,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    accounts = await StoreCreditService.accounts(
        ctx.session, ctx.tenant_id, limit=limit, offset=offset
    )
    names = await StoreCreditService.account_names(
        ctx.session, ctx.tenant_id, [a.customer_id for a in accounts]
    )
    return {
        "accounts": [
            {
                "id": str(a.id),
                "customer_id": str(a.customer_id),
                "customer_name": names.get(a.customer_id, ""),
                "currency": a.currency,
                "balance": str(a.balance),
                "updated_at": a.updated_at.isoformat(),
            }
            for a in accounts
        ],
        "total_accounts": await StoreCreditService.account_count(ctx.session, ctx.tenant_id),
        "liability": await StoreCreditService.total_liability(ctx.session, ctx.tenant_id),
    }


@router.get("/store-credit/customers/{customer_id}")
async def customer_credit(
    ctx: ReadCtx,
    customer_id: uuid.UUID,
    currency: Annotated[str | None, Query(pattern=r"^[A-Za-z]{3}$")] = None,
):
    stated = _currency(ctx, currency)
    balance = await StoreCreditService.balance(ctx.session, ctx.tenant_id, customer_id, stated)
    entries = await StoreCreditService.entries(ctx.session, ctx.tenant_id, customer_id)
    return {
        "customer_id": str(customer_id),
        "currency": stated.upper(),
        "balance": str(balance),
        "entries": [_credit_entry_dict(e) for e in entries],
        "total_entries": await StoreCreditService.entry_count(
            ctx.session, ctx.tenant_id, customer_id
        ),
    }


@router.post("/store-credit/issue", status_code=201)
async def issue_credit(ctx: ManagerCtx, body: CreditIssue):
    entry = await StoreCreditService.move(
        ctx.session,
        ctx.tenant_id,
        customer_id=body.customer_id,
        kind="issue",
        amount=body.amount,
        currency=_currency(ctx, body.currency),
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _credit_entry_dict(entry)


@router.post("/store-credit/redeem", status_code=201)
async def redeem_credit(ctx: TillCtx, body: CreditRedeem):
    entry = await StoreCreditService.redeem(
        ctx.session,
        ctx.tenant_id,
        customer_id=body.customer_id,
        order_id=body.order_id,
        amount=body.amount,
        currency=_currency(ctx, body.currency),
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _credit_entry_dict(entry)


@router.post("/store-credit/adjust", status_code=201)
async def adjust_credit(ctx: ManagerCtx, body: CreditAdjust):
    entry = await StoreCreditService.move(
        ctx.session,
        ctx.tenant_id,
        customer_id=body.customer_id,
        kind="adjust",
        amount=body.amount,
        currency=_currency(ctx, body.currency),
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _credit_entry_dict(entry)


# -------------------------------------------------------------- gift cards ----


@router.get("/gift-cards")
async def list_gift_cards(
    ctx: ReadCtx,
    status: Annotated[str | None, Query(pattern="^(active|redeemed|void|expired)$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    cards = await GiftCardService.list_cards(
        ctx.session, ctx.tenant_id, status=status, limit=limit, offset=offset
    )
    return {
        "cards": [_gift_card_dict(c) for c in cards],
        "total_cards": await GiftCardService.card_count(ctx.session, ctx.tenant_id),
    }


@router.post("/gift-cards", status_code=201)
async def issue_gift_card(ctx: ManagerCtx, body: GiftCardIssue):
    """Issuing a card creates shop liability: a manager action, capped."""
    card, code = await GiftCardService.issue(
        ctx.session,
        ctx.tenant_id,
        amount=body.amount,
        currency=_currency(ctx, body.currency),
        purchaser_customer_id=body.purchaser_customer_id,
        recipient_customer_id=body.recipient_customer_id,
        recipient_name=body.recipient_name,
        expires_at=body.expires_at,
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    # The plaintext code exists only in the first response; a replay of
    # the same attempt returns the card without it.
    return {**_gift_card_dict(card), "code": code, "replayed": code is None}


@router.post("/gift-cards/check")
async def check_gift_card(ctx: TillCtx, body: GiftCardCheck):
    card = await GiftCardService.check(ctx.session, ctx.tenant_id, body.code)
    return _gift_card_dict(card)


@router.post("/gift-cards/redeem", status_code=201)
async def redeem_gift_card(ctx: TillCtx, body: GiftCardRedeem):
    entry = await GiftCardService.redeem(
        ctx.session,
        ctx.tenant_id,
        code=body.code,
        order_id=body.order_id,
        amount=body.amount,
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return {
        "id": str(entry.id),
        "gift_card_id": str(entry.gift_card_id),
        "amount": str(entry.amount),
        "balance_after": str(entry.balance_after),
        "currency": entry.currency,
        "order_id": str(entry.reference_id) if entry.reference_id else None,
        "created_at": entry.created_at.isoformat(),
    }


@router.post("/gift-cards/{card_id}/void")
async def void_gift_card(ctx: ManagerCtx, card_id: uuid.UUID, body: GiftCardVoid):
    card = await GiftCardService.void(
        ctx.session, ctx.tenant_id, card_id, reason=body.reason, actor_user_id=ctx.user.id
    )
    return _gift_card_dict(card)


# ----------------------------------------------------------------- loyalty ----


@router.get("/loyalty/program")
async def get_loyalty_program(
    ctx: ReadCtx,
    currency: Annotated[str | None, Query(pattern=r"^[A-Za-z]{3}$")] = None,
):
    program = await LoyaltyService.program(ctx.session, ctx.tenant_id, _currency(ctx, currency))
    return {"program": _program_dict(program)}


@router.put("/loyalty/program")
async def put_loyalty_program(ctx: ManagerCtx, body: LoyaltyProgramIn):
    program = await LoyaltyService.upsert_program(
        ctx.session,
        ctx.tenant_id,
        currency=_currency(ctx, body.currency),
        enabled=body.enabled,
        points_per_currency_unit=body.points_per_currency_unit,
        points_per_credit_unit=body.points_per_credit_unit,
        min_redeem_points=body.min_redeem_points,
        actor_user_id=ctx.user.id,
    )
    return {"program": _program_dict(program)}


@router.get("/loyalty/customers/{customer_id}")
async def customer_loyalty(ctx: ReadCtx, customer_id: uuid.UUID):
    account = await LoyaltyService.account(ctx.session, ctx.tenant_id, customer_id)
    entries = await LoyaltyService.entries(ctx.session, ctx.tenant_id, customer_id)
    return {
        "customer_id": str(customer_id),
        "points_balance": account.points_balance if account else 0,
        "lifetime_earned": account.lifetime_earned if account else 0,
        "lifetime_redeemed": account.lifetime_redeemed if account else 0,
        "entries": [_loyalty_entry_dict(e) for e in entries],
        "total_entries": await LoyaltyService.entry_count(ctx.session, ctx.tenant_id, customer_id),
    }


@router.post("/loyalty/earn", status_code=201)
async def earn_loyalty(ctx: TillCtx, body: LoyaltyEarn):
    entry = await LoyaltyService.earn_for_order(
        ctx.session, ctx.tenant_id, order_id=body.order_id, actor_user_id=ctx.user.id
    )
    return _loyalty_entry_dict(entry)


@router.post("/loyalty/adjust", status_code=201)
async def adjust_loyalty(ctx: ManagerCtx, body: LoyaltyAdjust):
    entry = await LoyaltyService.adjust(
        ctx.session,
        ctx.tenant_id,
        customer_id=body.customer_id,
        points=body.points,
        reason=body.reason,
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return _loyalty_entry_dict(entry)


@router.post("/loyalty/redeem", status_code=201)
async def redeem_loyalty(ctx: TillCtx, body: LoyaltyRedeem):
    loyalty_entry, credit_entry = await LoyaltyService.redeem_to_credit(
        ctx.session,
        ctx.tenant_id,
        customer_id=body.customer_id,
        points=body.points,
        currency=_currency(ctx, body.currency),
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return {
        "loyalty_entry": _loyalty_entry_dict(loyalty_entry),
        "store_credit_entry": _credit_entry_dict(credit_entry),
    }


# --------------------------------------------------------------------- RFM ----


@router.get("/rfm")
async def rfm(
    ctx: ReadCtx,
    days: Annotated[int, Query(ge=1, le=1825)] = 365,
    currency: Annotated[str | None, Query(pattern=r"^[A-Za-z]{3}$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    stated = _currency(ctx, currency)
    scored, segments, total_customers = await RfmService.scores(
        ctx.session, ctx.tenant_id, days=days, currency=stated, limit=limit
    )
    return {
        "days": days,
        "currency": stated.upper(),
        "total_customers": total_customers,
        "customers": [
            {
                "customer_id": str(s.customer_id),
                "customer_name": name,
                "recency_days": s.recency_days,
                "frequency": s.frequency,
                "monetary": str(s.monetary),
                "recency_score": s.recency_score,
                "frequency_score": s.frequency_score,
                "monetary_score": s.monetary_score,
                "segment": s.segment,
            }
            for s, name in scored
        ],
        "segments": segments,
    }


# ------------------------------------------------- consent centre + profile ----


def _consent_centre():
    from app.modules.privacy.service import LEDGER_PURPOSES, ConsentService

    return LEDGER_PURPOSES, ConsentService


@router.get("/consents/customers/{customer_id}")
async def consent_centre(ctx: ReadCtx, customer_id: uuid.UUID):
    """Every purpose with its latest state per channel — granted or not."""
    purposes, ConsentService = _consent_centre()
    latest = await ConsentService.latest_for_customer(ctx.session, ctx.tenant_id, customer_id)
    by_purpose: dict[str, list[dict]] = {purpose: [] for purpose in purposes}
    for row in latest:
        by_purpose.setdefault(row.purpose, []).append(
            {
                "id": str(row.id),
                "channel": row.channel,
                "status": row.status,
                "source": row.source,
                "captured_at": row.captured_at.isoformat(),
                "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
            }
        )
    preference = await PreferenceService.get(ctx.session, ctx.tenant_id, customer_id)
    return {
        "customer_id": str(customer_id),
        "purposes": [
            {
                "purpose": purpose,
                "granted": any(c["status"] == "granted" for c in channels),
                "channels": channels,
            }
            for purpose, channels in by_purpose.items()
        ],
        "preference": (
            {
                "preferred_size": preference.preferred_size,
                "preferred_colors": preference.preferred_colors,
                "occasions": preference.occasions,
                "updated_at": preference.updated_at.isoformat(),
            }
            if preference
            else None
        ),
    }


@router.post("/consents/customers/{customer_id}/grant", status_code=201)
async def grant_consent(ctx: WriteCtx, customer_id: uuid.UUID, body: ConsentGrantIn):
    _purposes, ConsentService = _consent_centre()
    consent = await ConsentService.grant(
        ctx.session,
        ctx.tenant_id,
        customer_id=customer_id,
        channel=body.channel,
        purpose=body.purpose,
        source=body.source or "consent_centre",
        proof={"recorded_by_user_id": str(ctx.user.id)},
    )
    return {
        "id": str(consent.id),
        "customer_id": str(consent.customer_id),
        "channel": consent.channel,
        "purpose": consent.purpose,
        "status": consent.status,
    }


@router.post("/consents/customers/{customer_id}/revoke")
async def revoke_consent(ctx: WriteCtx, customer_id: uuid.UUID, body: ConsentRevokeIn):
    _purposes, ConsentService = _consent_centre()
    had_preference = body.purpose == "personalization" and await PreferenceService.exists(
        ctx.session, ctx.tenant_id, customer_id
    )
    revoked = await ConsentService.revoke_purpose(
        ctx.session,
        ctx.tenant_id,
        customer_id=customer_id,
        purpose=body.purpose,
        channel=body.channel,
    )
    # The profile exists only under this consent; the revoke service
    # erases it when no granted channel remains.
    preference_erased = had_preference and not await PreferenceService.exists(
        ctx.session, ctx.tenant_id, customer_id
    )
    return {"revoked": revoked, "preference_erased": preference_erased}


@router.put("/preferences/customers/{customer_id}")
async def put_preference(ctx: WriteCtx, customer_id: uuid.UUID, body: PreferenceIn):
    preference = await PreferenceService.upsert(
        ctx.session,
        ctx.tenant_id,
        customer_id=customer_id,
        preferred_size=body.preferred_size,
        preferred_colors=[c.strip() for c in body.preferred_colors if c.strip()],
        occasions=[o.strip() for o in body.occasions if o.strip()],
        actor_user_id=ctx.user.id,
    )
    return {
        "customer_id": str(preference.customer_id),
        "preferred_size": preference.preferred_size,
        "preferred_colors": preference.preferred_colors,
        "occasions": preference.occasions,
        "updated_at": preference.updated_at.isoformat(),
    }


# ------------------------------------------------------- no-receipt returns ----


@router.get("/no-receipt-returns")
async def list_no_receipt_returns(
    ctx: ReadCtx,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows = await NoReceiptReturnService.list_returns(
        ctx.session, ctx.tenant_id, limit=limit, offset=offset
    )
    return {
        "returns": [
            {
                "id": str(r.id),
                "customer_id": str(r.customer_id),
                "item_description": r.item_description,
                "quantity": r.quantity,
                "condition": r.condition,
                "credit_amount": str(r.credit_amount),
                "currency": r.currency,
                "variant_id": str(r.variant_id) if r.variant_id else None,
                "warehouse_id": str(r.warehouse_id) if r.warehouse_id else None,
                "restocked": r.restocked,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.post("/no-receipt-returns", status_code=201)
async def create_no_receipt_return(ctx: ManagerCtx, body: NoReceiptReturnIn):
    record = await NoReceiptReturnService.create(
        ctx.session,
        ctx.tenant_id,
        customer_id=body.customer_id,
        item_description=body.item_description,
        quantity=body.quantity,
        condition=body.condition,
        credit_amount=body.credit_amount,
        currency=_currency(ctx, body.currency),
        variant_id=body.variant_id,
        warehouse_id=body.warehouse_id,
        note=body.note,
        idempotency_key=body.idempotency_key,
        actor_user_id=ctx.user.id,
    )
    return {
        "id": str(record.id),
        "customer_id": str(record.customer_id),
        "item_description": record.item_description,
        "quantity": record.quantity,
        "condition": record.condition,
        "credit_amount": str(record.credit_amount),
        "currency": record.currency,
        "variant_id": str(record.variant_id) if record.variant_id else None,
        "warehouse_id": str(record.warehouse_id) if record.warehouse_id else None,
        "restocked": record.restocked,
        "store_credit_entry_id": (
            str(record.store_credit_entry_id) if record.store_credit_entry_id else None
        ),
        "created_at": record.created_at.isoformat(),
    }
