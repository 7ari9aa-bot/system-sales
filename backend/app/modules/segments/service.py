"""SEGMENTS domain — one shared entity for CRM/Marketing/Analytics/AI (§82).

A segment is a visual AST/DSL definition — never free SQL from the UI:

    {"all": [
        {"field": "orders_count", "op": "gt", "value": 3},
        {"field": "lifetime_value", "op": "gt", "value": 500},
        {"field": "source", "op": "eq", "value": "instagram"},
        {"since_days": 30}
    ]}

Supported combinator: all/any/not. Operators: eq, neq, gt, gte, lt, lte,
in, contains. Field whitelists prevent arbitrary column access.

Apparel/marketing fields (batch K): ``marketing_consent`` (value = channel
whose LATEST marketing consent is granted), ``channel`` (customer has an
identity on the channel), ``purchased_category`` (category name bought),
``purchased_size`` / ``purchased_colour`` (variant axis bought, Arabic and
English spellings folded via ``app.core.apparel_axes``). Purchases count
only live orders (not draft/cancelled/refunded, not tombstoned).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.apparel_axes import axis_keys, axis_value_variants
from app.core.db import Base, bind_tenant
from app.core.errors import ValidationError
from app.core.ids import uuid7
from app.core.model_kit import TenantMixin, TimestampMixin
from app.core.sql import like_pattern

_ALLOWED_FIELDS = {
    "orders_count",
    "lifetime_value",
    "last_purchase_days",
    "source",
    "is_blocked",
    "has_email",
    "has_phone",
    # Batch K apparel/marketing fields — EXISTS-shaped, see _exists_sql.
    "marketing_consent",
    "channel",
    "purchased_category",
    "purchased_size",
    "purchased_colour",
    "purchased_color",
}
_ALLOWED_OPS = {"eq", "neq", "gt", "gte", "lt", "lte", "in", "contains"}
#: EXISTS fields take a match value, not a comparable scalar: ordering ops
#: on them would be a lie, so the validator refuses them at the boundary.
_EXISTS_FIELDS = {
    "marketing_consent",
    "channel",
    "purchased_category",
    "purchased_size",
    "purchased_colour",
    "purchased_color",
}
_EXISTS_OPS = {"eq", "neq", "in", "contains"}
#: Channels a consent/identity leaf may name (facebook = messenger alias,
#: the same pairing the campaign consent door uses).
_SEGMENT_CHANNELS = {
    "whatsapp",
    "messenger",
    "facebook",
    "instagram",
    "telegram",
    "webchat",
    "email",
}


class Segment(TenantMixin, TimestampMixin, Base):
    __tablename__ = "segments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(255))
    definition: Mapped[dict] = mapped_column(JSONB)  # the DSL AST
    is_active: Mapped[bool] = mapped_column(default=True)
    # MUST be timezone-aware: the migration created this as timestamptz
    # (b2c3d4e5f6a7). A bare mapped_column() infers a NAIVE DateTime, so
    # assigning datetime.now(UTC) here made asyncpg fail at flush with
    # "can't subtract offset-naive and offset-aware datetimes" — and because
    # nothing called evaluate() until the job runner existed, the defect sat
    # latent. See tests/test_migrations.py for the guard that now catches the
    # whole class.
    last_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_count: Mapped[int | None] = mapped_column(nullable=True)

    __table_args__ = (Index("ix_segments_tenant_name", "tenant_id", "name"),)


def validate_dsl(node: Any) -> None:
    """Validate the DSL AST structure (whitelists, no SQL injection surface)."""
    if not isinstance(node, dict):
        raise ValidationError("segment DSL node must be an object")
    if "all" in node or "any" in node:
        key = "all" if "all" in node else "any"
        if not isinstance(node[key], list) or not node[key]:
            raise ValidationError(f"{key} must be a non-empty list")
        for child in node[key]:
            validate_dsl(child)
        extra = set(node) - {key}
        if extra:
            raise ValidationError(f"unexpected keys in combinator: {extra}")
        return
    if "not" in node:
        validate_dsl(node["not"])
        if set(node) - {"not"}:
            raise ValidationError("not must be the only key")
        return
    if "field" not in node or "op" not in node:
        raise ValidationError("condition requires field+op")
    if node["field"] not in _ALLOWED_FIELDS:
        raise ValidationError(f"field not allowed: {node['field']}")
    if node["op"] not in _ALLOWED_OPS:
        raise ValidationError(f"operator not allowed: {node['op']}")
    if "value" not in node:
        raise ValidationError("condition requires value")
    # An `in` with nothing in it is not "matches nobody": it compiles to
    # `(... IN ())`, which PostgreSQL rejects as a syntax error. The whitelist
    # validator is the documented 400 boundary (§82: "an invalid definition is
    # rejected by the whitelist compiler as a ValidationError, never a 500"),
    # so the empty list has to be refused HERE — before the compiler, before
    # the bind, before the database.
    if node["op"] == "in" and isinstance(node["value"], list) and not node["value"]:
        raise ValidationError("`in` requires at least one value")
    if node["field"] in _EXISTS_FIELDS:
        if node["op"] not in _EXISTS_OPS:
            raise ValidationError(f"operator {node['op']} is not allowed for field {node['field']}")
        values = node["value"] if isinstance(node["value"], list) else [node["value"]]
        if node["op"] != "in" and isinstance(node["value"], list):
            raise ValidationError(f"{node['field']} {node['op']} takes one value, not a list")
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ValidationError(f"{node['field']} value must be non-empty text")
        if node["field"] in ("marketing_consent", "channel"):
            if node["op"] == "contains":
                raise ValidationError(f"contains is not allowed for field {node['field']}")
            for value in values:
                if value.strip().lower() not in _SEGMENT_CHANNELS:
                    raise ValidationError(f"unknown channel: {value!r}")


def _field_sql(field: str) -> str:
    """Whitelisted field → SQL expression against customers + aggregates."""
    mapping = {
        "orders_count": (
            "COALESCE((SELECT count(*) FROM orders o WHERE o.customer_id = customers.id), 0)"
        ),
        "lifetime_value": "customers.lifetime_value",
        "last_purchase_days": (
            "EXTRACT(day FROM now() - COALESCE("
            "(SELECT max(o.placed_at) FROM orders o "
            "WHERE o.customer_id = customers.id), now() - interval '9999 days'))"
        ),
        "source": (
            "COALESCE((SELECT t.source FROM touchpoints t "
            "WHERE t.customer_id = customers.id "
            "ORDER BY t.created_at DESC LIMIT 1), 'direct')"
        ),
        "is_blocked": "customers.is_blocked",
        "has_email": "(customers.email IS NOT NULL)",
        "has_phone": "(customers.phone IS NOT NULL)",
    }
    if field not in mapping:
        raise ValidationError(f"field not allowed: {field}")
    return mapping[field]


def _channel_aliases(channel: str) -> list[str]:
    channel = channel.strip().lower()
    return ["facebook", "messenger"] if channel in ("facebook", "messenger") else [channel]


def _exists_sql(field: str, op: str, value: object, params: dict) -> str:
    """EXISTS-shaped leaf (batch K): consent / channel / purchased apparel.

    ``eq``/``in``/``contains`` assert a matching row exists; ``neq`` asserts
    none does — so "never bought size L" is the exact complement of "bought
    size L", never a NULL-comparison accident. Every value is a bind param;
    axis keys come from the apparel_axes whitelist, never from the DSL.
    Tenant predicates ride on every joined table in addition to RLS (the
    synthetic-row prospective path has no rows for its id, so these fields
    read false there, exactly as a just-created customer would).
    """
    values = value if isinstance(value, list) else [value]

    def bind(item: object) -> str:
        name = f"p{len(params)}"
        params[name] = item
        return f":{name}"

    if field == "marketing_consent":
        channels: list[str] = []
        for item in values:
            channels.extend(_channel_aliases(str(item)))
        marks = ", ".join(bind(c) for c in sorted(set(channels)))
        # Latest decision per channel wins; an exact tie reads revoked —
        # the same ledger rule the campaign preview and send door enforce.
        sql = (
            "EXISTS (SELECT 1 FROM ("
            "SELECT DISTINCT ON (c.channel) c.channel, c.status FROM consents c "
            "WHERE c.tenant_id = customers.tenant_id AND c.customer_id = customers.id "
            f"AND c.purpose = 'marketing' AND c.channel IN ({marks}) "
            "ORDER BY c.channel, "
            "GREATEST(c.captured_at, COALESCE(c.revoked_at, c.captured_at)) DESC, "
            "(c.status = 'revoked') DESC"
            ") latest WHERE latest.status = 'granted')"
        )
    elif field == "channel":
        channels = []
        for item in values:
            channels.extend(_channel_aliases(str(item)))
        marks = ", ".join(bind(c) for c in sorted(set(channels)))
        sql = (
            "EXISTS (SELECT 1 FROM customer_identities ci "
            "WHERE ci.tenant_id = customers.tenant_id AND ci.customer_id = customers.id "
            f"AND ci.channel IN ({marks}))"
        )
    else:
        purchase_joins = (
            "FROM orders o "
            "JOIN order_items oi ON oi.order_id = o.id AND oi.tenant_id = o.tenant_id "
            "JOIN product_variants v ON v.id = oi.variant_id AND v.tenant_id = o.tenant_id "
        )
        purchase_where = (
            "WHERE o.tenant_id = customers.tenant_id AND o.customer_id = customers.id "
            "AND o.deleted_at IS NULL "
            "AND o.status NOT IN ('draft', 'cancelled', 'refunded') "
        )
        if field == "purchased_category":
            if op == "contains":
                cond = " OR ".join(
                    "cat.name ILIKE " + bind(like_pattern(str(item))) + " ESCAPE '\\'"
                    for item in values
                )
            else:
                marks = ", ".join(bind(str(item).strip().lower()) for item in values)
                cond = f"lower(cat.name) IN ({marks})"
            sql = (
                "EXISTS (SELECT 1 "
                + purchase_joins
                + "JOIN products pr ON pr.id = v.product_id AND pr.tenant_id = o.tenant_id "
                "JOIN categories cat ON cat.id = pr.category_id "
                "AND cat.tenant_id = o.tenant_id " + purchase_where + "AND (" + cond + "))"
            )
        else:
            axis = "size" if field == "purchased_size" else "color"
            axis_exprs = [f"lower(trim(v.option_values->>'{k}'))" for k in axis_keys(axis)]
            if op == "contains":
                cond = " OR ".join(
                    f"{expr} ILIKE "
                    + bind(like_pattern(str(item).strip().lower()))
                    + " ESCAPE '\\'"
                    for item in values
                    for expr in axis_exprs
                )
            else:
                spellings: set[str] = set()
                for item in values:
                    spellings.update(axis_value_variants(axis, item))
                marks = ", ".join(bind(sp) for sp in sorted(spellings))
                cond = " OR ".join(f"{expr} IN ({marks})" for expr in axis_exprs)
            sql = "EXISTS (SELECT 1 " + purchase_joins + purchase_where + "AND (" + cond + "))"
    return f"(NOT {sql})" if op == "neq" else f"({sql})"


def _compile_where(node: dict, params: dict) -> str:
    """Compile the DSL into a WHERE fragment with monotonic bind params.

    §M2: param names are minted sequentially (p0, p1, …) so two conditions on
    the same field can never collide and flip each other's values.
    """
    if "all" in node or "any" in node:
        joiner = " AND " if "all" in node else " OR "
        parts = [_compile_where(child, params) for child in node["all" if "all" in node else "any"]]
        return "(" + joiner.join(parts) + ")"
    if "not" in node:
        return "(NOT " + _compile_where(node["not"], params) + ")"

    # leaf condition
    if node["field"] in _EXISTS_FIELDS:
        return _exists_sql(node["field"], node["op"], node["value"], params)
    field_sql = _field_sql(node["field"])
    op = node["op"]
    value = node["value"]
    # `key` is this leaf's parameter name — and, for `in`, the PREFIX of one
    # name per element. It is only bound when the SQL actually names it:
    # binding the leaf value unconditionally used to mint a `p1` holding the
    # whole list beside `p1_0`/`p1_1`, and `p1` appeared in no placeholder, so
    # asyncpg never received it (see ``Compiled.positiontup``, which is exactly
    # the argument list the driver call sends). A parameter that is computed,
    # "bound", and then dropped is a lie about what the database compared.
    key = f"p{len(params)}"

    ops = {"eq": "=", "neq": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
    if op == "in":
        values = value if isinstance(value, list) else [value]
        if not values:
            # validate_dsl refuses this on every service path; this guard is
            # for the direct caller, because `(x IN ())` is a syntax error.
            raise ValidationError("`in` requires at least one value")
        marks = []
        for i, item in enumerate(values):
            item_key = f"{key}_{i}"
            params[item_key] = item
            marks.append(f":{item_key}")
        return f"({field_sql} IN ({', '.join(marks)}))"
    if op == "contains":
        # A rule's value arrives from JSON and the validator checks it exists,
        # not that it is text; `contains 5` means the substring "5".
        params[key] = like_pattern(str(value))
        return f"({field_sql} ILIKE :{key} ESCAPE '\\')"
    params[key] = value
    return f"({field_sql} {ops[op]} :{key})"


class SegmentService:
    @staticmethod
    async def create(
        session: AsyncSession, tenant_id: uuid.UUID, *, name: str, definition: dict
    ) -> Segment:
        validate_dsl(definition)
        segment = Segment(tenant_id=tenant_id, name=name, definition=definition)
        session.add(segment)
        await session.flush()
        return segment

    @staticmethod
    async def evaluate(
        session: AsyncSession, tenant_id: uuid.UUID, segment: Segment
    ) -> list[uuid.UUID]:
        """Evaluate the DSL against customers; returns matching customer ids.

        Runs under the caller's tenant GUC (RLS scopes customers).
        """
        validate_dsl(segment.definition)
        params: dict = {"t": tenant_id}
        where = _compile_where(segment.definition, params)
        # inject since_days filter as relative date if used
        sql = f"SELECT id FROM customers WHERE tenant_id = :t AND deleted_at IS NULL AND {where}"
        await bind_tenant(session, tenant_id)
        rows = (await session.execute(text(sql), params)).scalars().all()
        segment.last_evaluated_at = datetime.now(UTC)
        segment.last_count = len(rows)
        await session.flush()
        return list(rows)

    @staticmethod
    async def customer_in_segment(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        segment_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> bool:
        """Is this one customer in the segment right now?

        The same DSL compile as :meth:`evaluate`, narrowed to one customer,
        so an eligibility check at the till never disagrees with the segment
        screen about who is in. A segment that no longer exists (or belongs
        to another shop) matches nobody — an offer pinned to it simply does
        not run, rather than the sale failing on a dangling pin.
        """
        segment = (
            await session.execute(
                select(Segment).where(Segment.tenant_id == tenant_id, Segment.id == segment_id)
            )
        ).scalar_one_or_none()
        if segment is None or not segment.is_active:
            return False
        validate_dsl(segment.definition)
        params: dict = {"t": tenant_id, "cid": customer_id}
        where = _compile_where(segment.definition, params)
        sql = (
            "SELECT 1 FROM customers WHERE tenant_id = :t AND id = :cid "
            f"AND deleted_at IS NULL AND {where}"
        )
        await bind_tenant(session, tenant_id)
        return (await session.execute(text(sql), params)).first() is not None

    @staticmethod
    async def prospective_customer_in_segment(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        segment_id: uuid.UUID,
        *,
        has_phone: bool,
    ) -> bool:
        """Would the customer a sale is about to create be in this segment?

        The till quote must judge the same person the sale will book — a
        typed phone that creates the customer at payment time — without
        writing that row on every quote. So the DSL is compiled by the same
        compiler and run against a synthetic ``customers`` row (a CTE
        shadowing the table) carrying exactly what a newly created customer
        holds: no orders, no lifetime value, no touchpoint (source
        ``direct``), not blocked, no email, and a phone only when the typed
        number will be stored. The aggregates in ``_field_sql`` read zero
        for the synthetic id, the way they will for the real row a moment
        after creation.
        """
        segment = (
            await session.execute(
                select(Segment).where(Segment.tenant_id == tenant_id, Segment.id == segment_id)
            )
        ).scalar_one_or_none()
        if segment is None or not segment.is_active:
            return False
        validate_dsl(segment.definition)
        params: dict = {
            "t": tenant_id,
            "cid": uuid.uuid4(),
            "phone": "+000000000000" if has_phone else None,
        }
        where = _compile_where(segment.definition, params)
        sql = (
            "WITH customers AS ("
            "SELECT CAST(:cid AS uuid) AS id, CAST(:t AS uuid) AS tenant_id, "
            "CAST(:phone AS text) AS phone, CAST(NULL AS text) AS email, "
            "false AS is_blocked, CAST(0 AS numeric) AS lifetime_value, "
            "CAST(NULL AS timestamptz) AS deleted_at) "
            "SELECT 1 FROM customers WHERE tenant_id = :t AND id = :cid "
            f"AND deleted_at IS NULL AND {where}"
        )
        await bind_tenant(session, tenant_id)
        return (await session.execute(text(sql), params)).first() is not None

    @staticmethod
    async def preview_audience(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        definition: dict,
        *,
        sample_limit: int = 0,
    ) -> dict:
        """Audience preview for an unsaved definition: size, a sample, and
        how many of the matched customers actually consented to marketing
        per channel — so a segment that matches 500 people nobody may
        message reads as exactly that before it is saved or blasted.
        Persists nothing (unlike evaluate, no last_count stamp)."""
        validate_dsl(definition)
        params: dict = {"t": tenant_id}
        where = _compile_where(definition, params)
        await bind_tenant(session, tenant_id)
        matched = (
            (
                await session.execute(
                    text(
                        "SELECT id FROM customers WHERE tenant_id = :t "
                        f"AND deleted_at IS NULL AND {where} ORDER BY id"
                    ),
                    params,
                )
            )
            .scalars()
            .all()
        )
        consented: dict[str, int] = {}
        if matched:
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT channel, count(*) AS n FROM (
                          SELECT DISTINCT ON (c.customer_id, c.channel)
                                 c.customer_id, c.channel, c.status
                            FROM consents c
                           WHERE c.tenant_id = :t
                             AND c.customer_id = ANY(CAST(:ids AS uuid[]))
                             AND c.purpose = 'marketing'
                           ORDER BY c.customer_id, c.channel,
                             GREATEST(c.captured_at,
                                      COALESCE(c.revoked_at, c.captured_at)) DESC,
                             (c.status = 'revoked') DESC
                        ) latest WHERE status = 'granted'
                        GROUP BY channel
                        """
                    ),
                    {"t": tenant_id, "ids": [str(c) for c in matched]},
                )
            ).mappings()
            consented = {row["channel"]: int(row["n"]) for row in rows}
        return {
            "count": len(matched),
            "sample": [str(c) for c in matched[:sample_limit]],
            "marketing_consented_by_channel": consented,
        }

    @staticmethod
    async def list_segment_customers(
        session: AsyncSession, tenant_id: uuid.UUID, segment_id: uuid.UUID
    ) -> list[uuid.UUID]:
        from sqlalchemy import select

        segment = (
            await session.execute(
                select(Segment).where(Segment.tenant_id == tenant_id, Segment.id == segment_id)
            )
        ).scalar_one_or_none()
        if segment is None:
            from app.core.errors import NotFoundError

            raise NotFoundError("segment not found")
        return await SegmentService.evaluate(session, tenant_id, segment)
