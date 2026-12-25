"""Customer CRUD routes — list, search, 360, tags, notes, merge review."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import PlainTextResponse

from app.core.idempotency import (
    IfMatch,
    apply_etag,
    apply_versioned_update,
    parse_if_match,
)
from app.modules.applications.dependencies import workspace_gate
from app.modules.customers import schemas
from app.modules.customers.schemas import (
    AddressBody,
    ArchiveBody,
    CustomerCreate,
    CustomerProfileBody,
    CustomerUpdate,
    ImportBody,
    NoteBody,
    TagBody,
)
from app.modules.customers.service import CustomerService, redacted_customer_extra
from app.modules.customers.timeline import Customer360Service
from app.modules.errors import NotFoundError, PermissionDeniedError
from app.modules.identity.deps import TenantContext, get_tenant_ctx

from ._deps import (
    ReadCtx,
    WriteCtx,
    _canonicalize_contact_fields,
    _customer_summary,
)


def _require_pii_write(ctx, what: str) -> None:
    if "pii:read" not in ctx.permission_codes:
        raise PermissionDeniedError(
            f"missing permission: pii:read (cannot change {what} you cannot see)"
        )


async def _attach_extras(ctx, customer) -> None:
    extras = await CustomerService.page_extras(ctx.session, ctx.tenant_id, [customer.id])
    customer._page_extras = extras.get(customer.id)


async def _customers_gate(ctx: TenantContext = Depends(get_tenant_ctx)):
    """The customer engagement product is licensed, installed and active here."""
    return await workspace_gate("customer.engagement", ctx)


# The gate is on the business router only. The platform_router next door (settings,
# invitations, integrations) stays reachable on purpose: a workspace that has not
# bought customer engagement still has to open settings to see what it can buy.
router = APIRouter(tags=["customers"], dependencies=[Depends(_customers_gate)])

# Query params are declared `Annotated[type, Query(...)] = <value>`, never
# `name: type = Query(...)` — see the parameter-declaration rule in
# app/modules/analytics/router.py and the full-app gate in
# tests/test_route_parameter_declarations.py.


def _encode_customer_cursor(sort: str, row) -> str:
    extras = getattr(row, "_page_extras", None) or {}
    value = (
        str(row.lifetime_value)
        if sort == "ltv_desc"
        else row.name
        if sort == "name_asc"
        else str(extras.get("account_balance", "0"))
        if sort == "balance_desc"
        else (extras.get("nearest_due_date") or "9999-12-31")
        if sort == "due_asc"
        else row.created_at.isoformat()
    )
    payload = json.dumps(
        {"sort": sort, "value": value, "id": str(row.id)},
        separators=(",", ":"),
        sort_keys=True,
    )
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def _decode_customer_cursor(cursor: str, sort: str):
    """(before_created_at, before_value, before_id) for the requested sort.

    A cursor minted under another sort is refused, not silently applied to a
    different ordering (that repeats/skips rows). Legacy cursors carrying
    only ``created_at`` + ``id`` still decode for the default newest sort.
    """
    from app.core.errors import InvalidCursorError

    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
        row_id = UUID(str(payload["id"]))
        cursor_sort = payload.get("sort", "newest")
        if cursor_sort != sort:
            raise InvalidCursorError(details={"cursor": cursor[:128]})
        if sort == "newest":
            raw = payload.get("value") or payload.get("created_at")
            return datetime.fromisoformat(str(raw)), None, row_id
        return None, str(payload["value"]), row_id
    except InvalidCursorError:
        raise
    except (binascii.Error, UnicodeDecodeError, KeyError, TypeError, ValueError) as exc:
        raise InvalidCursorError(details={"cursor": cursor[:128]}) from exc


@router.get("/customers", response_model=schemas.CustomerList)
async def list_customers(
    ctx: ReadCtx,
    search: str | None = None,
    tag: str | None = None,
    segment: str | None = None,
    sort: str = "newest",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """One page plus whole-book summary aggregates (B-04).

    ``segment`` (all|vip|active|blocked|has_phone) and ``sort``
    (newest|ltv_desc|name_asc) run in SQL over the whole book; the summary
    is computed over every live customer regardless of page/search, so the
    headline numbers are totals in fact, not sums of the loaded rows.
    """
    before_created_at = before_value = before_id = None
    if cursor:
        before_created_at, before_value, before_id = _decode_customer_cursor(cursor, sort)
    rows = await CustomerService.list_customers(
        ctx.session,
        ctx.tenant_id,
        search=search,
        tag=tag,
        segment=segment,
        sort=sort,
        limit=limit + 1,
        before_created_at=before_created_at,
        before_id=before_id,
        before_value=before_value,
        may_search_contact="pii:read" in ctx.permission_codes,
    )
    page = rows[:limit]
    extras = await CustomerService.page_extras(ctx.session, ctx.tenant_id, [c.id for c in page])
    for customer in page:
        customer._page_extras = extras.get(customer.id)
    next_cursor = _encode_customer_cursor(sort, page[-1]) if len(rows) > limit and page else None
    # Whole-book summary only on the first page: it scans the book
    # (ledger/installments/orders segments), and a cursor page's caller
    # already holds it — recomputing it per load-more taxed every scroll
    # (perf majors 2026-12-25). Schema already allows summary=null.
    summary = (
        await CustomerService.summary_stats(ctx.session, ctx.tenant_id) if cursor is None else None
    )
    return {
        "items": [_customer_summary(c, permission_codes=ctx.permission_codes) for c in page],
        "next_cursor": next_cursor,
        "summary": summary,
    }


@router.post("/customers", status_code=201, response_model=schemas.CustomerSummary)
async def create_customer(body: CustomerCreate, ctx: WriteCtx, response: Response):
    """S-01: register a customer before selling to them.

    The only way a row used to appear was implicitly, from a till sale carrying
    a phone number — so an owner who wanted a regular in the book, and a credit
    account opened against them, got 405 from this path. ``customers:write``,
    the same gate as every other human write in this module.

    Refusals are the service's, not invented here: a number another live
    customer already holds is 409 (never a second row for the same person, the
    rule the CSV intake already enforces), and a number that cannot be
    canonicalised is 400 rather than a fabricated ``+…``.
    """
    customer = await CustomerService.create_customer(
        ctx.session,
        ctx.tenant_id,
        name=body.name,
        phone=body.phone,
        email=body.email,
        locale=body.locale,
    )
    response.headers["Location"] = f"/api/v1/customers/{customer.id}"
    return _customer_summary(customer, permission_codes=ctx.permission_codes)


@router.get("/customers/lookup", response_model=schemas.CustomerSummary)
async def lookup_customer_by_phone(
    ctx: ReadCtx,
    phone: Annotated[str, Query(min_length=3, max_length=31)],
):
    """S-02: the ONE customer holding this number, or 404.

    Registered BEFORE ``/customers/{customer_id}`` — a literal path under that
    route name would be swallowed by the UUID parameter (422).

    The list's ``search=`` is a fuzzy, paginated thing: a client that takes its
    first item to open a credit account can land on the wrong person when a
    name or a partial number matches first. This answers exactly one row, with
    the Egyptian spellings (``+20``/``0020``/leading zero, spaces, dashes)
    resolved to the same number, and 404 when nobody holds it — so "who is this
    number" has a single, checkable answer.
    """
    customer = await CustomerService.find_by_phone(ctx.session, ctx.tenant_id, phone)
    if customer is None:
        raise NotFoundError(f"no customer holds the phone number '{phone}'")
    await _attach_extras(ctx, customer)
    return _customer_summary(customer, permission_codes=ctx.permission_codes)


def _identity_out(identity, *, reveal_pii: bool = False) -> dict:
    """An identity plus what its channel told us about the person (Instagram profile).

    §146: the handle (external_id / username) reaches the person, so it
    is withheld without pii:read exactly like phone/email on the list;
    the channel itself stays visible.
    """
    extra = identity.extra if isinstance(getattr(identity, "extra", None), dict) else {}
    out = {
        "id": str(identity.id),
        "channel": identity.channel,
        "external_id": identity.external_id if reveal_pii else None,
    }
    for key, kind in (
        ("username", str),
        ("verified", bool),
        ("follower_count", int),
        ("follows_you", bool),
        ("you_follow", bool),
    ):
        if key == "username" and not reveal_pii:
            continue
        value = extra.get(key)
        if isinstance(value, kind) and not (kind is int and isinstance(value, bool)):
            out[key] = value
    return out


@router.get(
    "/customers/merge-candidates",
    response_model=list[schemas.MergeCandidateOut],
)
async def list_merge_candidates(
    ctx: ReadCtx,
    status: Annotated[str, Query(max_length=15)] = "pending",
):
    """The identity-merge review queue: duplicate pairs awaiting a human.

    Phone/email/handles are masked unless the caller holds ``pii:read``
    (§146) — the review judges channels, counts and evidence, and only a
    PII holder sees the raw values the pair matched on.
    """
    from app.modules.customers.service import IdentityMergeService

    return await IdentityMergeService.list_candidates(
        ctx.session,
        ctx.tenant_id,
        status=status,
        reveal_pii="pii:read" in ctx.permission_codes,
    )


@router.post("/customers/merge-candidates/detect", response_model=schemas.MergeDetectOut)
async def detect_merge_candidates(ctx: WriteCtx):
    """Queue deterministic duplicate pairs (same email / phone-as-identity /
    same name + phone suffix). Detection never merges: a human decides."""
    from app.modules.customers.service import IdentityMergeService

    return await IdentityMergeService.detect_candidates(ctx.session, ctx.tenant_id)


@router.post(
    "/customers/merge-candidates/{candidate_id}/resolve",
    response_model=schemas.MergeCandidateResolved,
)
async def resolve_merge_candidate(
    candidate_id: UUID,
    body: schemas.MergeCandidateDecision,
    ctx: WriteCtx,
):
    from app.modules.customers.service import IdentityMergeService

    candidate = await IdentityMergeService.resolve_merge_candidate(
        ctx.session,
        ctx.tenant_id,
        candidate_id=candidate_id,
        decision=body.decision,
        canonical_customer_id=body.canonical_customer_id,
        decided_by_user_id=ctx.user.id,
        permission_codes=ctx.permission_codes,
    )
    return {"id": str(candidate.id), "status": candidate.status}


@router.get("/customers/merge-events", response_model=list[schemas.MergeEventOut])
async def list_merge_events(ctx: ReadCtx):
    """Executed merges, newest first — the audit trail behind undo."""
    from app.modules.customers.service import IdentityMergeService

    return await IdentityMergeService.list_merge_events(ctx.session, ctx.tenant_id)


@router.post(
    "/customers/merge-events/{merge_event_id}/undo",
    response_model=schemas.MergeUndoOut,
)
async def undo_merge(merge_event_id: UUID, ctx: WriteCtx):
    """Reverse one merge from its row snapshot (see services/merge.py)."""
    from app.modules.customers.service import IdentityMergeService

    return await IdentityMergeService.undo_merge(
        ctx.session,
        ctx.tenant_id,
        merge_event_id=merge_event_id,
        performed_by_user_id=ctx.user.id,
        permission_codes=ctx.permission_codes,
    )


@router.get("/customers/export.csv", response_class=PlainTextResponse)
async def export_customers(ctx: ReadCtx, segment: str | None = None, search: str | None = None):
    """The book as CSV. Contact columns need pii:read (export is how a list
    leaves the building); without it they export blank, never leaked."""
    from app.modules.customers.book_io import export_csv

    content = await export_csv(
        ctx.session,
        ctx.tenant_id,
        segment=segment,
        search=search,
        include_contacts="pii:read" in ctx.permission_codes,
    )
    return PlainTextResponse(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="customers.csv"'},
    )


@router.post("/customers/import", response_model=schemas.ImportReport)
async def import_customers(body: ImportBody, ctx: WriteCtx):
    """CSV import, dry-run first: the report names duplicates and bad rows
    by line before a single customer is written."""
    from app.modules.customers.book_io import import_customers as run_import

    return await run_import(ctx.session, ctx.tenant_id, body.content, dry_run=body.dry_run)


@router.get("/customers/{customer_id}", response_model=schemas.CustomerDetail)
async def get_customer(ctx: ReadCtx, customer_id: UUID, response: Response):
    """One customer's profile. §146 applies here exactly as on the list,
    export and merge review: without pii:read the phone/email, identity
    handles, addresses and internal notes are withheld (pii_redacted
    tells the client to say "hidden", not "none")."""
    reveal_pii = "pii:read" in ctx.permission_codes
    customer = await CustomerService.get(ctx.session, ctx.tenant_id, customer_id)
    tags = await CustomerService.list_tags(ctx.session, ctx.tenant_id, customer_id)
    identities = await CustomerService.list_identities(ctx.session, ctx.tenant_id, customer_id)
    addresses = await CustomerService.list_addresses(ctx.session, ctx.tenant_id, customer_id)
    notes = await CustomerService.list_notes(ctx.session, ctx.tenant_id, customer_id)
    # G-15: the row's version is the concurrency token. It is exposed in the body
    # AND as a strong ETag so a client can send it back as If-Match on a write.
    apply_etag(response, customer.version)
    return {
        "id": str(customer.id),
        "name": customer.name,
        "phone": customer.phone if reveal_pii else None,
        "email": customer.email if reveal_pii else None,
        "pii_redacted": not reveal_pii,
        "locale": customer.locale,
        "version": customer.version,
        "lifetime_value": str(customer.lifetime_value),
        "is_blocked": bool(customer.is_blocked),
        "extra": (customer.extra or {}) if reveal_pii else redacted_customer_extra(customer.extra),
        "deleted_at": customer.deleted_at.isoformat() if customer.deleted_at else None,
        "created_at": customer.created_at.isoformat() if customer.created_at else None,
        "updated_at": customer.updated_at.isoformat() if customer.updated_at else None,
        "tags": [{"id": str(t.id), "name": t.name, "color": t.color} for t in tags],
        "identities": [_identity_out(i, reveal_pii=reveal_pii) for i in identities],
        "addresses": [
            {
                "id": str(a.id),
                "label": a.label,
                "line1": a.line1,
                "line2": a.line2,
                "city": a.city,
                "region": a.region,
                "postal_code": a.postal_code,
                "country": a.country,
                "is_default": a.is_default,
            }
            for a in addresses
        ]
        if reveal_pii
        else [],
        "notes": [
            {
                "id": str(n.id),
                "body": n.body,
                "author_user_id": str(n.author_user_id) if n.author_user_id else None,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in notes
        ]
        if reveal_pii
        else [],
    }


@router.get("/customers/{customer_id}/360", response_model=schemas.Customer360)
async def get_customer_360(
    ctx: ReadCtx,
    customer_id: UUID,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    timeline_limit: Annotated[int, Query(ge=1, le=200)] = 60,
    orders_offset: Annotated[int, Query(ge=0)] = 0,
    returns_offset: Annotated[int, Query(ge=0)] = 0,
):
    """Spec W5: one composed record — profile, orders, payments, conversations,
    tasks and a merged timeline, so the record page needs a single round trip.

    §146 redaction follows the caller's pii:read grant, and orders /
    returns page by offset: "load older" must walk past 100 rows, not
    ask for a limit this route refuses."""
    return await Customer360Service.build(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        limit=limit,
        timeline_limit=timeline_limit,
        reveal_pii="pii:read" in ctx.permission_codes,
        orders_offset=orders_offset,
        returns_offset=returns_offset,
    )


@router.get(
    "/customers/{customer_id}/refusal-history",
    response_model=schemas.CustomerRefusalHistory,
)
async def get_customer_refusal_history(ctx: ReadCtx, customer_id: UUID):
    """COD door-refusal history (full/partial, 180-day warning policy).

    The inbox create-order form reads this before booking another COD
    parcel for a customer who keeps turning parcels away; the same
    facts ride the 360 profile. No PII beyond order numbers."""
    await CustomerService.get(ctx.session, ctx.tenant_id, customer_id)
    return await CustomerService.refusal_history(ctx.session, ctx.tenant_id, customer_id)


@router.patch("/customers/{customer_id}", response_model=schemas.CustomerSummary)
async def update_customer(
    customer_id: UUID,
    body: CustomerUpdate,
    ctx: WriteCtx,
    response: Response,
    if_match: IfMatch = None,
):
    fields = body.model_dump(exclude_unset=True)
    if "pii:read" not in ctx.permission_codes and fields.keys() & {
        "phone",
        "email",
        "extra",
    }:
        # Write-blind: replacing contact data (or the whole extra bag,
        # birthday included) the caller cannot see destroys the real
        # values. Name/locale stay writable.
        raise PermissionDeniedError(
            "missing permission: pii:read (cannot replace contact data you cannot see)"
        )
    if parse_if_match(if_match) is None:
        # No If-Match (or `*`): unconditional, exactly as before. A malformed
        # value still fails here with a 400 rather than being ignored.
        customer = await CustomerService.update_customer(
            ctx.session, ctx.tenant_id, customer_id, **fields
        )
    else:
        # Conditional: the DATABASE decides. ONE UPDATE ... WHERE id AND version
        # is the write, so two writers holding the same valid ETag cannot both
        # win — a Python read-then-write could be clobbered in between. A stale
        # version matches no row and apply_versioned_update raises ConflictError
        # (409), leaving the row untouched.
        customer = await CustomerService.get(ctx.session, ctx.tenant_id, customer_id)
        # M12: this branch is the one write path that bypasses the service, so
        # the contact fields are canonicalized here before they hit the columns.
        await apply_versioned_update(
            ctx.session, customer, if_match, _canonicalize_contact_fields(fields)
        )
    # The version AFTER the write, so a client can chain its next edit.
    apply_etag(response, customer.version)
    await _attach_extras(ctx, customer)
    return _customer_summary(customer, permission_codes=ctx.permission_codes)


@router.post("/customers/{customer_id}/block", response_model=schemas.BlockState)
async def block_customer(customer_id: UUID, ctx: WriteCtx):
    customer = await CustomerService.set_blocked(
        ctx.session, ctx.tenant_id, customer_id, blocked=True
    )
    return {"id": str(customer.id), "is_blocked": bool(customer.is_blocked)}


@router.post("/customers/{customer_id}/unblock", response_model=schemas.BlockState)
async def unblock_customer(customer_id: UUID, ctx: WriteCtx):
    customer = await CustomerService.set_blocked(
        ctx.session, ctx.tenant_id, customer_id, blocked=False
    )
    return {"id": str(customer.id), "is_blocked": bool(customer.is_blocked)}


@router.post("/customers/{customer_id}/archive", response_model=schemas.Archived)
async def archive_customer(
    customer_id: UUID,
    ctx: WriteCtx,
    body: ArchiveBody | None = None,
):
    customer = await CustomerService.archive(
        ctx.session,
        ctx.tenant_id,
        customer_id,
        deleted_by=ctx.user.id,
        reason=body.reason if body else None,
    )
    return {"id": str(customer.id), "deleted_at": customer.deleted_at.isoformat()}


@router.get("/customers/{customer_id}/tags", response_model=list[schemas.TagOut])
async def list_customer_tags(ctx: ReadCtx, customer_id: UUID):
    tags = await CustomerService.list_tags(ctx.session, ctx.tenant_id, customer_id)
    return [{"id": str(t.id), "name": t.name, "color": t.color} for t in tags]


@router.post(
    "/customers/{customer_id}/tags",
    status_code=201,
    response_model=schemas.TagOut,
)
async def add_customer_tag(customer_id: UUID, body: TagBody, ctx: WriteCtx):
    from app.modules.errors import ValidationError

    name = body.name.strip()
    if not name:
        raise ValidationError("tag name must not be empty")
    tag = await CustomerService.add_tag(ctx.session, ctx.tenant_id, customer_id, name)
    return {"id": str(tag.id), "name": tag.name, "color": tag.color}


@router.delete(
    "/customers/{customer_id}/tags/{tag_name}",
    status_code=204,
)
async def remove_customer_tag(customer_id: UUID, tag_name: str, ctx: WriteCtx):
    await CustomerService.remove_tag(ctx.session, ctx.tenant_id, customer_id, tag_name)
    return Response(status_code=204)


@router.get("/customers/{customer_id}/notes", response_model=list[schemas.NoteOut])
async def list_customer_notes(ctx: ReadCtx, customer_id: UUID):
    """Internal staff notes — withheld without pii:read (§146), the same
    rule the profile and 360 now apply; this list was the side door."""
    if "pii:read" not in ctx.permission_codes:
        # Still 404 for a customer outside the tenant: an empty list for
        # a real customer, never a probe that skips existence.
        await CustomerService.get(ctx.session, ctx.tenant_id, customer_id)
        return []
    notes = await CustomerService.list_notes(ctx.session, ctx.tenant_id, customer_id)
    return [
        {
            "id": str(n.id),
            "body": n.body,
            "author_user_id": str(n.author_user_id) if n.author_user_id else None,
            "created_at": n.created_at.isoformat() if n.created_at else None,
        }
        for n in notes
    ]


@router.post(
    "/customers/{customer_id}/notes",
    status_code=201,
    response_model=schemas.NoteCreated,
)
async def add_customer_note(customer_id: UUID, body: NoteBody, ctx: WriteCtx):
    note = await CustomerService.add_note(
        ctx.session, ctx.tenant_id, customer_id, ctx.user.id, body.body
    )
    return {"id": str(note.id), "body": note.body}


@router.post("/customers/{customer_id}/unarchive", response_model=schemas.CustomerSummary)
async def unarchive_customer(customer_id: UUID, ctx: WriteCtx):
    customer = await CustomerService.unarchive(ctx.session, ctx.tenant_id, customer_id)
    await _attach_extras(ctx, customer)
    return _customer_summary(customer, permission_codes=ctx.permission_codes)


@router.post(
    "/customers/{customer_id}/addresses", status_code=201, response_model=schemas.AddressOut
)
async def add_customer_address(customer_id: UUID, body: AddressBody, ctx: WriteCtx):
    _require_pii_write(ctx, "addresses")
    address = await CustomerService.add_address(
        ctx.session, ctx.tenant_id, customer_id, **body.model_dump()
    )
    return {
        "id": str(address.id),
        "label": address.label,
        "line1": address.line1,
        "line2": address.line2,
        "city": address.city,
        "region": address.region,
        "postal_code": address.postal_code,
        "country": address.country,
        "is_default": address.is_default,
    }


@router.put("/customers/{customer_id}/addresses/{address_id}", response_model=schemas.AddressOut)
async def update_customer_address(
    customer_id: UUID, address_id: UUID, body: AddressBody, ctx: WriteCtx
):
    _require_pii_write(ctx, "addresses")
    address = await CustomerService.update_address(
        ctx.session, ctx.tenant_id, customer_id, address_id, **body.model_dump()
    )
    return {
        "id": str(address.id),
        "label": address.label,
        "line1": address.line1,
        "line2": address.line2,
        "city": address.city,
        "region": address.region,
        "postal_code": address.postal_code,
        "country": address.country,
        "is_default": address.is_default,
    }


@router.delete("/customers/{customer_id}/addresses/{address_id}", status_code=204)
async def delete_customer_address(customer_id: UUID, address_id: UUID, ctx: WriteCtx):
    _require_pii_write(ctx, "addresses")
    await CustomerService.delete_address(ctx.session, ctx.tenant_id, customer_id, address_id)
    return Response(status_code=204)


@router.put("/customers/{customer_id}/profile", response_model=schemas.CustomerSummary)
async def update_customer_profile(customer_id: UUID, body: CustomerProfileBody, ctx: WriteCtx):
    if "birthday" in body.model_dump(exclude_unset=True):
        # Setting or clearing a birthday the caller cannot read is
        # write-blind PII destruction; sizes/preferences stay open.
        _require_pii_write(ctx, "the birthday")
    customer = await CustomerService.update_profile(
        ctx.session, ctx.tenant_id, customer_id, body.model_dump(exclude_unset=True)
    )
    await _attach_extras(ctx, customer)
    return _customer_summary(customer, permission_codes=ctx.permission_codes)
