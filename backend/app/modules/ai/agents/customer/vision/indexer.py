"""Vision indexer (spec §12.6) — offline embedding of approved product media.

One vector per approved catalog image, pinned to the embedding model by the
UNIQUE constraint (uq_product_embeddings_image_model_version): re-running is
an idempotent upsert, and a provider-model change is a full re-index by
construction — a row for the old model simply stops matching retrieval's
model filter. Catalog reads ride parameter-bound ``sa.text()`` SQL (the
read-model precedent; a NEW cross-module import site would raise the boundary
ratchet), and only images of SELLABLE products are embedded, so retrieval can
never surface a draft or archived product.
"""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ExternalProviderError
from app.core.storage import get_storage
from app.modules.ai.agents.customer.vision.retrieval import MODEL_VERSION
from app.modules.ai.models import ProductEmbedding
from app.modules.ai.providers import MultimodalContent
from app.modules.ai.tools import sellable_product_statuses

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.modules.ai.providers import MultimodalEmbeddingProvider

# The search_path the ADMIN connection must resolve bare names through —
# the application's path verbatim (migrations/search_path.py
# MIGRATION_SEARCH_PATH, fe2026120529/fe2026120802): commerce tables
# (products, product_images, product_embeddings) live in ``apparel``,
# owner-console objects in ``platform``, identity tables in ``public``,
# pgvector in ``extensions``. The app role carries this path as a role
# setting, but the admin (``postgres``) role does NOT — its own setting is
# ``"$user", public, extensions`` — so a bare ``FROM product_images`` on
# the admin connection dies with UndefinedTable (or, worse, silently reads
# a stale ``public`` copy if one ever exists). The sweep therefore sets
# the path on its admin connection before enumerating, exactly like the
# migration connection does; the SQL itself stays bare-named and no
# ``public`` copies are created.
ADMIN_SEARCH_PATH = "apparel, platform, public, extensions"

# Cross-tenant enumeration for the sweep: every tenant holding a sellable
# product image that lacks an embedding for the current model+version.
# Bare table names on purpose — resolution is the connection's
# search_path (see ADMIN_SEARCH_PATH), never a schema qualifier.
_TENANTS_MISSING_SQL = sa.text(
    """
    SELECT DISTINCT pi.tenant_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND NOT EXISTS (
          SELECT 1 FROM product_embeddings pe
          WHERE pe.product_image_id = pi.id
            AND pe.model = :model
            AND pe.model_version = :model_version
      )
    """
)


async def _apply_admin_search_path(conn) -> None:
    """Pin the admin connection to the application's search_path.

    ``set_config`` with the value as a bind parameter, not ``SET`` — SET
    is a utility statement and rejects ``$1`` placeholders (the same
    reason migrations/search_path.py and app.core.db.bind_tenant use
    set_config). Session-scoped (``is_local=false``): the enumeration
    runs outside a tenant transaction, and the connection is disposed
    with the throwaway admin engine right after, so nothing leaks into
    the app pool. Postgres silently skips schemas that do not exist yet,
    so this is safe on a fresh database too.
    """
    await conn.execute(
        sa.text("SELECT set_config('search_path', :path, false)"),
        {"path": ADMIN_SEARCH_PATH},
    )


async def _enumerate_tenants_missing_embeddings(
    admin_engine,
    *,
    sellable: list[str],
    model: str,
    model_version: str = MODEL_VERSION,
) -> list[uuid.UUID]:
    """Enumerate tenants with unindexed sellable images, cross-tenant.

    Runs on the ADMIN connection (RLS would hide every row from an
    unbound app-role session) with the search_path pinned FIRST — before
    any bare-named table is touched.
    """
    async with admin_engine.connect() as conn:
        await _apply_admin_search_path(conn)
        return (
            (
                await conn.execute(
                    _TENANTS_MISSING_SQL,
                    {
                        "sellable": sellable,
                        "model": model,
                        "model_version": model_version,
                    },
                )
            )
            .scalars()
            .all()
        )


_IMAGES_SQL = sa.text(
    """
    SELECT pi.id    AS image_id,
           pi.url   AS url,
           pi.alt   AS alt,
           pi.product_id AS product_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
    ORDER BY pi.id
    """
)

# Reconciliation variant: ONLY images lacking an embedding for the CURRENT
# model+version. A model change empties the matching set (new model_version
# matches nothing) and the sweep re-indexes the whole catalog by itself —
# the same lever a manual full re-index used to pull.
_IMAGES_MISSING_SQL = sa.text(
    """
    SELECT pi.id    AS image_id,
           pi.url   AS url,
           pi.alt   AS alt,
           pi.product_id AS product_id
    FROM product_images pi
    JOIN products p ON p.id = pi.product_id
    WHERE pi.tenant_id = :tenant_id
      AND p.status = ANY(:sellable)
      AND pi.url IS NOT NULL
      AND pi.url <> ''
      AND NOT EXISTS (
          SELECT 1 FROM product_embeddings pe
          WHERE pe.product_image_id = pi.id
            AND pe.model = :model
            AND pe.model_version = :model_version
      )
    ORDER BY pi.id
    """
)


