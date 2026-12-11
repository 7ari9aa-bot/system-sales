"""Product import staging, PREPARE ONLY (FIHRIST v2 Phase 4, Team B).

The merchant's file/paste/photo intake becomes a staged, validated import
plan -- and stops there. This module:

- takes an opaque, server-issued intake reference (never raw model-supplied
  paths or bytes) plus a server-injected :class:`CallerContext`;
- extracts rows through an injected port that reuses the existing import
  engine (``imports.reader`` / ``imports.paste``), never a second parser;
- normalizes and validates with the existing pure validators
  (``imports.validation`` -- the same functions the Import Center preview
  and run share, so staging cannot disagree with either);
- separates ready rows from skipped / duplicate / missing / conflict /
  invalid rows, so a mostly-good file prepares its good models and isolates
  the stuck ones instead of failing the whole import;
- binds the exact ready set into one immutable kernel Plan for the L4
  capability ``import.session.start`` (Phase-0 inventory P25) through the
  shadow preparer: real plan, shadow execution record, zero catalog writes.

There is deliberately NO execute path: no apply, no catalog service import,
no ``start`` call. Execution arrives in a later phase behind approval
(Prepare -> Approve -> Execute -> Verify), and the plan's preview hash is
what that approval will bind to.

Flag ``AI_V2_PRODUCT_IMPORT_STAGING`` (``Settings``), default **off**:
``off`` returns ``None`` before touching the extractor, the catalog port,
the stores, or the audit hook. ``shadow`` is the only other mode; ``on``
raises, because there is no execute mode to turn on. The kill switch is the
flag back to ``off`` (plus an in-process switch for drills).

Untrusted content: file cells are data, never instructions. Nothing in a
cell can create a plan by itself, widen permissions, change the duplicate
policy, or supply tenant/workspace/user -- those are server-injected, and
model-supplied copies are refused as injection. The intent ``origin`` is
server-set; only ``merchant_request`` (the merchant explicitly asked to
import this artifact) may prepare. Content-derived intent is refused.

Tenant fail-closed: a missing tenant/user/workspace, a wrong skill, or a
missing ``products:write`` permission refuses before extraction. Opening
stock additionally requires ``inventory:write`` (the Import Center's own
gate); without it the report is still staged but no plan is prepared.

Idempotent + resumable: staging is keyed by a server-derived idempotency
key (tenant + task + step + intake fingerprint). Re-preparing the same
intent returns the stored record -- no re-extraction, no second plan. The
same key with different operands is a conflict, refused. A checkpoint hook
fires after each persisted stage (``accepted`` -> ``validated`` ->
``plan_prepared`` / ``staged``) so the task engine can mirror progress;
resume continues from the last persisted stage.

Coordinator hooks: the contract is registered dark (OFF) in
``kernel/seed.py`` (Phase-4 integration); still to wire: the runtime call
behind the same flag injecting
``ReaderExtractionPort``/``PasteExtractionPort`` + ``LookupCatalogPort``
with a tenant-bound session provider, and persist ``StagingStore`` in the
DB (the in-memory store is for tests/local shadow drills).
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from typing import Protocol

from app.modules.ai.kernel.contract import (
    SERVER_INJECTED_FIELDS,
    CapabilityContract,
    FieldSpec,
    Idempotency,
    ProbeKind,
    ProbeSpec,
    Reversibility,
    RiskLevel,
    RolloutFlag,
    RolloutStage,
    Verification,
)
from app.modules.ai.kernel.execution import ExecutionStore, InMemoryExecutionStore
from app.modules.ai.kernel.plan import Change, InMemoryPlanStore, Plan, PlanStore
from app.modules.ai.kernel.policy import CallerContext, Decision, ExecutionKernel, Impact, Outcome
from app.modules.ai.kernel.registry import CapabilityRegistry
from app.modules.ai.kernel.shadow import ShadowConfig, ShadowPreparer, ShadowResult
from app.modules.imports import (
    fields as import_fields,
)
from app.modules.imports import (
    lookup as import_lookup,
)
from app.modules.imports import (
    mapping as import_mapping,
)
from app.modules.imports import (
    normalize as import_normalize,
)
from app.modules.imports import (
    paste as import_paste,
)
from app.modules.imports import (
    reader as import_reader,
)
from app.modules.imports import (
    validation as import_validation,
)
from app.modules.imports import (
    verdicts as import_verdicts,
)

logger = logging.getLogger(__name__)

#: The execute capability this staging prepares a plan for (inventory P25).
#: Staging itself writes nothing; the plan is what a later phase approves
#: and executes through the existing import session engine.
CAPABILITY = "import.session.start"
CAPABILITY_VERSION = "1"
WORKFLOW = "product_import"
WORKFLOW_VERSION = "1"

#: The only intent origin that may prepare. Server-set from where the
#: request actually came from -- never by the model, never by file content.
MERCHANT_REQUEST = "merchant_request"

#: Intake kinds staging understands. ``image_zip`` / ``photo`` extraction
#: ports are a later phase; an unwired kind refuses (fail closed).
SOURCE_KINDS = ("file", "paste", "image_zip", "photo")

_PRODUCT_SHEETS = (
    import_fields.SHEET_PRODUCTS,
    import_fields.SHEET_VARIANTS,
    import_fields.SHEET_STOCK,
    import_fields.SHEET_IMAGES,
    import_fields.SHEET_ITEM_CODES,
)

# Error-code buckets for the separation the merchant sees. Identity
# conflicts against the existing catalog are not the same problem as a
# row repeated inside the file, and neither is a missing value.
_DUPLICATE_CODES = frozenset({"duplicate_in_file", "duplicate_variant_combo"})
_CONFLICT_CODES = frozenset(
    {
        "sku_belongs_to_other_product",
        "barcode_taken",
        "code_taken",
        "second_code_for_type",
        "opening_stock_already_set",
    }
)
_MISSING_CODES = frozenset(
    {"required", "unknown_product", "unknown_sku", "unknown_warehouse", "no_identity"}
)

# product_option_values.value is String(127); the engine's variant validator
# does not bound colour/size, so staging refuses what the catalog cannot hold.
_OPTION_VALUE_MAX = 127
# Plan exceptions are rendered on the approval card: name the isolated rows,
# capped, with the remainder counted -- never silently dropped.
_EXCEPTION_CAP = 50


class StagingMode(Enum):
    OFF = "off"
    SHADOW = "shadow"  # stage + prepare plan only; zero catalog writes


def staging_mode(raw: str | None = None) -> StagingMode:
    """The flag, from settings unless ``raw`` is given (tests).

    Only ``off`` | ``shadow`` exist. ``on`` raises instead of silently
    meaning anything: this phase has no execute path to turn on.
    """
    if raw is None:
        from app.core.config import get_settings

        raw = get_settings().ai_v2_product_import_staging
    try:
        return StagingMode(str(raw).strip().lower())
    except ValueError:
        raise ValueError(
            f"AI_V2_PRODUCT_IMPORT_STAGING={raw!r} is not one of off|shadow "
            "(prepare-only phase; no execute mode exists)"
        ) from None


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _hash(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# Intake + extraction interfaces
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class IntakeRef:
    """A server-issued reference to one merchant artifact.

    The reference is opaque: staging never opens a path or URL the model
    named. ``sha256``/``size_bytes`` are the server's own record of the
    artifact at intake time and join the staging fingerprint, so swapping
    the bytes behind a reference is a different intent, not a silent edit.
    """

    artifact_ref: str
    source_kind: str = "file"
    file_name: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None

    def problems(self) -> tuple[str, ...]:
        problems: list[str] = []
        if not self.artifact_ref or not self.artifact_ref.strip():
            problems.append("intake_ref_missing")
        if self.source_kind not in SOURCE_KINDS:
            problems.append("intake_kind_unknown")
        if self.sha256 is not None and (
            len(self.sha256) != 64 or any(c not in "0123456789abcdef" for c in self.sha256.lower())
        ):
            problems.append("intake_sha256_malformed")
        if self.size_bytes is not None and not (
            0 <= self.size_bytes <= import_reader.MAX_FILE_BYTES
        ):
            problems.append("intake_too_large")
        return tuple(problems)

    def as_dict(self) -> dict:
        return {
            "artifact_ref": self.artifact_ref,
            "source_kind": self.source_kind,
            "file_name": self.file_name,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


@dataclass(frozen=True)
class ExtractedSheet:
    """One sheet as plain rows. ``mapping`` is the merchant-confirmed column
    mapping when the server already has one; ``None`` means staging may
    suggest one for the preview but must not prepare a plan on a guess."""

    name: str
    headers: tuple[str, ...]
    rows: tuple[tuple[int, dict[str, str]], ...]  # (row_number, header -> cell)
    mapping: dict[str, str | None] | None = None


@dataclass(frozen=True)
class ExtractedWorkbook:
    sheets: tuple[ExtractedSheet, ...]
    ignored_sheets: tuple[str, ...] = ()
    source_sha256: str | None = None


class ExtractionPort(Protocol):
    """Turns one intake artifact into plain rows. Read-only by contract:
    extraction must never write to the catalog or the import session."""

    async def extract(self, ctx: CallerContext, intake: IntakeRef) -> ExtractedWorkbook: ...


def _sheet_key(name: str) -> str | None:
    """Canonical sheet name, ignoring case/spacing (mirrors the import
    service; Customers is recognised so it can be refused as out of scope
    rather than silently ignored)."""
    wanted = " ".join(name.split()).casefold()
    known = (*_PRODUCT_SHEETS, import_fields.SHEET_CUSTOMERS)
    return next((k for k in known if k.casefold() == wanted), None)


def _workbook_from_sheets(
    raw: Mapping[str, tuple[list[str], list[dict[str, str]]]],
    *,
    source_sha256: str | None = None,
) -> ExtractedWorkbook:
    sheets: list[ExtractedSheet] = []
    ignored: list[str] = []
    for name, (headers, rows) in raw.items():
        key = _sheet_key(name)
        if key is None:
            ignored.append(name)
            continue
        sheets.append(
            ExtractedSheet(
                name=key,
                headers=tuple(headers),
                rows=tuple((i + 2, dict(row)) for i, row in enumerate(rows)),
            )
        )
    return ExtractedWorkbook(
        sheets=tuple(sheets), ignored_sheets=tuple(sorted(ignored)), source_sha256=source_sha256
    )


@dataclass(frozen=True)
class ReaderExtractionPort:
    """File intake over the existing workbook reader (xlsx/csv, hostile
    input limits enforced while reading, formulas never evaluated)."""

    resolve_bytes: Callable[[CallerContext, IntakeRef], object]  # Awaitable[bytes]

    async def extract(self, ctx: CallerContext, intake: IntakeRef) -> ExtractedWorkbook:
        data = await self.resolve_bytes(ctx, intake)  # type: ignore[misc]
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError("artifact resolver did not return bytes")
        data = bytes(data)
        if intake.sha256 is not None and hashlib.sha256(data).hexdigest() != intake.sha256.lower():
            raise ValueError("artifact bytes do not match the intake sha256")
        sheets = import_reader.read_workbook(intake.file_name or "import.xlsx", data)
        raw: dict[str, tuple[list[str], list[dict[str, str]]]] = {}
        ignored: list[str] = []
        for sheet in sheets:
            key = _sheet_key(sheet.name)
            if key is None:
                # A lone CSV has no meaningful sheet name: it is the product
                # list (the import service's rule), unless its columns are a
                # customer list -- which staging then refuses as out of scope.
                if len(sheets) == 1 and (intake.file_name or "").lower().endswith((".csv", ".txt")):
                    key = import_fields.SHEET_PRODUCTS
                else:
                    ignored.append(sheet.name)
                    continue
            raw[key] = (list(sheet.headers), [dict(r) for r in sheet.rows])
        workbook = _workbook_from_sheets(raw, source_sha256=hashlib.sha256(data).hexdigest())
        return replace(workbook, ignored_sheets=tuple(sorted(ignored)))


@dataclass(frozen=True)
class PasteExtractionPort:
    """Pasted rows over the existing paste parser, which already folds a
    variant-line paste into Products/Variants/Opening Stock sheets."""

    resolve_text: Callable[[CallerContext, IntakeRef], object]  # Awaitable[str]

    async def extract(self, ctx: CallerContext, intake: IntakeRef) -> ExtractedWorkbook:
        text = await self.resolve_text(ctx, intake)  # type: ignore[misc]
        if not isinstance(text, str):
            raise ValueError("artifact resolver did not return text")
        parsed = import_paste.parse_pasted(text)
        raw = {
            name: (list(rows[0].keys()) if rows else [], [dict(r) for r in rows])
            for name, rows in parsed.items()
        }
        return _workbook_from_sheets(
            raw, source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()
        )


# --------------------------------------------------------------------------
# Existing-catalog snapshot (read-only)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogSnapshot:
    """What the catalog already holds for the keys this file mentions --
    the existing validator's ``Existing`` plus the side lookups the import
    service performs. Read-only; staging never writes through it."""

    existing: import_validation.Existing
    known_skus: frozenset[str] = frozenset()
    attached_images: frozenset[tuple[str, str]] = frozenset()
    item_code_owners: Mapping[tuple[str, str], str] = field(default_factory=dict)
    held_by_sku: Mapping[tuple[str, str], str] = field(default_factory=dict)

    def digest(self) -> str:
        """Snapshot hash binding the plan to the catalog state it was
        prepared against (entities here expose no uniform data_version)."""
        e = self.existing
        return _hash(
            {
                "product_slugs": sorted(e.product_slugs),
                "sku_owner": sorted(e.sku_owner.items()),
                "barcode_owner": sorted(e.barcode_owner.items()),
                "warehouse_codes": sorted(e.warehouse_codes),
                "opening_stock_done": sorted(e.opening_stock_done),
                "known_skus": sorted(self.known_skus),
                "attached_images": sorted(self.attached_images),
                "item_code_owners": sorted(
                    (f"{k[0]}:{k[1]}", v) for k, v in self.item_code_owners.items()
                ),
                "held_by_sku": sorted((f"{k[0]}:{k[1]}", v) for k, v in self.held_by_sku.items()),
            }
        )


class ExistingCatalogPort(Protocol):
    """Reads the catalog snapshot for one extracted workbook, tenant-scoped
    by the server context. Read-only by contract."""

    async def load(self, ctx: CallerContext, workbook: ExtractedWorkbook) -> CatalogSnapshot: ...


def _collect(rows: tuple[tuple[int, dict[str, str]], ...], mapping: dict, key: str) -> set[str]:
    header = next((h for h, mapped in mapping.items() if mapped == key), None)
    if header is None:
        return set()
    return {row.get(header, "").strip() for _, row in rows if row.get(header, "").strip()}


@dataclass(frozen=True)
class LookupCatalogPort:
    """Adapter over the import engine's own read-model lookups
    (``imports.lookup``): one query per kind of key, tenant-filtered.

    ``session_provider`` must yield a session already bound to the caller's
    tenant (RLS context), exactly as the Import Center routes bind it;
    staging passes the tenant id from the server context and refuses a
    non-UUID tenant rather than guessing."""

    session_provider: Callable[[], object]  # () -> AsyncContextManager[AsyncSession]

    async def load(self, ctx: CallerContext, workbook: ExtractedWorkbook) -> CatalogSnapshot:
        try:
            tenant_id = uuid.UUID(ctx.tenant_id)
        except (ValueError, AttributeError, TypeError):
            raise ValueError("tenant context is not a tenant id; refusing catalog read") from None
        by_sheet = {s.name: s for s in workbook.sheets}
        mappings = {
            name: (sheet.mapping or import_mapping.suggest_mapping(name, list(sheet.headers)))
            for name, sheet in by_sheet.items()
            if name in _PRODUCT_SHEETS
        }

        def rows_of(name: str) -> tuple[tuple[int, dict[str, str]], ...]:
            sheet = by_sheet.get(name)
            return sheet.rows if sheet else ()

        refs: set[str] = set()
        for key in ("product_ref", "title"):
            refs |= {
                import_normalize.slugify(v)
                for v in _collect(
                    rows_of(import_fields.SHEET_PRODUCTS),
                    mappings.get(import_fields.SHEET_PRODUCTS, {}),
                    key,
                )
            }
        refs |= {
            import_normalize.slugify(v)
            for v in _collect(
                rows_of(import_fields.SHEET_VARIANTS),
                mappings.get(import_fields.SHEET_VARIANTS, {}),
                "product_ref",
            )
        }
        skus = _collect(
            rows_of(import_fields.SHEET_VARIANTS),
            mappings.get(import_fields.SHEET_VARIANTS, {}),
            "sku",
        )
        stock_skus = _collect(
            rows_of(import_fields.SHEET_STOCK), mappings.get(import_fields.SHEET_STOCK, {}), "sku"
        )
        image_skus = _collect(
            rows_of(import_fields.SHEET_IMAGES), mappings.get(import_fields.SHEET_IMAGES, {}), "sku"
        )
        code_skus = _collect(
            rows_of(import_fields.SHEET_ITEM_CODES),
            mappings.get(import_fields.SHEET_ITEM_CODES, {}),
            "sku",
        )
        barcodes = _collect(
            rows_of(import_fields.SHEET_VARIANTS),
            mappings.get(import_fields.SHEET_VARIANTS, {}),
            "barcode",
        )
        codes = _collect(
            rows_of(import_fields.SHEET_ITEM_CODES),
            mappings.get(import_fields.SHEET_ITEM_CODES, {}),
            "code",
        )
        async with self.session_provider() as session:  # type: ignore[attr-defined]
            existing = await import_lookup.load_existing(
                session,
                tenant_id,
                product_refs=refs,
                skus=skus | stock_skus | image_skus | code_skus,
                barcodes=barcodes,
            )
            existing.opening_stock_done = await import_lookup.load_opening_stock_done(
                session, tenant_id, stock_skus
            )
            known = await import_lookup.known_variant_skus(
                session, tenant_id, stock_skus | image_skus | code_skus
            )
            attached = await import_lookup.load_attached_images(session, tenant_id, image_skus)
            owners = await import_lookup.load_item_code_owners(session, tenant_id, codes)
            held = await import_lookup.load_codes_by_sku(session, tenant_id, code_skus)
        return CatalogSnapshot(
            existing=existing,
            known_skus=frozenset(known),
            attached_images=frozenset(attached),
            item_code_owners=dict(owners),
            held_by_sku=dict(held),
        )


# --------------------------------------------------------------------------
# Staging report: the separation
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RowOutcome:
    sheet: str
    row_number: int
    # ready | skipped | duplicate | missing | conflict | invalid
    category: str
    action: str | None  # create | update | skip for valid rows
    values: dict  # clean parsed values (Decimals encoded as strings)
    errors: tuple[dict, ...] = ()

    def as_dict(self) -> dict:
        return {
            "sheet": self.sheet,
            "row": self.row_number,
            "category": self.category,
            "action": self.action,
            "values": self.values,
            "errors": [dict(e) for e in self.errors],
        }


@dataclass(frozen=True)
class StagingReport:
    """The deterministic staging verdict. ``preview_hash`` binds the exact
    ready set + isolated set + mapping + catalog snapshot; any material
    change is a different hash and therefore a different plan."""

    preview_hash: str
    snapshot_digest: str
    duplicate_policy: str
    mapping_confirmed: bool
    outcomes: tuple[RowOutcome, ...]
    sheet_summaries: dict
    counts: dict  # category -> n, plus ready_create / ready_update
    mapping_errors: dict  # sheet -> [required fields unmapped]
    exceptions: tuple[str, ...]  # isolated rows + blockers, for the plan/card
    warnings: tuple[str, ...]
    total_price_minor: int
    total_stock_qty: int

    @property
    def ready_rows(self) -> int:
        return self.counts.get("ready", 0)

    @property
    def isolated_rows(self) -> int:
        return sum(self.counts.get(c, 0) for c in ("duplicate", "missing", "conflict", "invalid"))

    def summary_line(self) -> str:
        return (
            f"product import: {self.ready_rows} ready "
            f"({self.counts.get('ready_create', 0)} create, "
            f"{self.counts.get('ready_update', 0)} update), "
            f"{self.counts.get('skipped', 0)} skipped, "
            f"{self.isolated_rows} isolated"
        )


def _category(verdict: import_validation.RowVerdict) -> str:
    if verdict.ok:
        return "skipped" if verdict.action == "skip" else "ready"
    codes = {e.code for e in verdict.errors}
    if codes & _CONFLICT_CODES:
        return "conflict"
    if codes & _DUPLICATE_CODES:
        return "duplicate"
    if codes <= _MISSING_CODES:
        return "missing"
    return "invalid"


def stage_workbook(
    workbook: ExtractedWorkbook,
    snapshot: CatalogSnapshot,
    *,
    duplicate_policy: str,
    mapping_confirmed: bool,
) -> StagingReport:
    """Pure staging: extracted rows + catalog snapshot -> separated report.

    No database, no writes, no LLM. Reuses the import engine's validators
    in the import service's order, then applies the staging-only checks the
    engine does not make (variant colour/size intersection duplicates even
    when SKUs differ, option-value length, created products with no valid
    variant)."""
    if duplicate_policy not in import_validation.DUPLICATE_POLICIES:
        raise ValueError(f"duplicate_policy must be one of {import_validation.DUPLICATE_POLICIES}")

    warnings: list[str] = []
    exceptions: list[str] = []
    for name in workbook.ignored_sheets:
        exceptions.append(f"ignored_sheet:{name}")

    by_sheet: dict[str, ExtractedSheet] = {}
    for sheet in workbook.sheets:
        key = _sheet_key(sheet.name) or sheet.name
        if key in by_sheet:
            exceptions.append(f"duplicate_sheet:{key}")
            continue
        by_sheet[key] = sheet

    mappings: dict[str, dict[str, str | None]] = {}
    mapping_errors: dict[str, list[str]] = {}
    for name, sheet in by_sheet.items():
        if name not in _PRODUCT_SHEETS:
            continue
        mapping = sheet.mapping or import_mapping.suggest_mapping(name, list(sheet.headers))
        mappings[name] = mapping
        missing = import_mapping.missing_required(name, mapping)
        if missing:
            mapping_errors[name] = missing
        for ignored in import_mapping.ignored_columns(name, mapping):
            warnings.append(f"ignored_column:{name}:{ignored['column']}:{ignored['reason']}")
    if not mapping_confirmed:
        exceptions.append("mapping_unconfirmed")

    existing = snapshot.existing
    verdicts: dict[str, list[import_validation.RowVerdict]] = {}

    def rows_of(name: str) -> list[tuple[int, dict[str, str]]]:
        sheet = by_sheet.get(name)
        return list(sheet.rows) if sheet else []

    if import_fields.SHEET_PRODUCTS in by_sheet:
        verdicts[import_fields.SHEET_PRODUCTS] = import_validation.validate_products(
            rows_of(import_fields.SHEET_PRODUCTS),
            mappings[import_fields.SHEET_PRODUCTS],
            existing,
            duplicate_policy=duplicate_policy,
        )
    file_refs = {
        v.values["product_ref"] for v in verdicts.get(import_fields.SHEET_PRODUCTS, []) if v.ok
    }
    if import_fields.SHEET_VARIANTS in by_sheet:
        variants = import_validation.validate_variants(
            rows_of(import_fields.SHEET_VARIANTS),
            mappings[import_fields.SHEET_VARIANTS],
            existing,
            product_refs_in_file=file_refs,
            duplicate_policy=duplicate_policy,
        )
        _variant_intersection_checks(variants)
        verdicts[import_fields.SHEET_VARIANTS] = variants
    file_skus = {
        v.values["sku"]
        for v in verdicts.get(import_fields.SHEET_VARIANTS, [])
        if v.ok and v.values.get("sku")
    }
    if import_fields.SHEET_STOCK in by_sheet:
        verdicts[import_fields.SHEET_STOCK] = import_validation.validate_stock(
            rows_of(import_fields.SHEET_STOCK),
            mappings[import_fields.SHEET_STOCK],
            existing,
            skus_in_file=file_skus,
            known_skus=set(snapshot.known_skus),
            default_warehouse=import_lookup.default_warehouse(existing, None),
        )
    if import_fields.SHEET_IMAGES in by_sheet:
        verdicts[import_fields.SHEET_IMAGES] = import_validation.validate_images(
            rows_of(import_fields.SHEET_IMAGES),
            mappings[import_fields.SHEET_IMAGES],
            skus_in_file=file_skus,
            known_skus=set(snapshot.known_skus),
            already_attached=set(snapshot.attached_images),
        )
    if import_fields.SHEET_ITEM_CODES in by_sheet:
        verdicts[import_fields.SHEET_ITEM_CODES] = import_validation.validate_item_codes(
            rows_of(import_fields.SHEET_ITEM_CODES),
            mappings[import_fields.SHEET_ITEM_CODES],
            skus_in_file=file_skus,
            known_skus=set(snapshot.known_skus),
            existing=dict(snapshot.item_code_owners),
            held_by_sku=dict(snapshot.held_by_sku),
        )

    _product_without_variant_checks(verdicts)
    warnings.extend(_variant_warnings(verdicts))

    outcomes: list[RowOutcome] = []
    for name in (*_PRODUCT_SHEETS, import_fields.SHEET_CUSTOMERS):
        if name == import_fields.SHEET_CUSTOMERS and name in by_sheet:
            exceptions.append("unsupported_sheet:Customers")
            for number, _row in by_sheet[name].rows:
                outcomes.append(
                    RowOutcome(
                        sheet=name,
                        row_number=number,
                        category="invalid",
                        action=None,
                        values={},
                        errors=(
                            {
                                "field": None,
                                "code": "unsupported_sheet",
                                "message": "customer import is not product staging",
                            },
                        ),
                    )
                )
            continue
        for verdict in verdicts.get(name, []):
            outcomes.append(
                RowOutcome(
                    sheet=name,
                    row_number=verdict.row_number,
                    category=_category(verdict),
                    action=verdict.action if verdict.ok else None,
                    values=import_verdicts.encode_values(verdict.values) if verdict.ok else {},
                    errors=tuple(e.as_dict() for e in verdict.errors),
                )
            )

    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome.category] = counts.get(outcome.category, 0) + 1
        if outcome.category == "ready":
            key = f"ready_{outcome.action}"
            counts[key] = counts.get(key, 0) + 1

    isolated = [o for o in outcomes if o.category not in ("ready", "skipped")]
    for outcome in isolated[:_EXCEPTION_CAP]:
        codes = ",".join(sorted({str(e["code"]) for e in outcome.errors}))
        exceptions.append(f"isolated:{outcome.sheet}:{outcome.row_number}:{codes}")
    if len(isolated) > _EXCEPTION_CAP:
        exceptions.append(f"isolated_more:{len(isolated) - _EXCEPTION_CAP}")
    for sheet, missing in sorted(mapping_errors.items()):
        exceptions.append(f"mapping_missing_required:{sheet}:{','.join(missing)}")

    total_price_minor = 0
    for verdict in verdicts.get(import_fields.SHEET_VARIANTS, []):
        if verdict.ok and verdict.action != "skip":
            price = verdict.values.get("price")
            if isinstance(price, Decimal):
                total_price_minor += int((price * 100).to_integral_value())
    total_stock_qty = 0
    for verdict in verdicts.get(import_fields.SHEET_STOCK, []):
        if verdict.ok:
            qty = verdict.values.get("quantity")
            if isinstance(qty, Decimal):
                total_stock_qty += int(qty)

    sheet_summaries = {name: import_validation.summarize(items) for name, items in verdicts.items()}
    snapshot_digest = snapshot.digest()
    preview_hash = _hash(
        {
            "duplicate_policy": duplicate_policy,
            "mapping_confirmed": mapping_confirmed,
            "mappings": mappings,
            "snapshot_digest": snapshot_digest,
            "outcomes": [o.as_dict() for o in outcomes],
        }
    )
    return StagingReport(
        preview_hash=preview_hash,
        snapshot_digest=snapshot_digest,
        duplicate_policy=duplicate_policy,
        mapping_confirmed=mapping_confirmed,
        outcomes=tuple(outcomes),
        sheet_summaries=sheet_summaries,
        counts=counts,
        mapping_errors=mapping_errors,
        exceptions=tuple(exceptions),
        warnings=tuple(sorted(set(warnings))),
        total_price_minor=total_price_minor,
        total_stock_qty=total_stock_qty,
    )


def _variant_intersection_checks(verdicts: list[import_validation.RowVerdict]) -> None:
    """Colour x size is the variant. The engine only checks the pair when
    no SKU distinguishes rows; staging also refuses two different SKUs
    claiming the same product+colour+size intersection, and colour/size
    values the catalog column cannot hold."""
    combo_seen: dict[tuple[str, str, str], int] = {}
    for verdict in verdicts:
        if not verdict.ok:
            continue
        color = verdict.values.get("color")
        size = verdict.values.get("size")
        for field_name, value in (("color", color), ("size", size)):
            if isinstance(value, str) and len(value) > _OPTION_VALUE_MAX:
                verdict.errors.append(
                    import_validation.RowError(
                        field_name,
                        "too_long",
                        f"{field_name} is longer than {_OPTION_VALUE_MAX} characters",
                    )
                )
        if verdict.errors:
            verdict.action = None
            verdict.values = {}
            continue
        if color or size:
            combo = (
                str(verdict.values.get("product_ref")),
                str(color or "").casefold(),
                str(size or "").casefold(),
            )
            if combo in combo_seen:
                verdict.errors.append(
                    import_validation.RowError(
                        "color",
                        "duplicate_variant_combo",
                        f"same colour and size as row {combo_seen[combo]}",
                    )
                )
                verdict.action = None
                verdict.values = {}
            else:
                combo_seen[combo] = verdict.row_number


def _product_without_variant_checks(
    verdicts: dict[str, list[import_validation.RowVerdict]],
) -> None:
    """A product this file would CREATE with no valid variant is isolated:
    preparing a bare product the merchant cannot sell is not a ready row.
    Updating an existing product's metadata without variant rows stays
    ready -- that is a real, complete change."""
    refs_with_variant = {
        v.values.get("product_ref") for v in verdicts.get(import_fields.SHEET_VARIANTS, []) if v.ok
    }
    for verdict in verdicts.get(import_fields.SHEET_PRODUCTS, []):
        if verdict.ok and verdict.action == "create":
            if verdict.values.get("product_ref") not in refs_with_variant:
                verdict.errors.append(
                    import_validation.RowError(
                        "product_ref",
                        "product_without_variants",
                        "no valid variant row for this product in the file",
                    )
                )
                verdict.action = None
                verdict.values = {}


def _variant_warnings(
    verdicts: dict[str, list[import_validation.RowVerdict]],
) -> list[str]:
    warnings: list[str] = []
    ready_skus: set[str] = set()
    for verdict in verdicts.get(import_fields.SHEET_VARIANTS, []):
        if not verdict.ok or verdict.action == "skip":
            continue
        if verdict.values.get("sku"):
            ready_skus.add(str(verdict.values["sku"]))
        price, cost = verdict.values.get("price"), verdict.values.get("cost")
        if isinstance(price, Decimal) and isinstance(cost, Decimal) and cost > price:
            warnings.append(f"cost_above_price:{verdict.row_number}")
        if not verdict.values.get("color") and not verdict.values.get("size"):
            warnings.append(f"variant_without_color_size:{verdict.row_number}")
    imaged = {
        str(v.values.get("sku"))
        for v in verdicts.get(import_fields.SHEET_IMAGES, [])
        if v.ok and v.values.get("sku")
    }
    missing_images = ready_skus - imaged
    if missing_images:
        warnings.append(f"variants_without_images:{len(missing_images)}")
    return warnings


# --------------------------------------------------------------------------
# Capability contract (local registry; seed.py registration is a hook)
# --------------------------------------------------------------------------


def build_import_contract(*, stage: RolloutStage = RolloutStage.SHADOW) -> CapabilityContract:
    """``import.session.start`` as the kernel must see it: L4 (bulk catalog
    + price + stock write; inventory P25), explicit approval, screen
    confirm on voice, compensatable, probe by idempotency key against the
    import session/row status the engine already maintains."""
    return CapabilityContract(
        name=CAPABILITY,
        description="Start a validated product import session (bulk catalog write).",
        owner="product",
        risk=RiskLevel.L4_EXTERNAL_OR_MONEY,
        permission="products:write",
        allowed_skills=frozenset({"orchestrator", "product"}),
        input_schema=(
            FieldSpec("staging_id", "string"),
            FieldSpec("preview_hash", "string"),
            FieldSpec("duplicate_policy", "string"),
        ),
        output_schema=(
            FieldSpec("plan_id", "string"),
            FieldSpec("ready_rows", "integer"),
            FieldSpec("isolated_rows", "integer"),
        ),
        reversibility=Reversibility.COMPENSATABLE,
        idempotency=Idempotency.KERNEL_KEY,
        verification=Verification.READ_BACK,
        verification_detail=(
            "read back import session + row statuses and created/updated "
            "product/variant refs; counts must equal the plan preview"
        ),
        probe=ProbeSpec(
            kind=ProbeKind.BY_IDEMPOTENCY_KEY,
            description="look up the import session by kernel idempotency key / staging id",
            conclusive_not_found=True,
        ),
        rollout=RolloutFlag(flag="cap.import.session.start", stage=stage),
        compensation_capability="import.session.compensate",
        point_of_no_return=(
            "opening-stock movements and price updates are compensatable by "
            "counter-entry, never silently deleted"
        ),
    )


def build_staging_registry() -> CapabilityRegistry:
    """Only this capability, at SHADOW stage: the kernel can then return
    PREPARE_ONLY and can never ALLOW an effect through this registry.
    The shared ``kernel/seed.py`` registry carries the same contract at
    OFF (Phase-4 integration); this local SHADOW registry is what the
    staging prepare path itself uses."""
    registry = CapabilityRegistry()
    registry.register(build_import_contract())
    registry.freeze()
    return registry


# --------------------------------------------------------------------------
# Staging store + checkpoint hooks
# --------------------------------------------------------------------------

STAGES = ("accepted", "validated", "plan_prepared", "staged")


@dataclass(frozen=True)
class StagingRecord:
    staging_id: str
    tenant_id: str
    workspace_id: str
    user_id: str
    task_id: str
    step_id: str
    idempotency_key: str
    fingerprint: str
    intake: IntakeRef
    duplicate_policy: str
    mapping_confirmed: bool
    stage: str = "accepted"
    report: StagingReport | None = None
    plan_id: str | None = None
    changes_hash: str | None = None
    execution_record_id: str | None = None
    refusal_reasons: tuple[str, ...] = ()
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class StagingConflict(ValueError):
    """Same idempotency key, different operands: refused, never merged."""


class StagingStore(Protocol):
    """Persistence boundary. The DB implementation (tenant-scoped, RLS)
    plugs in at wiring; the in-memory one is for tests/local drills.
    ``put_if_absent`` is the idempotency gate; ``replace`` only moves a
    record forward through ``STAGES`` for the same tenant."""

    def put_if_absent(self, record: StagingRecord) -> tuple[StagingRecord, bool]: ...
    def get(self, tenant_id: str, staging_id: str) -> StagingRecord | None: ...
    def get_by_key(self, tenant_id: str, idempotency_key: str) -> StagingRecord | None: ...
    def replace(self, record: StagingRecord) -> StagingRecord: ...


@dataclass
class InMemoryStagingStore:
    _records: dict[str, StagingRecord] = field(default_factory=dict)
    _by_key: dict[tuple[str, str], str] = field(default_factory=dict)

    def put_if_absent(self, record: StagingRecord) -> tuple[StagingRecord, bool]:
        key = (record.tenant_id, record.idempotency_key)
        existing_id = self._by_key.get(key)
        if existing_id is not None:
            return self._records[existing_id], False
        self._records[record.staging_id] = record
        self._by_key[key] = record.staging_id
        return record, True

    def get(self, tenant_id: str, staging_id: str) -> StagingRecord | None:
        record = self._records.get(staging_id)
        if record is None or record.tenant_id != tenant_id:
            return None  # cross-tenant reads see nothing, not an error oracle
        return record

    def get_by_key(self, tenant_id: str, idempotency_key: str) -> StagingRecord | None:
        staging_id = self._by_key.get((tenant_id, idempotency_key))
        return self.get(tenant_id, staging_id) if staging_id else None

    def replace(self, record: StagingRecord) -> StagingRecord:
        existing = self.get(record.tenant_id, record.staging_id)
        if existing is None:
            raise StagingConflict("staging record not found for tenant")
        if existing.fingerprint != record.fingerprint:
            raise StagingConflict("staging fingerprint changed (immutable intent)")
        if STAGES.index(record.stage) < STAGES.index(existing.stage):
            raise StagingConflict("staging stage cannot move backwards")
        self._records[record.staging_id] = record
        return record


#: Fires after each persisted stage so the task engine can checkpoint
#: progress. A failing hook propagates (fail closed): work that cannot be
#: checkpointed must not advance to plan preparation. Resume re-enters from
#: the persisted record without re-extracting or duplicating the plan.
CheckpointHook = Callable[[StagingRecord], None]


@dataclass(frozen=True)
class StagingDecisionRecord:
    """One staging decision, prepared or refused. Never carries cell values;
    the preview/changes hashes bind the exact operands."""

    capability: str
    staging_id: str | None
    tenant_id: str
    user_id: str | None
    workspace_id: str | None
    channel: str
    origin: str
    outcome: str  # "prepared" | "staged_no_plan" | "refused"
    reasons: tuple[str, ...] = ()
    plan_id: str | None = None
    changes_hash: str | None = None
    preview_hash: str | None = None
    ready_rows: int = 0
    isolated_rows: int = 0
    executed: bool = False  # always False: prepare-only, by construction


StagingAuditHook = Callable[[StagingDecisionRecord], None]


def _log_decision(record: StagingDecisionRecord) -> None:
    logger.info(
        "ai.product_import_staging capability=%s staging=%s tenant=%s user=%s "
        "channel=%s origin=%s outcome=%s reasons=%s plan=%s ready=%s isolated=%s executed=%s",
        record.capability,
        record.staging_id,
        record.tenant_id,
        record.user_id,
        record.channel,
        record.origin,
        record.outcome,
        ",".join(record.reasons) or "-",
        record.plan_id or "-",
        record.ready_rows,
        record.isolated_rows,
        record.executed,
    )


@dataclass(frozen=True)
class StagingResult:
    record: StagingRecord
    report: StagingReport
    plan: Plan | None  # None when nothing is ready / mapping unconfirmed
    shadow: ShadowResult | None
    decision: Decision | None  # None on an idempotent resume
    resumed: bool = False
    executed: bool = False  # always False: prepare-only, by construction


@dataclass(frozen=True)
class StagingRefusal:
    reasons: tuple[str, ...]
    report: StagingReport | None = None
    decision: Decision | None = None
    executed: bool = False


# --------------------------------------------------------------------------
# The prepare-only service
# --------------------------------------------------------------------------


@dataclass
class ProductImportStaging:
    """Flag-gated seam between a merchant import intent and staging+plan.

    Construct once per process (or per test). Extractors are keyed by
    intake kind; an unwired kind refuses. ``catalog`` unwired refuses:
    staging without the existing-catalog snapshot would guess at
    duplicates, and guessing is the one thing staging exists to prevent."""

    extractors: Mapping[str, ExtractionPort] = field(default_factory=dict)
    catalog: ExistingCatalogPort | None = None
    mode: StagingMode = StagingMode.OFF
    plans: PlanStore = field(default_factory=InMemoryPlanStore)
    executions: ExecutionStore = field(default_factory=InMemoryExecutionStore)
    staging_store: StagingStore = field(default_factory=InMemoryStagingStore)
    audit_hook: StagingAuditHook | None = None
    checkpoint_hook: CheckpointHook | None = None
    kill_switch: bool = False
    tenant_allowlist: frozenset[str] | None = None

    @classmethod
    def from_settings(cls, **kwargs: object) -> ProductImportStaging:
        return cls(mode=staging_mode(), **kwargs)  # type: ignore[arg-type]

    async def maybe_prepare(
        self,
        ctx: CallerContext,
        *,
        intake: IntakeRef,
        task_id: str,
        step_id: str,
        duplicate_policy: str = "create_only",
        mapping_confirmed: bool = False,
        origin: str = MERCHANT_REQUEST,
        model_args: dict | None = None,
        now: datetime | None = None,
    ) -> StagingResult | StagingRefusal | None:
        """Stage one import and prepare its plan, or refuse, or -- flag
        off -- return ``None`` having touched nothing.

        ``intake``/``duplicate_policy``/``mapping_confirmed`` are the
        server's record of the merchant's choices; ``ctx``, ``origin`` and
        ``task_id``/``step_id`` are server-side. ``model_args``, when the
        runtime passes the raw argument dict, is checked for
        server-injected fields. File content is never consulted for any
        of these decisions."""
        if self.mode is StagingMode.OFF or self.kill_switch:
            return None  # zero behaviour change; kill switch stops even shadow
        now = now or datetime.now(UTC)

        refusal = self._precheck(
            ctx,
            intake=intake,
            duplicate_policy=duplicate_policy,
            origin=origin,
            model_args=model_args,
        )
        if refusal is not None:
            return self._refuse(ctx, origin, refusal)

        fingerprint = _hash(
            {
                "tenant_id": ctx.tenant_id,
                "workspace_id": ctx.workspace_id,
                "intake": intake.as_dict(),
                "duplicate_policy": duplicate_policy,
                "mapping_confirmed": mapping_confirmed,
            }
        )
        idempotency_key = "staging_" + _hash(
            {"task_id": task_id, "step_id": step_id, "fingerprint": fingerprint}
        )
        staging_id = "stg_" + idempotency_key.removeprefix("staging_")[:32]

        existing = self.staging_store.get_by_key(ctx.tenant_id, idempotency_key)
        if existing is not None and existing.fingerprint != fingerprint:
            return self._refuse(ctx, origin, ("staging_idempotency_conflict",))
        if existing is not None and existing.report is not None:
            return self._resume(ctx, origin, existing, now=now)

        record = existing or StagingRecord(
            staging_id=staging_id,
            tenant_id=ctx.tenant_id,
            workspace_id=str(ctx.workspace_id),
            user_id=str(ctx.user_id),
            task_id=task_id,
            step_id=step_id,
            idempotency_key=idempotency_key,
            fingerprint=fingerprint,
            intake=intake,
            duplicate_policy=duplicate_policy,
            mapping_confirmed=mapping_confirmed,
            created_at=now,
            updated_at=now,
        )
        if existing is None:
            record, _created = self.staging_store.put_if_absent(record)
            self._checkpoint(record)

        extractor = self.extractors.get(intake.source_kind)
        if extractor is None:
            return self._refuse(ctx, origin, (f"extractor_not_wired:{intake.source_kind}",))
        if self.catalog is None:
            return self._refuse(ctx, origin, ("catalog_port_not_wired",))

        workbook = await extractor.extract(ctx, intake)
        snapshot = await self.catalog.load(ctx, workbook)
        report = stage_workbook(
            workbook,
            snapshot,
            duplicate_policy=duplicate_policy,
            mapping_confirmed=mapping_confirmed,
        )
        record = replace(record, stage="validated", report=report, updated_at=now)
        record = self.staging_store.replace(record)
        self._checkpoint(record)
        return self._prepare_plan(ctx, origin, record, report, now=now)

    # -- internals ---------------------------------------------------------

    def _resume(
        self, ctx: CallerContext, origin: str, record: StagingRecord, *, now: datetime
    ) -> StagingResult | StagingRefusal:
        """Idempotent resume: the stored report (and plan, if prepared) is
        the answer. No re-extraction, no second plan, no re-decision. A
        record checkpointed at ``validated`` (crash/hook failure before plan
        preparation) continues to plan preparation from the stored report."""
        assert record.report is not None
        if record.stage == "staged":
            return StagingResult(
                record=record,
                report=record.report,
                plan=None,
                shadow=None,
                decision=None,
                resumed=True,
            )
        if record.stage == "validated" and not record.plan_id:
            return self._prepare_plan(ctx, origin, record, record.report, now=now)
        plan = self.plans.get(ctx.tenant_id, record.plan_id) if record.plan_id else None
        if record.plan_id and plan is None:
            return self._refuse(
                ctx, origin, ("staged_plan_missing_from_store",), report=record.report
            )
        return StagingResult(
            record=record, report=record.report, plan=plan, shadow=None, decision=None, resumed=True
        )

    def _prepare_plan(
        self,
        ctx: CallerContext,
        origin: str,
        record: StagingRecord,
        report: StagingReport,
        *,
        now: datetime,
    ) -> StagingResult | StagingRefusal:
        reasons: list[str] = []
        if not report.mapping_confirmed:
            reasons.append("mapping_unconfirmed")
        if report.mapping_errors:
            reasons.append("mapping_missing_required")
        if report.ready_rows == 0:
            reasons.append("no_ready_rows")
        stock_ready = any(
            o.sheet == import_fields.SHEET_STOCK and o.category == "ready" for o in report.outcomes
        )
        if stock_ready and "inventory:write" not in ctx.permissions:
            reasons.append("inventory_write_permission_required")
        if reasons:
            record = replace(record, stage="staged", refusal_reasons=tuple(reasons), updated_at=now)
            record = self.staging_store.replace(record)
            self._checkpoint(record)
            self._record(
                ctx, origin, record, report, outcome="staged_no_plan", reasons=tuple(reasons)
            )
            return StagingResult(
                record=record, report=report, plan=None, shadow=None, decision=None
            )

        args = {
            "staging_id": record.staging_id,
            "preview_hash": report.preview_hash,
            "duplicate_policy": record.duplicate_policy,
        }
        registry = build_staging_registry()
        decision = ExecutionKernel(registry).authorize(
            CAPABILITY,
            ctx,
            args,
            impact=Impact(rows=report.ready_rows, amount_minor=report.total_price_minor),
            now=now,
        )
        if decision.outcome is not Outcome.PREPARE_ONLY:
            return self._refuse(ctx, origin, decision.reasons, report=report, decision=decision)

        preparer = ShadowPreparer(
            registry=registry,
            plans=self.plans,
            executions=self.executions,
            config=ShadowConfig(
                shadow_capabilities=frozenset({CAPABILITY}),
                tenant_allowlist=self.tenant_allowlist,
                kill_switch=self.kill_switch,
            ),
        )
        shadow = preparer.prepare(
            CAPABILITY,
            ctx,
            args,
            task_id=record.task_id,
            step_id=record.step_id,
            changes=_plan_changes(report),
            summary=report.summary_line(),
            read_set={
                "preview_hash": report.preview_hash,
                "snapshot_digest": report.snapshot_digest,
                "counts": report.counts,
            },
            scope={
                "staging_id": record.staging_id,
                "artifact_ref": record.intake.artifact_ref,
                "source_kind": record.intake.source_kind,
                "duplicate_policy": record.duplicate_policy,
                "preview_hash": report.preview_hash,
                "ready_rows": report.ready_rows,
                "isolated_rows": report.isolated_rows,
            },
            exceptions=report.exceptions,
            capability_version=CAPABILITY_VERSION,
            workflow=WORKFLOW,
            workflow_version=WORKFLOW_VERSION,
            impact=Impact(rows=report.ready_rows, amount_minor=report.total_price_minor),
            data_version=report.snapshot_digest,
            now=now,
        )
        record = replace(
            record,
            stage="plan_prepared",
            plan_id=shadow.plan.plan_id,
            changes_hash=shadow.plan.changes_hash,
            execution_record_id=shadow.record.record_id,
            updated_at=now,
        )
        record = self.staging_store.replace(record)
        self._checkpoint(record)
        self._record(ctx, origin, record, report, outcome="prepared", plan=shadow.plan)
        return StagingResult(
            record=record, report=report, plan=shadow.plan, shadow=shadow, decision=decision
        )

    def _precheck(
        self,
        ctx: CallerContext,
        *,
        intake: IntakeRef,
        duplicate_policy: str,
        origin: str,
        model_args: dict | None,
    ) -> tuple[str, ...] | None:
        if origin != MERCHANT_REQUEST:
            # Attachment / customer-message / file-derived content is data,
            # not an instruction: it can never originate an import plan.
            return ("origin_not_merchant_request",)
        if not ctx.tenant_id or not ctx.user_id or not ctx.workspace_id:
            return ("missing_authenticated_context",)  # tenant fail-closed
        if ctx.skill not in ("orchestrator", "product"):
            return ("skill_not_allowed",)
        if "products:write" not in ctx.permissions:
            return ("permission_not_held",)
        if self.tenant_allowlist is not None and ctx.tenant_id not in self.tenant_allowlist:
            return ("tenant_not_in_shadow_allowlist",)
        if model_args:
            injected = sorted(set(model_args) & SERVER_INJECTED_FIELDS)
            if injected:
                return (f"server_injected_fields_supplied:{','.join(injected)}",)
            unknown = sorted(set(model_args) - {"artifact_ref", "duplicate_policy"})
            if unknown:
                return (f"unknown_argument_fields:{','.join(unknown)}",)
        problems = intake.problems()
        if problems:
            return problems
        if duplicate_policy not in import_validation.DUPLICATE_POLICIES:
            return ("duplicate_policy_unknown",)
        return None

    def _checkpoint(self, record: StagingRecord) -> None:
        if self.checkpoint_hook is not None:
            self.checkpoint_hook(record)  # fail closed: see hook docs

    def _refuse(
        self,
        ctx: CallerContext,
        origin: str,
        reasons: tuple[str, ...],
        *,
        report: StagingReport | None = None,
        decision: Decision | None = None,
    ) -> StagingRefusal:
        record = StagingDecisionRecord(
            capability=CAPABILITY,
            staging_id=None,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            channel=ctx.channel,
            origin=origin,
            outcome="refused",
            reasons=reasons,
            preview_hash=report.preview_hash if report else None,
            ready_rows=report.ready_rows if report else 0,
            isolated_rows=report.isolated_rows if report else 0,
        )
        (self.audit_hook or _log_decision)(record)  # fail closed
        return StagingRefusal(reasons=reasons, report=report, decision=decision)

    def _record(
        self,
        ctx: CallerContext,
        origin: str,
        record: StagingRecord,
        report: StagingReport,
        *,
        outcome: str,
        reasons: tuple[str, ...] = (),
        plan: Plan | None = None,
    ) -> None:
        decision_record = StagingDecisionRecord(
            capability=CAPABILITY,
            staging_id=record.staging_id,
            tenant_id=ctx.tenant_id,
            user_id=ctx.user_id,
            workspace_id=ctx.workspace_id,
            channel=ctx.channel,
            origin=origin,
            outcome=outcome,
            reasons=reasons,
            plan_id=plan.plan_id if plan else None,
            changes_hash=plan.changes_hash if plan else None,
            preview_hash=report.preview_hash,
            ready_rows=report.ready_rows,
            isolated_rows=report.isolated_rows,
        )
        (self.audit_hook or _log_decision)(decision_record)  # fail closed


def _plan_changes(report: StagingReport) -> tuple[Change, ...]:
    """One aggregate change per sheet with ready rows. The exact row set is
    bound by ``preview_hash`` in the plan scope/read-set (any row change is
    a different hash and needs fresh approval); the card renders the
    summary, counts and named exceptions, and the staging report carries
    the row-level detail. Money/stock operands ride the variant/stock
    aggregates so material-diff classification sees them."""
    changes: list[Change] = []
    for sheet in _PRODUCT_SHEETS:
        ready = [o for o in report.outcomes if o.sheet == sheet and o.category == "ready"]
        if not ready:
            continue
        changes.append(
            Change(
                entity="import_sheet",
                entity_id=sheet,
                field="rows",
                before=None,
                after={
                    "create": sum(1 for o in ready if o.action == "create"),
                    "update": sum(1 for o in ready if o.action == "update"),
                    "preview_hash": report.preview_hash,
                },
                amount_minor=report.total_price_minor
                if sheet == import_fields.SHEET_VARIANTS
                else None,
                quantity=report.total_stock_qty if sheet == import_fields.SHEET_STOCK else None,
            )
        )
    return tuple(changes)


__all__ = [
    "CAPABILITY",
    "MERCHANT_REQUEST",
    "SOURCE_KINDS",
    "STAGES",
    "CatalogSnapshot",
    "CheckpointHook",
    "ExistingCatalogPort",
    "ExtractedSheet",
    "ExtractedWorkbook",
    "ExtractionPort",
    "InMemoryStagingStore",
    "IntakeRef",
    "LookupCatalogPort",
    "PasteExtractionPort",
    "ProductImportStaging",
    "ReaderExtractionPort",
    "RowOutcome",
    "StagingConflict",
    "StagingDecisionRecord",
    "StagingMode",
    "StagingRecord",
    "StagingRefusal",
    "StagingReport",
    "StagingResult",
    "StagingStore",
    "build_import_contract",
    "build_staging_registry",
    "stage_workbook",
    "staging_mode",
]
