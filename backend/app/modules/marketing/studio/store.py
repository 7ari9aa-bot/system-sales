"""Async persistence for studio specs/revisions/artifacts/approvals.

Every query filters ``tenant_id`` explicitly in addition to FORCE RLS, so a
missing tenant binding fails closed in the service layer too. The store
flushes and never commits; the caller owns the transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .approval import Approval
from .compiler import CompiledContent, spec_hash
from .models import (
    MarketingStudioApproval,
    MarketingStudioArtifact,
    MarketingStudioRevision,
    MarketingStudioSpec,
)
from .render import RenderedArtifact
from .revisions import Revision
from .spec import ContentSpec, to_canonical


class StudioStore:
    def __init__(self, session: AsyncSession):
        self._s = session

    async def get_spec(
        self, *, tenant_id: uuid.UUID, spec_id: str, for_update: bool = False
    ) -> MarketingStudioSpec | None:
        query = select(MarketingStudioSpec).where(
            MarketingStudioSpec.tenant_id == tenant_id,
            MarketingStudioSpec.spec_id == spec_id,
        )
        if for_update and self._s.bind is not None and self._s.bind.dialect.name == "postgresql":
            # Decide/edit/schedule are check-then-act on status; without
            # the row lock two concurrent calls can both pass the
            # status check (double decision, double schedule).
            query = query.with_for_update()
        result = await self._s.execute(query)
        return result.scalar_one_or_none()

    async def list_specs(
        self,
        *,
        tenant_id: uuid.UUID,
        status: str | None = None,
        limit: int = 50,
    ) -> list[MarketingStudioSpec]:
        query = (
            select(MarketingStudioSpec)
            .where(MarketingStudioSpec.tenant_id == tenant_id)
            .order_by(MarketingStudioSpec.updated_at.desc())
            .limit(max(1, min(limit, 200)))
        )
        if status:
            query = query.where(MarketingStudioSpec.status == status)
        result = await self._s.execute(query)
        return list(result.scalars().all())

    async def save_new_spec(
        self,
        *,
        tenant_id: uuid.UUID,
        workspace_id: uuid.UUID | None,
        spec: ContentSpec,
        revision: Revision,
        status: str = "in_review",
    ) -> MarketingStudioSpec:
        row = MarketingStudioSpec(
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            spec_id=spec.spec_id,
            status=status,
            current_revision=revision.revision_number,
            spec_canonical=to_canonical(spec),
            spec_hash=spec_hash(spec),
            product_id=spec.intent.product_id,
            valid_until=spec.valid_until,
            authored_by=spec.provenance.authored_by,
        )
        self._s.add(row)
        await self._s.flush()
        self._s.add(
            MarketingStudioRevision(
                tenant_id=tenant_id,
                spec_row_id=row.id,
                revision_number=revision.revision_number,
                parent_revision_hash=revision.parent_revision_hash,
                revision_hash=revision.revision_hash,
                spec_hash=revision.spec_hash,
                author=revision.author,
                diff=revision.diff_from_parent.to_canonical(),
                spec_canonical=to_canonical(spec),
            )
        )
        await self._s.flush()
        return row

    async def save_revision(
        self,
        *,
        tenant_id: uuid.UUID,
        row: MarketingStudioSpec,
        spec: ContentSpec,
        revision: Revision,
        status: str = "in_review",
    ) -> MarketingStudioSpec:
        if row.tenant_id != tenant_id:
            raise PermissionError("spec belongs to another tenant")
        row.spec_canonical = to_canonical(spec)
        row.spec_hash = spec_hash(spec)
        row.product_id = spec.intent.product_id
        row.authored_by = spec.provenance.authored_by
        row.current_revision = revision.revision_number
        row.status = status
        row.valid_until = spec.valid_until
        # A material edit invalidates any prior compile/approval binding.
        row.compile_hash = None
        row.facts_fingerprint = None
        self._s.add(
            MarketingStudioRevision(
                tenant_id=tenant_id,
                spec_row_id=row.id,
                revision_number=revision.revision_number,
                parent_revision_hash=revision.parent_revision_hash,
                revision_hash=revision.revision_hash,
                spec_hash=revision.spec_hash,
                author=revision.author,
                diff=revision.diff_from_parent.to_canonical(),
                spec_canonical=to_canonical(spec),
            )
        )
        await self._s.flush()
        return row

    async def record_compile(
        self,
        *,
        tenant_id: uuid.UUID,
        row: MarketingStudioSpec,
        compiled: CompiledContent,
        artifacts: tuple[RenderedArtifact, ...],
        storage_refs: dict[str, str] | None = None,
    ) -> None:
        if row.tenant_id != tenant_id:
            raise PermissionError("spec belongs to another tenant")
        row.compile_hash = compiled.compile_hash
        row.facts_fingerprint = compiled.facts_fingerprint
        refs = storage_refs or {}
        for artifact in artifacts:
            self._s.add(
                MarketingStudioArtifact(
                    tenant_id=tenant_id,
                    spec_row_id=row.id,
                    revision_number=row.current_revision,
                    channel=artifact.channel,
                    target_format=artifact.target_format,
                    position=getattr(artifact, "position", 0),
                    width=artifact.width,
                    height=artifact.height,
                    artifact_hash=artifact.artifact_hash,
                    renderer_version=artifact.renderer_version,
                    storage_ref=refs.get(artifact.artifact_hash),
                )
            )
        await self._s.flush()

    async def record_decision(
        self,
        *,
        tenant_id: uuid.UUID,
        row: MarketingStudioSpec,
        decision: str,
        decided_by: str,
        decided_at: datetime,
        approval: Approval | None = None,
        reason: str | None = None,
    ) -> MarketingStudioApproval:
        if row.tenant_id != tenant_id:
            raise PermissionError("spec belongs to another tenant")
        record = MarketingStudioApproval(
            tenant_id=tenant_id,
            spec_row_id=row.id,
            decision=decision,
            spec_hash=approval.spec_hash if approval else row.spec_hash,
            compile_hash=approval.compile_hash if approval else row.compile_hash,
            facts_fingerprint=(approval.facts_fingerprint if approval else row.facts_fingerprint),
            artifact_hashes=list(approval.artifact_hashes) if approval else [],
            decided_by=decided_by,
            decided_at=decided_at,
            valid_until=approval.valid_until if approval else None,
            reason=reason,
        )
        self._s.add(record)
        row.status = {
            "approved": "approved",
            "rejected": "rejected",
            "changes_requested": "changes_requested",
            "invalidated": "in_review",
        }[decision]
        await self._s.flush()
        return record

    async def latest_approval(
        self, *, tenant_id: uuid.UUID, row: MarketingStudioSpec
    ) -> MarketingStudioApproval | None:
        # Latest DECISION wins: an approval followed by an
        # invalidation (facts drifted) is not an approval anymore.
        # Filtering to decision='approved' resurrected dead approvals.
        result = await self._s.execute(
            select(MarketingStudioApproval)
            .where(
                MarketingStudioApproval.tenant_id == tenant_id,
                MarketingStudioApproval.spec_row_id == row.id,
            )
            .order_by(MarketingStudioApproval.decided_at.desc())
            .limit(1)
        )
        latest = result.scalar_one_or_none()
        if latest is None or latest.decision != "approved":
            return None
        return latest