async def index_product_images(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    batch_size: int = 16,
    model_version: str = MODEL_VERSION,
    only_missing: bool = False,
    _provider: MultimodalEmbeddingProvider | None = None,
    _client=None,
) -> dict:
    """Embed every approved product image and upsert its vector.

    Idempotent: a second run over unchanged images rewrites the same rows
    (ON CONFLICT on image+model+version) and reports the same totals. Each
    item carries the image plus its alt text when present — the same
    image+caption shape the retrieval query embeds, so both sides land in
    one vector space.
    """
    settings = get_settings()
    statuses = sorted(sellable_product_statuses())

    params: dict = {"tenant_id": str(tenant_id), "sellable": statuses}
    if only_missing:
        params.update(model=settings.ai_embedding_vision_model, model_version=model_version)
        rows = (await session.execute(_IMAGES_MISSING_SQL, params)).all()
    else:
        rows = (await session.execute(_IMAGES_SQL, params)).all()

    indexed = 0
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        contents = []
        for row in chunk:
            image_url = get_storage().resolve_product_image_url(row.url, tenant_id=tenant_id)
            if row.alt:
                contents.append(MultimodalContent(image=image_url, text=row.alt))
            else:
                contents.append(MultimodalContent(image=image_url))

        async def _embed(subset: list[MultimodalContent]) -> list[list[float]]:
            if _provider is not None:
                return await _provider.embed(
                    base_url=settings.ai_embedding_vision_base_url,
                    api_key=settings.ai_embedding_vision_api_key,
                    model=settings.ai_embedding_vision_model,
                    contents=subset,
                    expected_dimensions=settings.ai_embedding_vision_dimensions,
                    _client=_client,
                )
            # Governed default (see retrieval): budget, egress, breaker, record.
            from app.modules.ai.gateway import AIGateway

            return await AIGateway().embed_vision(
                session, tenant_id, contents=subset, _client=_client
            )

        try:
            vectors = await _embed(contents)
            embedded = list(zip(chunk, vectors, strict=True))
        except ExternalProviderError:
            if len(contents) == 1:
                raise
            # One dead image URL (a demo seed pointing at a deleted photo, a
            # moved asset) used to fail the WHOLE chunk — every sweep retried
            # the same batch, the tenant's healthy images never indexed, and
            # the vision feature stayed blind to the entire catalog. Isolate:
            # embed one by one, so a dead URL costs only itself.
            embedded = []
            for row, content in zip(chunk, contents, strict=True):
                try:
                    (vector,) = await _embed([content])
                    embedded.append((row, vector))
                except ExternalProviderError as exc:
                    logger.warning(
                        "vision.indexing_image_unreachable image=%s product=%s (%s)",
                        row.image_id,
                        row.product_id,
                        str(exc)[:120],
                    )
            if not embedded:
                raise
        for row, vector in embedded:
            content_kind = "image+text" if row.alt else "image"
            stmt = (
                pg_insert(ProductEmbedding)
                .values(
                    tenant_id=tenant_id,
                    product_image_id=row.image_id,
                    product_id=row.product_id,
                    vector=vector,
                    model=settings.ai_embedding_vision_model,
                    model_version=model_version,
                    content_kind=content_kind,
                )
                .on_conflict_do_update(
                    index_elements=["product_image_id", "model", "model_version"],
                    set_={"vector": vector, "content_kind": content_kind},
                )
            )
            await session.execute(stmt)
            indexed += 1
    await session.flush()
    return {
        "indexed": indexed,
        "batches": (len(rows) + batch_size - 1) // batch_size,
    }


async def sweep_unindexed_product_images(*, batch_size: int = 16) -> int:
    """6.3's operational half: keep the catalog's embeddings current FOREVER.

    ``index_product_images`` existed only as a manual CLI, so production sat
    at images=1 / embeddings=0 — the vision feature silently matched nothing.
    This sweep enumerates every tenant holding sellable product images that
    lack an embedding for the CURRENT model, indexes them through the
    governed gateway (budget, egress, breaker, record), and commits per
    tenant so one tenant's provider failure cannot roll the others back.

    Idempotent by construction: the ``only_missing`` selection plus the
    UNIQUE (image, model, version) upsert mean the hourly run is the initial
    backfill, the reconciliation for failed batches, and the model-change
    re-index — the same lever a manual full re-index used to pull.
    """
    import logging

    from sqlalchemy.ext.asyncio import create_async_engine

    from app.core.db import SessionLocal, bind_tenant

    logger = logging.getLogger(__name__)
    settings = get_settings()
    statuses = sorted(sellable_product_statuses())
    indexed_total = 0

    # The enumeration is CROSS-TENANT by definition, and product_images is a
    # tenant-scoped RLS table: an unbound app-role session sees zero rows.
    # Catalog enumeration therefore rides the ADMIN connection (the same role
    # the migration itself runs under); per-tenant indexing stays on the app
    # role with the GUC bound. The admin role does not carry the app's
    # search_path, so _enumerate_tenants_missing_embeddings pins it
    # (ADMIN_SEARCH_PATH) before the bare-named catalog tables are read.
    admin_engine = create_async_engine(settings.database_url_admin)
    try:
        tenant_ids = await _enumerate_tenants_missing_embeddings(
            admin_engine,
            sellable=statuses,
            model=settings.ai_embedding_vision_model,
            model_version=MODEL_VERSION,
        )
    finally:
        await admin_engine.dispose()

    for tenant_id in tenant_ids:
        try:
            async with SessionLocal() as session:
                await bind_tenant(session, tenant_id)
                stats = await index_product_images(
                    session,
                    tenant_id,
                    batch_size=batch_size,
                    only_missing=True,
                )
                await session.commit()
                indexed_total += stats["indexed"]
        except Exception:  # noqa: BLE001 — one tenant's provider must not stop the rest
            logger.warning("vision.indexing_sweep_failed tenant=%s", tenant_id, exc_info=True)
    return indexed_total
