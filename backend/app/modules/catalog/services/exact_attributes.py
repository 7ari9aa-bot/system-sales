"""Exact Attribute Engine — hard structured filters over the live catalogue.

This is the structured half of product search (HAMED, 2026-12-12: "BM25 +
PostgreSQL + Trigram وExact Attribute Engine"). The lexical half
(``app.core.search`` / the BM25-like re-ranker) finds candidates by words;
this engine answers the questions words cannot: this size, this colour,
this fabric, this brand, this category, at most this price, actually in
stock at this branch, this SKU, this barcode. Every condition here is a
HARD filter applied in the WHERE clause before LIMIT — a variant that
violates one is never returned, however well its title matches, and a
matching variant is never crowded out of the page by non-matching rows.
Price and stock are read fresh from ``product_variants.price`` and
``inventory_balances`` in the same query that returns the hit, so a result
can never quote a stale indexed price or a stock level copied into an
embedding. Price and stock must never enter any text index or embedding
document; they live here and only here.

Semantics, deliberately narrow:

- Colour/size match the variant's ``option_values`` under every key
  spelling the catalogue uses (``color``/``colour``/``اللون``/``لون``,
  ``size``/``المقاس``/``مقاس``), and any other variant option axis can be
  filtered through ``options`` with the same key-spelling tolerance.
  Values compare after one shared normalisation on BOTH sides (trim,
  case-fold, Arabic letter folds أ/إ/آ→ا ة→ه ى/ئ→ي ؤ→و, Arabic-Indic
  digits→ASCII, and a leading «ال» dropped), so «احمر», «الأحمر» and
  «أحمر» are one colour and «٣٢» is size 32. No synonyms, no stemming, no
  fuzzy: «أحمر» does not match «نبيتي» here. Bridging spellings beyond
  these folds is the lexical/trigram arm's job; this engine is the part
  that must not guess.
- Material/season/brand/category match the same way (brand/category by
  name through tenant-scoped joins, or by id). A brand/category id or
  name from another tenant matches nothing: the joins carry the tenant.
- Availability is ``on_hand - quarantined - reserved`` summed over the
  requested warehouses (all warehouses when none are named) — the same
  definition ``InventoryBalance`` documents. A variant with no balance
  row has availability 0, not "unknown". Naming warehouses is itself a
  hard filter: the variant must actually be stocked at one of them, and
  the returned availability counts only those branches (the per-branch
  breakdown rides along in ``available_by_warehouse``).
- Codes: a SKU/barcode named exactly pins its variant first
  (``exact_pin``), including when the code arrives inside a phrase
  («عايز الكود AB_12.3 مقاس L» — ``phrase``, or a multi-word ``sku`` /
  ``barcode`` value, is tokenised keeping ``_`` and ``.`` inside the
  token and matched exactly, token by token). A single short or partial
  code still recalls: exact first, then prefix, then contains, with
  ``_``/``%`` in the typed code treated as literal characters, never
  LIKE wildcards. Partial recall never outranks an exact pin and never
  resurrects a variant another hard filter excluded.
- Tenant comes from the caller (server-side session context), never from
  query text, and every table in the query carries an explicit
  ``tenant_id`` filter on top of row-level security.
- The hit names the matched variant itself (``variant_id``, its
  ``option_values``, and ``matched_options`` — the axes that satisfied
  the colour/size/option filters), never just its product, so a caller
  can quote the exact sellable unit.

Fusion contract for the semantic/visual channels that arrive later from
the second Lightning account (Qwen3-Embedding / MODA / PP-OCR — NOT
installed or called from here): those channels produce ranked variant
ids; :func:`merge_external_channels` fuses them with reciprocal rank
fusion and, when hard filters were applied, drops any candidate outside
the exact-attribute allowed set, so a semantic hit can never resurrect
a variant the filters excluded (wrong size, out of stock, another
tenant's product — another tenant's id is simply never in the set).
No live connection to those models exists in this module.

Behind ``PRODUCT_SEARCH_EXACT_ATTRIBUTES_ENABLED`` (default off): the
unified product-search contract reaches it only when the flag is on;
the engine itself is a pure read. A misspelled flag value resolves to
off in settings, never to a boot failure.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql import arabic_regex, like_pattern, normalize_digits

_COLOR_KEYS = ("color", "colour", "اللون", "لون")
_SIZE_KEYS = ("size", "المقاس", "مقاس")
_MAX_LIMIT = 1000
#: Identifier types a till can scan. A barcode probe must never pin a
#: variant through its tax-authority (egs/gs1), external or QR token that
#: happens to carry the same value — type is part of the code's identity.
SCAN_IDENTIFIER_TYPES = ("ean", "gtin", "upc", "barcode")

# One normalisation, mirrored in SQL and Python and in the functional
# indexes of migration fe2026121211. Keep the three spellings identical:
# the index only serves a predicate whose expression matches it exactly.
_FOLD_FROM = "أإآٱةىئؤ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
_FOLD_TO = "ااااهييو01234567890123456789"
_FOLD_TABLE = str.maketrans(_FOLD_FROM, _FOLD_TO)
_MARKS = "ًٌٍَُِّْٰـ"
_MARKS_TABLE = {ord(c): None for c in _MARKS}


def normalize_value(value: str) -> str:
    """Canonical form of an attribute value: «الأحمر»/«احمر»/«أحمر» → «احمر»."""
    folded = normalize_digits(value).translate(_MARKS_TABLE).translate(_FOLD_TABLE).strip().lower()
    if folded.startswith("ال") and len(folded) > 4:
        folded = folded[2:]
    return folded


def _norm_sql(expr: str) -> str:
    """The SQL twin of :func:`normalize_value` for a stored text expression."""
    folded = f"translate(lower(trim(coalesce({expr}, ''))), '{_FOLD_FROM}{_MARKS}', '{_FOLD_TO}')"
    return (
        f"(CASE WHEN starts_with({folded}, 'ال') AND length({folded}) > 4 "
        f"THEN substr({folded}, 3) ELSE {folded} END)"
    )


# Punctuation that wraps a code in a sentence but is never part of it.
# ``_``, ``.`` and ``-`` are code characters and stay inside the token.
_TOKEN_EDGE = ",;:!?()[]{}<>\"'«»|/\\،؛؟"


def code_tokens(text_value: str) -> tuple[str, ...]:
    """Candidate codes inside a phrase, ``_``/``.``/``-`` kept inside tokens."""
    tokens = []
    for raw in text_value.split():
        token = raw.strip(_TOKEN_EDGE)
        if token:
            tokens.append(token)
    return tuple(tokens)


def _text_tokens(text_value: str) -> tuple[str, ...]:
    """Searchable words of a free-text query; punctuation-only is empty.

    «!!!» is not a query: it must abstain/raise at the surface, never
    reach a tsquery or widen into the whole catalogue.
    """
    tokens = []
    for raw in text_value.split():
        token = raw.strip(_TOKEN_EDGE + "؟!.,")
        if any(ch.isalnum() for ch in token):
            tokens.append(token)
    return tuple(dict.fromkeys(tokens))[:8]


@dataclass(frozen=True)
class ExactAttributeQuery:
    """Hard filters. Every field set is a condition a hit must satisfy."""

    colors: tuple[str, ...] = ()
    sizes: tuple[str, ...] = ()
    # Any other variant option axis: (axis name, value) pairs, all must hold
    # on the SAME variant. Axis names tolerate ال/case spelling variants.
    options: tuple[tuple[str, str], ...] = ()
    material: str | None = None
    season: str | None = None
    brand: str | None = None
    category: str | None = None
    brand_id: uuid.UUID | None = None
    category_id: uuid.UUID | None = None
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    in_stock_only: bool = False
    min_available: int = 0
    warehouse_ids: tuple[uuid.UUID, ...] = ()
    # A single code recalls partial matches (exact pinned first); a code
    # inside a phrase («الكود AB_12.3») matches exactly, token by token.
    sku: str | None = None
    barcode: str | None = None
    phrase: str | None = None
    # Free text, token-AND with matched-variant scoping (a colour/size
    # word only vouches for variants that carry it). This is what makes
    # exact-only mode answer «قميص أحمر» instead of ignoring the words.
    text: str | None = None
    status: str = "active"
    limit: int = 50

    def validate(self) -> None:
        if isinstance(self.limit, bool) or not 1 <= self.limit <= _MAX_LIMIT:
            raise ValueError(f"limit must be 1..{_MAX_LIMIT}")
        if isinstance(self.min_available, bool) or self.min_available < 0:
            raise ValueError("min_available must not be negative")
        for bound in (self.price_min, self.price_max):
            if bound is not None and bound < 0:
                raise ValueError("price bounds must not be negative")
        if self.price_min is not None and self.price_max is not None:
            if self.price_min > self.price_max:
                raise ValueError("price_min must not exceed price_max")
        if not self.status.strip():
            raise ValueError("status must not be blank")
        # A set-but-blank filter must never silently widen to "no filter":
        # sku="!!!" tokenises to nothing and used to return the catalogue.
        for name in ("material", "season", "brand", "category", "sku", "barcode", "phrase", "text"):
            raw = getattr(self, name)
            if raw is not None and not raw.strip():
                raise ValueError(f"{name} must not be blank")
        for name in ("sku", "barcode", "phrase"):
            raw = getattr(self, name)
            if raw is not None and not code_tokens(raw):
                raise ValueError(f"{name} contains no code token")
        if self.text is not None and not _text_tokens(self.text):
            raise ValueError("text contains no searchable token")
        for values in (self.colors, self.sizes):
            if any(not value.strip() for value in values):
                raise ValueError("colour/size values must not be blank")
        for axis, value in self.options:
            if not axis.strip() or not value.strip():
                raise ValueError("option axis and value must not be blank")


@dataclass(frozen=True)
class ExactVariantHit:
    product_id: uuid.UUID
    variant_id: uuid.UUID  # the matched sellable unit, not just its product
    title: str
    variant_title: str | None
    sku: str | None
    option_values: dict
    # The option axes that satisfied the colour/size/option filters, with
    # the stored key spelling, so the caller quotes what actually matched.
    matched_options: dict
    brand_name: str | None
    category_name: str | None
    price: Decimal  # fresh from product_variants, never indexed
    available: int  # fresh from inventory_balances, never indexed
    material: str | None = None
    season: str | None = None
    # Fresh per-branch availability for the branches counted above.
    available_by_warehouse: dict = field(default_factory=dict)
    exact_pin: bool = False  # SKU/barcode exact match — always ordered first
    matched: tuple[str, ...] = field(default_factory=tuple)


def _key_variants(axis: str) -> tuple[str, ...]:
    """Stored-key spellings one axis name can appear under."""
    axis = axis.strip()
    variants = {axis, axis.lower(), axis.capitalize()}
    if axis.startswith("ال") and len(axis) > 2:
        variants.add(axis[2:])
    elif axis and not axis.isascii():
        variants.add("ال" + axis)
    return tuple(sorted(variants))


def _option_clause(keys: tuple[str, ...], values: tuple[str, ...], prefix: str, binds: dict) -> str:
    """One of ``keys`` in option_values equals one of ``values``, normalised.

    Written as direct ``option_values->>'key'`` expressions, not
    ``jsonb_each_text`` EXISTS, so the functional indexes in migration
    fe2026121211 can serve each arm. Keys are our constants, or a caller
    axis name whose quote characters were refused before this helper;
    values ride as bound parameters.
    """
    value_binds = []
    for i, value in enumerate(values):
        binds[f"{prefix}_v{i}"] = normalize_value(value)
        value_binds.append(f":{prefix}_v{i}")
    joined = ", ".join(value_binds)
    arms = []
    for key in keys:
        expr = "v.option_values->>'" + key + "'"
        arms.append(f"{_norm_sql(expr)} IN ({joined})")
    return f"({' OR '.join(arms)})"


def _matched_options(
    option_values: dict,
    wanted: list[tuple[tuple[str, ...], tuple[str, ...]]],
) -> dict:
    """Stored option entries that satisfied each (keys, values) filter."""
    matched: dict = {}
    for keys, values in wanted:
        wanted_values = {normalize_value(v) for v in values}
        for key in keys:
            stored = option_values.get(key)
            if stored is not None and normalize_value(str(stored)) in wanted_values:
                matched[key] = stored
    return matched


async def exact_attribute_search(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: ExactAttributeQuery,
) -> list[ExactVariantHit]:
    """Variants satisfying EVERY hard filter, exact SKU/barcode first.

    One query, tenant-scoped on every table, every filter in the WHERE
    clause before LIMIT. Deterministic order: exact pin, code tier
    (exact < prefix < contains), title, variant id.
    """
    query.validate()
    binds: dict = {
        "t": tenant_id,
        "status": query.status,
        "limit": query.limit,
    }
    clauses = [
        "p.tenant_id = :t",
        "v.tenant_id = :t",
        "v.product_id = p.id",
        "p.status = :status",
        "v.is_active IS TRUE",
    ]
    matched: list[str] = []
    option_filters: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    colors = tuple(c for c in (c.strip() for c in query.colors) if c)
    if colors:
        clauses.append(_option_clause(_COLOR_KEYS, colors, "color", binds))
        option_filters.append((_COLOR_KEYS, colors))
        matched.append("color")
    sizes = tuple(s for s in (s.strip() for s in query.sizes) if s)
    if sizes:
        clauses.append(_option_clause(_SIZE_KEYS, sizes, "size", binds))
        option_filters.append((_SIZE_KEYS, sizes))
        matched.append("size")
    for i, (axis, value) in enumerate(query.options):
        # The axis name is interpolated as a JSON key literal; refuse the
        # characters that could break out of it instead of escaping games.
        if any(ch in axis for ch in "'\"\\"):
            raise ValueError("option axis contains illegal characters")
        keys = _key_variants(axis)
        clauses.append(_option_clause(keys, (value,), f"opt{i}", binds))
        option_filters.append((keys, (value,)))
        matched.append(f"option:{axis.strip()}")

    for field_name, column in (("material", "p.material"), ("season", "p.season")):
        raw = getattr(query, field_name)
        if raw and raw.strip():
            binds[field_name] = normalize_value(raw)
            clauses.append(f"{_norm_sql(column)} = :{field_name}")
            matched.append(field_name)
    if query.brand and query.brand.strip():
        binds["brand"] = normalize_value(query.brand)
        clauses.append(f"{_norm_sql('b.name')} = :brand")
        matched.append("brand")
    if query.category and query.category.strip():
        binds["category"] = normalize_value(query.category)
        clauses.append(f"{_norm_sql('c.name')} = :category")
        matched.append("category")
    if query.brand_id is not None:
        binds["brand_id"] = query.brand_id
        clauses.append("p.brand_id = :brand_id")
        matched.append("brand_id")
    if query.category_id is not None:
        binds["category_id"] = query.category_id
        clauses.append("p.category_id = :category_id")
        matched.append("category_id")
    if query.price_min is not None:
        binds["price_min"] = query.price_min
        clauses.append("v.price >= :price_min")
        matched.append("price_min")
    if query.price_max is not None:
        binds["price_max"] = query.price_max
        clauses.append("v.price <= :price_max")
        matched.append("price_max")

    # --- free text: token-AND, matched-variant scoped ---------------------
    # Same semantics as the catalogue/global legacy arms: a word some
    # variant carries (colour/size/SKU/barcode/variant title) only
    # vouches for variants carrying it («بيج M» never answers with the
    # grey M); a word no variant carries may match product fields —
    # title, slug, material, season, brand and category names, so
    # «كتان» / «شتوي» / a brand / a category recall by attribute even
    # when the title never spells them.
    if query.text and query.text.strip():
        for i, token in enumerate(_text_tokens(query.text)):
            name = f"txt{i}"
            binds[name] = arabic_regex(token)

            def own(alias: str, name: str = name) -> str:
                return (
                    f"(coalesce({alias}.sku, '') ~* :{name} "
                    f"OR coalesce({alias}.title, '') ~* :{name} "
                    f"OR EXISTS (SELECT 1 FROM jsonb_each_text("
                    f"coalesce({alias}.option_values, '{{}}'::jsonb)) ov "
                    f"WHERE ov.value ~* :{name}) "
                    f"OR EXISTS (SELECT 1 FROM product_identifiers pi "
                    f"WHERE pi.tenant_id = :t AND pi.variant_id = {alias}.id "
                    f"AND pi.type IN ('ean', 'gtin', 'upc', 'barcode') "
                    f"AND pi.value ~* :{name}))"
                )

            scoped = (
                "EXISTS (SELECT 1 FROM product_variants sv "
                "WHERE sv.tenant_id = :t AND sv.product_id = p.id "
                f"AND sv.is_active AND {own('sv')})"
            )
            product_text = (
                f"(p.title ~* :{name} OR p.slug ~* :{name} "
                f"OR coalesce(p.material, '') ~* :{name} "
                f"OR coalesce(p.season, '') ~* :{name} "
                f"OR coalesce(b.name, '') ~* :{name} "
                f"OR coalesce(c.name, '') ~* :{name})"
            )
            clauses.append(f"({own('v')} OR ({product_text} AND NOT {scoped}))")
        matched.append("text")

    # --- codes: exact pin, phrase tokens, partial recall -------------------
    pin_terms: list[str] = []
    tier_terms: list[str] = []
    digit_from = "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
    digit_to = "01234567890123456789"

    def sku_exact(tokens: tuple[str, ...], prefix: str) -> str:
        names = []
        for i, token in enumerate(tokens):
            binds[f"{prefix}{i}"] = normalize_digits(token).lower()
            names.append(f":{prefix}{i}")
        return f"lower(coalesce(v.sku, '')) IN ({', '.join(names)})"

    def barcode_exact(tokens: tuple[str, ...], prefix: str) -> str:
        names = []
        for i, token in enumerate(tokens):
            binds[f"{prefix}{i}"] = normalize_digits(token)
            names.append(f":{prefix}{i}")
        return (
            "EXISTS (SELECT 1 FROM product_identifiers pi "
            "WHERE pi.tenant_id = :t AND pi.variant_id = v.id "
            "AND pi.type IN ('ean', 'gtin', 'upc', 'barcode') "
            f"AND translate(pi.value, '{digit_from}', '{digit_to}') "
            f"IN ({', '.join(names)}))"
        )

    if query.phrase and query.phrase.strip():
        tokens = code_tokens(query.phrase)
        if tokens:
            exact = f"({sku_exact(tokens, 'ph_sku')} OR {barcode_exact(tokens, 'ph_bc')})"
            clauses.append(exact)
            pin_terms.append(exact)
            matched.append("phrase_code")

    if query.sku and query.sku.strip():
        tokens = code_tokens(query.sku)
        if len(tokens) > 1:
            exact = sku_exact(tokens, "sku_tok")
            clauses.append(exact)
            pin_terms.append(exact)
        elif tokens:
            term = normalize_digits(tokens[0]).lower()
            binds["sku"] = term
            binds["sku_like"] = like_pattern(term)
            exact = "lower(coalesce(v.sku, '')) = :sku"
            clauses.append("lower(coalesce(v.sku, '')) LIKE :sku_like ESCAPE '\\'")
            pin_terms.append(exact)
            tier_terms.append(
                f"CASE WHEN {exact} THEN 0 "
                "WHEN starts_with(lower(coalesce(v.sku, '')), :sku) THEN 1 ELSE 2 END"
            )
        matched.append("sku")

    if query.barcode and query.barcode.strip():
        tokens = code_tokens(query.barcode)
        if len(tokens) > 1:
            exact = barcode_exact(tokens, "bc_tok")
            clauses.append(exact)
            pin_terms.append(exact)
        elif tokens:
            term = normalize_digits(tokens[0])
            binds["barcode_like"] = like_pattern(term)
            exact = barcode_exact((term,), "bc_exact")
            clauses.append(
                "EXISTS (SELECT 1 FROM product_identifiers pi "
                "WHERE pi.tenant_id = :t AND pi.variant_id = v.id "
                "AND pi.type IN ('ean', 'gtin', 'upc', 'barcode') "
                f"AND translate(pi.value, '{digit_from}', '{digit_to}') "
                "LIKE :barcode_like ESCAPE '\\')"
            )
            pin_terms.append(exact)
            tier_terms.append(f"CASE WHEN {exact} THEN 0 ELSE 2 END")
        matched.append("barcode")

    pin_expr = f"({' OR '.join(pin_terms)})" if pin_terms else "FALSE"
    tier_expr = f"LEAST({', '.join(tier_terms)})" if tier_terms else "0"

    warehouse_clause = ""
    if query.warehouse_ids:
        wh_binds = []
        for i, warehouse_id in enumerate(query.warehouse_ids):
            binds[f"wh{i}"] = warehouse_id
            wh_binds.append(f":wh{i}")
        warehouse_clause = f" AND ib.warehouse_id IN ({', '.join(wh_binds)})"
        # Naming a branch is a hard filter, not just a counting scope:
        # the variant must be stocked there (a balance row exists),
        # otherwise every variant in the shop "matches" every branch.
        clauses.append("stock.variant_id IS NOT NULL")
        matched.append("warehouse")

    min_available = max(query.min_available, 1 if query.in_stock_only else 0)
    if min_available > 0:
        matched.append("in_stock")
    binds["min_available"] = min_available
    # Only a positive minimum gates: available can be negative
    # (oversold/reserved past on-hand) and that variant still exists for
    # an unfiltered search — the fresh negative figure is the truth the
    # owner needs, not a reason to hide the product.
    min_clause = "AND coalesce(stock.available, 0) >= :min_available " if min_available > 0 else ""

    # Stock aggregation is the expensive join: grouping every balance of
    # the tenant before LIMIT. It only has to happen pre-limit when a
    # stock condition gates the result (named branch / positive
    # minimum); otherwise match first, then aggregate fresh stock for
    # just the returned variants.
    stock_gates = bool(query.warehouse_ids) or min_available > 0
    stock_join = (
        "LEFT JOIN ("
        "SELECT ib.variant_id, "
        "sum(ib.on_hand - ib.quarantined - ib.reserved) AS available, "
        "jsonb_object_agg(ib.warehouse_id::text, "
        "ib.on_hand - ib.quarantined - ib.reserved) AS by_warehouse "
        "FROM inventory_balances ib "
        f"WHERE ib.tenant_id = :t{warehouse_clause} "
        "GROUP BY ib.variant_id"
        ") stock ON stock.variant_id = v.id "
        if stock_gates
        else ""
    )
    stock_cols = (
        "coalesce(stock.available, 0) AS available, "
        "coalesce(stock.by_warehouse, '{}'::jsonb) AS by_warehouse, "
        if stock_gates
        else "0 AS available, '{}'::jsonb AS by_warehouse, "
    )
    sql = (
        "SELECT p.id AS product_id, v.id AS variant_id, p.title, "
        "v.title AS variant_title, v.sku, v.option_values, v.price, "
        "b.name AS brand_name, c.name AS category_name, p.material, p.season, "
        + stock_cols
        + f"{pin_expr} AS exact_pin, {tier_expr} AS code_tier "
        "FROM products p JOIN product_variants v ON v.product_id = p.id "
        "LEFT JOIN brands b ON b.id = p.brand_id AND b.tenant_id = :t "
        "LEFT JOIN categories c ON c.id = p.category_id AND c.tenant_id = :t "
        + stock_join
        + f"WHERE {' AND '.join(clauses)} "
        + min_clause
        + "ORDER BY exact_pin DESC, code_tier ASC, p.title ASC, v.id ASC "
        + "LIMIT :limit"
    )
    rows = (await session.execute(text(sql), binds)).all()
    stock_by_variant: dict = {}
    if not stock_gates and rows:
        stock_rows = (
            await session.execute(
                text(
                    "SELECT ib.variant_id, "
                    "sum(ib.on_hand - ib.quarantined - ib.reserved) AS available, "
                    "jsonb_object_agg(ib.warehouse_id::text, "
                    "ib.on_hand - ib.quarantined - ib.reserved) AS by_warehouse "
                    "FROM inventory_balances ib "
                    "WHERE ib.tenant_id = :t AND ib.variant_id = ANY(:variant_ids) "
                    "GROUP BY ib.variant_id"
                ),
                {"t": tenant_id, "variant_ids": [r.variant_id for r in rows]},
            )
        ).all()
        stock_by_variant = {r.variant_id: r for r in stock_rows}
    hits = []
    for r in rows:
        option_values = dict(r.option_values or {})
        stock_row = stock_by_variant.get(r.variant_id)
        available = stock_row.available if stock_row is not None else r.available
        by_warehouse = stock_row.by_warehouse if stock_row is not None else r.by_warehouse
        hits.append(
            ExactVariantHit(
                product_id=r.product_id,
                variant_id=r.variant_id,
                title=r.title,
                variant_title=r.variant_title,
                sku=r.sku,
                option_values=option_values,
                matched_options=_matched_options(option_values, option_filters),
                brand_name=r.brand_name,
                category_name=r.category_name,
                material=r.material,
                season=r.season,
                price=Decimal(str(r.price)),
                available=int(available),
                available_by_warehouse={
                    str(k): int(v) for k, v in dict(by_warehouse or {}).items()
                },
                exact_pin=bool(r.exact_pin),
                matched=tuple(matched),
            )
        )
    return hits


@dataclass(frozen=True)
class ExternalCandidate:
    """One ranked candidate from a future semantic/visual/OCR channel.

    The channel name is the producer's own label (e.g. ``"text_embedding"``,
    ``"image"``, ``"ocr"``); this contract does not know or call the model
    behind it. ``rank`` is 1-based within that channel.
    """

    variant_id: uuid.UUID
    channel: str
    rank: int


@dataclass(frozen=True)
class FusedHit:
    variant_id: uuid.UUID
    score: float
    channels: tuple[str, ...]


def merge_external_channels(
    candidates: list[ExternalCandidate],
    *,
    allowed_variant_ids: set[uuid.UUID] | None = None,
    channel_weights: dict[str, float] | None = None,
    rrf_k: int = 60,
    min_score: float = 0.0,
) -> list[FusedHit]:
    """Reciprocal-rank fusion of external channels, hard-filter safe.

    ``allowed_variant_ids`` is the exact-attribute result set when hard
    filters were applied: candidates outside it are dropped, never
    resurrected. ``None`` means no hard filters were applied. Abstention:
    hits scoring below ``min_score`` are omitted, so a weak semantic
    neighbourhood returns empty instead of dressed-up guesses.
    Deterministic: score desc, then variant id.
    """
    if rrf_k < 0:
        raise ValueError("rrf_k must not be negative")
    if min_score < 0:
        raise ValueError("min_score must not be negative")
    weights = channel_weights or {}
    if any(weight < 0 for weight in weights.values()):
        raise ValueError("channel weights must not be negative")
    # One vote per (variant, channel): a producer repeating its own hit
    # must not inflate RRF past a variant two channels really ranked.
    best_rank: dict[tuple[uuid.UUID, str], int] = {}
    for candidate in candidates:
        if candidate.rank < 1:
            raise ValueError("candidate rank is 1-based")
        key = (candidate.variant_id, candidate.channel)
        if key not in best_rank or candidate.rank < best_rank[key]:
            best_rank[key] = candidate.rank
    scores: dict[uuid.UUID, float] = {}
    channels: dict[uuid.UUID, set[str]] = {}
    for (variant_id, channel), rank in best_rank.items():
        candidate = ExternalCandidate(variant_id=variant_id, channel=channel, rank=rank)
        if allowed_variant_ids is not None and candidate.variant_id not in allowed_variant_ids:
            continue
        weight = weights.get(candidate.channel, 1.0)
        scores[candidate.variant_id] = scores.get(candidate.variant_id, 0.0) + weight / (
            rrf_k + candidate.rank
        )
        channels.setdefault(candidate.variant_id, set()).add(candidate.channel)
    hits = [
        FusedHit(variant_id=vid, score=score, channels=tuple(sorted(channels[vid])))
        for vid, score in scores.items()
        if score >= min_score
    ]
    hits.sort(key=lambda h: (-h.score, str(h.variant_id)))
    return hits
