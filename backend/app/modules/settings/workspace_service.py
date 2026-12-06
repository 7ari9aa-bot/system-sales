"""Workspace settings object (settings-system Phase 2, G1).

The workspace is the organisation/billing boundary, and this is its
settings object: overrides-only rows in ``workspace_settings`` (same JSONB
``{"v": ...}`` shape as ``tenant_settings``), defaults in the registry,
inheritance workspace -> store.

* Writes go here only, through :class:`WorkspaceSettingsService`. The
  generic ``/settings/*`` engine still accepts ``scope=workspace`` writes
  into ``tenant_settings`` for backwards compatibility, but those rows are
  legacy: a workspace-store row wins over them on read (see
  ``SettingsService._load_overrides``).
* Reads resolve at workspace scope through the same engine
  (``resolve_many(..., scope=Scope.WORKSPACE)``), so the answer carries
  the same scope/inherited/default marks the rest of the Center reads.
* The four keys below are the workspace-general keys (map §4.1 section 5):
  the organisation defaults plus the business vertical. Anything else —
  in particular every ``billing.*`` key, which is approval-gated and owned
  by owner + billing_manager — is refused here and stays on its own path.
  ``currency`` is deliberately NOT a workspace key: it is a tenant column
  with its own PUT endpoint, and the workspace page links to it read-only.

The service never commits; the caller owns the transaction (AGENTS.md
rule 6). Every write appends a ``workspace_settings_history`` row and a
``settings.changed`` outbox event, exactly like the tenant engine.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ValidationError
from app.core.events.writer import add_outbox_event
from app.modules.settings.models import WorkspaceSetting, WorkspaceSettingHistory
from app.modules.settings.policy import authorize_write
from app.modules.settings.registry import (
    ApplyMode,
    Scope,
    get_definition,
)
from app.modules.settings.scope_graph import require_scope_entity
from app.modules.settings.service import ResolvedSetting, SettingsService

#: The keys the workspace object owns (map §4.1 section 5, "عام"). Every
#: one of them allows Scope.WORKSPACE in the registry; a key that does not
#: is refused here rather than silently stored where no reader looks.
WORKSPACE_SETTINGS_KEYS: tuple[str, ...] = (
    "organization.default_language",
    "organization.brand_color",
    "organization.fiscal_year_start_month",
    "business.vertical",
)


class WorkspaceSettingsService:
    """Read and write the calling tenant's workspace settings."""

    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID) -> None:
        self._session = session
        self._tenant_id = tenant_id

    async def workspace_id(self) -> uuid.UUID:
        """The workspace that owns this tenant (tenants.workspace_id).

        Raw SQL, not the identity ORM: settings must not import identity
        (the two modules are in the same cyclic SCC — see
        app.core.settings_read's docstring — and the boundary test counts
        every new cross-module edge).
        """
        row = (
            await self._session.execute(
                text("SELECT workspace_id FROM tenants WHERE id = :tid"),
                {"tid": self._tenant_id},
            )
        ).scalar_one_or_none()
        if row is None:
            raise ValidationError(f"tenant {self._tenant_id} has no workspace")
        return row

    async def resolved(self, *, user_id: uuid.UUID | None = None) -> dict[str, ResolvedSetting]:
        """The workspace's effective values for every workspace key.

        Resolved at workspace scope through the engine, so the workspace
        store, legacy workspace rows, tenant overrides and registry
        defaults all participate in the documented order. The history id
        is the workspace store's own latest revision (the engine's
        ``latest_history_id`` only covers ``tenant_settings_history``).
        """
        ws_id = await self.workspace_id()
        service = SettingsService(self._session, self._tenant_id)
        out = await service.resolve_many(
            list(WORKSPACE_SETTINGS_KEYS), scope=Scope.WORKSPACE, scope_id=ws_id
        )
        history_ids = await self._latest_history_ids(ws_id)
        return {
            key: ResolvedSetting(
                key=r.key,
                value=r.value,
                scope=r.scope,
                scope_id=r.scope_id,
                is_inherited=r.is_inherited,
                is_default=r.is_default,
                latest_history_id=history_ids.get(key),
                definition=r.definition,
            )
            for key, r in out.items()
        }

    async def set(
        self,
        key: str,
        value: Any,
        *,
        user_id: uuid.UUID | None = None,
        permissions: Collection[str] | None = None,
        reason: str | None = None,
        expected_history_id: uuid.UUID | None = None,
    ) -> WorkspaceSetting:
        """Set one workspace key. Creates or updates the override row."""
        if key not in WORKSPACE_SETTINGS_KEYS:
            raise ValidationError(
                f"{key}: not a workspace setting "
                f"(workspace keys: {', '.join(WORKSPACE_SETTINGS_KEYS)})"
            )
        defn = get_definition(key)
        # Approval-gated keys never land here directly: they go through a
        # change request like every other direct write (service.set §172).
        # None of the four workspace keys is gated today; the check is the
        # guard for the day one of them becomes one.
        if defn.apply_mode == ApplyMode.APPROVAL_REQUIRED:
            raise ValidationError(
                f"{key}: this setting requires approval. "
                "Submit a change request via POST /settings/change-requests instead."
            )
        ws_id = await self.workspace_id()
        await require_scope_entity(self._session, self._tenant_id, Scope.WORKSPACE, ws_id)
        if permissions is not None:
            authorize_write(defn, Scope.WORKSPACE, ws_id, permissions=permissions, user_id=user_id)
        try:
            validated = defn.validate(value)
        except ValueError as exc:
            raise ValidationError(str(exc)) from None
        new_value = {"v": validated}

        existing = (
            await self._session.execute(
                select(WorkspaceSetting)
                .where(
                    WorkspaceSetting.workspace_id == ws_id,
                    WorkspaceSetting.key == key,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()

        if expected_history_id is not None:
            latest = await self._latest_history_id(ws_id, key)
            if latest is not None and latest != expected_history_id:
                raise ConflictError(
                    f"{key}: settings changed by another user; reload and try again",
                    details={"conflicting_keys": [key]},
                )
        if existing is not None:
            if existing.value == new_value:
                return existing  # nothing changed, nothing to record
            old_value = existing.value
            existing.value = new_value
            existing.updated_by = user_id
            row = existing
            await self._session.flush()
        else:
            insert_id = (
                await self._session.execute(
                    pg_insert(WorkspaceSetting)
                    .values(
                        workspace_id=ws_id,
                        key=key,
                        value=new_value,
                        updated_by=user_id,
                    )
                    .on_conflict_do_nothing(constraint="uq_workspace_settings_workspace_key")
                    .returning(WorkspaceSetting.id)
                )
            ).scalar_one_or_none()
            if insert_id is None:
                winner = (
                    await self._session.execute(
                        select(WorkspaceSetting)
                        .where(
                            WorkspaceSetting.workspace_id == ws_id,
                            WorkspaceSetting.key == key,
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if winner is None:
                    raise ConflictError(
                        f"{key}: the setting row disappeared while writing; retry",
                        details={"conflicting_keys": [key]},
                    )
                if expected_history_id is not None:
                    latest = await self._latest_history_id(ws_id, key)
                    if latest is not None and latest != expected_history_id:
                        raise ConflictError(
                            f"{key}: settings changed by another user; reload and try again",
                            details={"conflicting_keys": [key]},
                        )
                old_value = winner.value
                winner.value = new_value
                winner.updated_by = user_id
                row = winner
                await self._session.flush()
            else:
                old_value = None
                row = await self._session.get(WorkspaceSetting, insert_id, populate_existing=True)
                assert row is not None  # just written in this transaction

        await self._record(
            defn_key=key,
            workspace_id=ws_id,
            row_id=row.id,
            old=old_value,
            new=new_value,
            action="set",
            user_id=user_id,
            reason=reason,
        )
        return row

    async def reset(
        self,
        key: str,
        *,
        user_id: uuid.UUID | None = None,
        permissions: Collection[str] | None = None,
        reason: str | None = None,
    ) -> bool:
        """Delete the workspace override, reverting to the inherited value."""
        if key not in WORKSPACE_SETTINGS_KEYS:
            raise ValidationError(
                f"{key}: not a workspace setting "
                f"(workspace keys: {', '.join(WORKSPACE_SETTINGS_KEYS)})"
            )
        defn = get_definition(key)
        if defn.apply_mode == ApplyMode.APPROVAL_REQUIRED:
            raise ValidationError(
                f"{key}: this setting requires approval. "
                "Submit a change request via POST /settings/change-requests instead."
            )
        ws_id = await self.workspace_id()
        await require_scope_entity(self._session, self._tenant_id, Scope.WORKSPACE, ws_id)
        if permissions is not None:
            authorize_write(defn, Scope.WORKSPACE, ws_id, permissions=permissions, user_id=user_id)
        existing = (
            await self._session.execute(
                select(WorkspaceSetting)
                .where(
                    WorkspaceSetting.workspace_id == ws_id,
                    WorkspaceSetting.key == key,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if existing is None:
            return False
        old_value = existing.value
        row_id = existing.id
        # History first, while the setting id is still valid — the tenant
        # engine's reset does the same (service.reset §442): the FK is
        # SET NULL, so the history row survives the delete below. Recording
        # after the delete violates the FK (the parent row is gone).
        await self._record(
            defn_key=key,
            workspace_id=ws_id,
            row_id=row_id,
            old=old_value,
            new=None,
            action="reset",
            user_id=user_id,
            reason=reason,
        )
        await self._session.execute(delete(WorkspaceSetting).where(WorkspaceSetting.id == row_id))
        await self._session.flush()
        return True

    async def history(self, *, key: str | None = None) -> list[WorkspaceSettingHistory]:
        """The workspace's audit trail, newest first."""
        ws_id = await self.workspace_id()
        stmt = (
            select(WorkspaceSettingHistory)
            .where(WorkspaceSettingHistory.workspace_id == ws_id)
            .order_by(WorkspaceSettingHistory.created_at.desc())
        )
        if key is not None:
            stmt = stmt.where(WorkspaceSettingHistory.key == key)
        return (await self._session.execute(stmt)).scalars().all()

    async def _latest_history_id(self, workspace_id: uuid.UUID, key: str) -> uuid.UUID | None:
        row = (
            await self._session.execute(
                select(WorkspaceSettingHistory.id)
                .where(
                    WorkspaceSettingHistory.workspace_id == workspace_id,
                    WorkspaceSettingHistory.key == key,
                )
                .order_by(WorkspaceSettingHistory.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        return row

    async def _latest_history_ids(self, workspace_id: uuid.UUID) -> dict[str, uuid.UUID]:
        rows = (
            await self._session.execute(
                select(WorkspaceSettingHistory.key, WorkspaceSettingHistory.id)
                .where(
                    WorkspaceSettingHistory.workspace_id == workspace_id,
                )
                .order_by(
                    WorkspaceSettingHistory.key,
                    WorkspaceSettingHistory.created_at.desc(),
                )
            )
        ).all()
        out: dict[str, uuid.UUID] = {}
        for key, history_id in rows:
            out.setdefault(key, history_id)
        return out

    async def _record(
        self,
        *,
        defn_key: str,
        workspace_id: uuid.UUID,
        row_id: uuid.UUID,
        old: dict | None,
        new: dict | None,
        action: str,
        user_id: uuid.UUID | None,
        reason: str | None,
        source: str = "api",
    ) -> None:
        """Append the history row and stage the settings.changed event."""
        history_row = WorkspaceSettingHistory(
            workspace_id=workspace_id,
            setting_id=row_id,
            key=defn_key,
            old_value=old,
            new_value=new,
            action=action,
            changed_by=user_id,
            change_reason=reason,
            source=source,
        )
        self._session.add(history_row)
        await self._session.flush()
        await add_outbox_event(
            self._session,
            aggregate_type="settings",
            aggregate_id=row_id,
            event_type="settings.changed",
            tenant_id=self._tenant_id,
            producer="settings",
            payload={
                "key": defn_key,
                "scope": Scope.WORKSPACE.value,
                "scope_id": str(workspace_id),
                "revision": str(history_row.id),
                "action": action,
                "changed_by": str(user_id) if user_id is not None else None,
            },
        )
