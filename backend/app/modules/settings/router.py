"""Settings routes — API endpoints for the FIHRIST Configuration Engine.

Provides CRUD, resolution, domain grouping, preset application, SLO status,
and audit history. Gated by settings:read and settings:write permissions.
"""

from __future__ import annotations

import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.core.audit import write_audit_row
from app.modules.errors import NotFoundError, PermissionDeniedError, ValidationError
from app.modules.identity.deps import TenantContext, TenantCtxDep, require_permission
from app.modules.settings.capabilities import shop_capabilities
from app.modules.settings.presets import PRESET_DEFS, PRESETS, preset_chain, resolve_preset
from app.modules.settings.registry import (
    REGISTRY,
    SEGMENTS,
    Scope,
    Sensitivity,
    SettingDef,
    get_definition,
    list_definitions,
)
from app.modules.settings.registry import (
    domains as get_registry_domains,
)
from app.modules.settings.schemas import (
    BulkSetSettingsRequest,
    ChangeRequestOut,
    CreateChangeRequestInput,
    MigrationLogOut,
    ResetSettingRequest,
    ResolvedSettingOut,
    RestoreSnapshotInput,
    ReviewChangeRequestInput,
    RollbackInput,
    RunMigrationsOut,
    SetSettingRequest,
    SettingDefOut,
    SettingHistoryOut,
    SettingsPreviewOut,
    TenantSettingOut,
)
from app.modules.settings.service import ResolvedSetting, SettingsService
from app.modules.settings.workspace_service import WorkspaceSettingsService

router = APIRouter(prefix="/settings", tags=["settings"])

SettingsReadCtx = Annotated[TenantContext, Depends(require_permission("settings:read"))]

MASKED_VALUE = "******"


def _can_read_sensitive(ctx: TenantContext) -> bool:
    """Whether the caller may see the *value* of SENSITIVE settings."""
    return "settings:read_sensitive" in ctx.permission_codes


def _mask_if_sensitive(defn: SettingDef, value: object, can_read_sensitive: bool) -> object:
    """Mask the value of a SENSITIVE setting when the caller lacks read_sensitive.

    The fall-through ``return value`` is load-bearing: without it every caller that was
    ALLOWED to read (the owner) got ``None`` instead of the stored value, for sensitive and
    ordinary settings alike — the read paths answered null across the board.
    """
    if defn.sensitivity is Sensitivity.SENSITIVE and not can_read_sensitive:
        return MASKED_VALUE
    return value


def _mask_mapping(
    values: dict[str, object] | None, can_read_sensitive: bool
) -> dict[str, object] | None:
    """Mask the SENSITIVE keys of a {key: value} map the caller may not read.

    The change-request and preview payloads carry whole maps of key -> value, so the
    per-setting mask above never saw them: a caller without settings:read_sensitive got
    the real secret out of /change-requests and /preview while /effective masked it.
    One helper, used by every map-returning path, so the rule cannot drift again.
    """
    if can_read_sensitive or not values:
        return values
    masked: dict[str, object] = {}
    for key, value in values.items():
        defn = REGISTRY.get(key)
        masked[key] = (
            MASKED_VALUE
            if defn is not None and defn.sensitivity is Sensitivity.SENSITIVE
            else value
        )
    return masked
    return value


class _AnySettingsPermission:
    """Door for the write routes: any settings permission gets in.

    The door is deliberately wide. WHICH key may be written at WHICH scope by WHOM is decided
    per setting by ``SettingsService`` (``policy.authorize_write``), so a manager holding only
    ``settings:branch_write`` reaches a branch-level write and is refused a tenant-level one,
    and a cashier can still save their own preference. Gating on ``settings:write`` alone would
    lock the manager out before the per-key rule ever ran.
    """

    _CODES = ("settings:write", "settings:branch_write", "settings:read")

    async def __call__(self, ctx: TenantCtxDep) -> TenantContext:
        if not any(code in ctx.permission_codes for code in self._CODES):
            raise PermissionDeniedError("missing permission: settings:read")
        return ctx


SettingsWriteCtx = Annotated[TenantContext, Depends(_AnySettingsPermission())]


def _def_to_out(d: SettingDef) -> SettingDefOut:
    return SettingDefOut(
        key=d.key,
        domain=d.domain,
        type=d.type.value,
        default=d.default,
        scopes=[s.value for s in d.scopes],
        allowed_values=list(d.allowed_values) if d.allowed_values else None,
        min_value=d.min_value,
        max_value=d.max_value,
        max_length=d.max_length,
        widget=d.widget,
        permission=d.permission,
        audit=d.audit,
        apply_mode=d.apply_mode.value,
        sensitivity=d.sensitivity.value,
        feature_requirement=d.feature_requirement,
        rollback_supported=d.rollback_supported,
        enforced=d.enforced,
        segments=list(d.segments),
        section=d.home[0],
        page=d.home[1],
        impact_level=d.impact_level,
        label_ar=d.label_ar,
        label_en=d.label_en,
        description_ar=d.description_ar,
        description_en=d.description_en,
    )


def _resolved_to_out(r: ResolvedSetting, *, can_read_sensitive: bool = True) -> ResolvedSettingOut:
    return ResolvedSettingOut(
        key=r.key,
        value=_mask_if_sensitive(r.definition, r.value, can_read_sensitive),
        scope=r.scope,
        scope_id=r.scope_id,
        is_inherited=r.is_inherited,
        is_default=r.is_default,
        latest_history_id=r.latest_history_id,
        definition=_def_to_out(r.definition),
    )


# ---------------------------------------------------------------------------
# Metadata & Definitions
# ---------------------------------------------------------------------------


@router.get("/definitions", response_model=list[SettingDefOut])
async def list_setting_definitions(
    ctx: SettingsReadCtx,
    domain: str | None = None,
    segment: str | None = None,
    section: str | None = None,
    page: str | None = None,
) -> list[SettingDefOut]:
    """List setting metadata, narrowed by domain, segment, section and/or page.

    ``section``/``page`` are the Settings Center home (docs/settings/center-map.md), so a page
    asks for the keys it owns and receives exactly those.
    """
    if segment is not None and segment not in SEGMENTS:
        raise ValidationError(f"unknown segment {segment!r}; expected one of {list(SEGMENTS)}")
    defs = list_definitions(domain=domain, segment=segment, section=section, page=page)
    return [_def_to_out(d) for d in defs]


@router.get("/domains", response_model=list[str])
async def list_setting_domains(ctx: SettingsReadCtx) -> list[str]:
    """Return all known setting domain names."""
    return get_registry_domains()


# ---------------------------------------------------------------------------
# Resolution (Effective Values)
# ---------------------------------------------------------------------------


@router.get("/capabilities")
async def get_shop_capabilities(ctx: SettingsReadCtx) -> dict[str, object]:
    """The shop's vertical and what it can do, as its owner has set them (final answers)."""
    return await shop_capabilities(ctx.session, ctx.tenant_id)


@router.get("/effective", response_model=dict[str, ResolvedSettingOut])
async def resolve_effective_settings(
    ctx: SettingsReadCtx,
    scope: Annotated[str, Query()] = "tenant",
    scope_id: Annotated[uuid.UUID | None, Query()] = None,
    domain: Annotated[str | None, Query()] = None,
    keys: Annotated[str | None, Query()] = None,
) -> dict[str, ResolvedSettingOut]:
    """Resolve effective settings at the given scope with inheritance."""
    from app.modules.settings.slo import record_settings_resolve

    t0 = time.monotonic()
    svc = SettingsService(ctx.session, ctx.tenant_id)
    scope_enum = Scope(scope)

    if keys:
        key_list = [k.strip() for k in keys.split(",") if k.strip()]
        resolved = await svc.resolve_many(key_list, scope=scope_enum, scope_id=scope_id)
    elif domain:
        resolved = await svc.resolve_domain(domain, scope=scope_enum, scope_id=scope_id)
    else:
        all_defs = list_definitions()
        all_keys = [d.key for d in all_defs]
        resolved = await svc.resolve_many(all_keys, scope=scope_enum, scope_id=scope_id)

    await record_settings_resolve(duration_seconds=time.monotonic() - t0)
    can_read = _can_read_sensitive(ctx)
    return {k: _resolved_to_out(v, can_read_sensitive=can_read) for k, v in resolved.items()}


@router.get("/effective/{key:path}", response_model=ResolvedSettingOut)
async def resolve_effective_setting(
    key: str,
    ctx: SettingsReadCtx,
    scope: Annotated[str, Query()] = "tenant",
    scope_id: Annotated[uuid.UUID | None, Query()] = None,
) -> ResolvedSettingOut:
    """Resolve a single setting to its effective value."""
    try:
        get_definition(key)
    except KeyError:
        raise NotFoundError(f"setting {key!r} not found in registry") from None

    svc = SettingsService(ctx.session, ctx.tenant_id)
    resolved = await svc.resolve(key, scope=Scope(scope), scope_id=scope_id)
    return _resolved_to_out(resolved, can_read_sensitive=_can_read_sensitive(ctx))


# ---------------------------------------------------------------------------
# Workspace settings object (G1)
# ---------------------------------------------------------------------------
# Registered BEFORE the /{key:path} routes below: the :path converter
# would otherwise swallow /workspace/<key> as a tenant key named
# "workspace/<key>". The workspace is the caller's own workspace
# (tenants.workspace_id); the key set is WORKSPACE_SETTINGS_KEYS.


@router.get("/workspace", response_model=dict[str, ResolvedSettingOut])
async def get_workspace_settings(ctx: SettingsReadCtx) -> dict[str, ResolvedSettingOut]:
    """The workspace's effective values for every workspace-general key.

    Resolved at workspace scope through the engine: workspace store row,
    then legacy tenant_settings workspace row, then the tenant override,
    then the registry default — with the scope/inherited/default marks.
    """
    svc = WorkspaceSettingsService(ctx.session, ctx.tenant_id)
    resolved = await svc.resolved()
    can_read = _can_read_sensitive(ctx)
    return {k: _resolved_to_out(v, can_read_sensitive=can_read) for k, v in resolved.items()}


@router.put("/workspace/{key:path}", response_model=ResolvedSettingOut)
async def set_workspace_setting(
    key: str,
    body: SetSettingRequest,
    ctx: SettingsWriteCtx,
) -> ResolvedSettingOut:
    """Set one workspace-general key on the caller's workspace.

    Approval-gated keys are refused here (none of the workspace keys is
    gated today); a key outside the workspace set is a 400. The write
    appends a workspace_settings_history row and a settings.changed outbox
    event, and answers with the freshly resolved value.
    """
    svc = WorkspaceSettingsService(ctx.session, ctx.tenant_id)
    await svc.set(
        key,
        body.value,
        user_id=ctx.user.id,
        reason=body.reason,
        permissions=ctx.permission_codes,
        expected_history_id=body.expected_history_id,
    )
    resolved = (await svc.resolved())[key]
    return _resolved_to_out(resolved, can_read_sensitive=_can_read_sensitive(ctx))


@router.delete("/workspace/{key:path}", response_model=dict)
async def reset_workspace_setting(
    key: str,
    ctx: SettingsWriteCtx,
) -> dict:
    """Delete the workspace override, reverting to the inherited value."""
    svc = WorkspaceSettingsService(ctx.session, ctx.tenant_id)
    deleted = await svc.reset(key, user_id=ctx.user.id, permissions=ctx.permission_codes)
    return {"deleted": deleted}


@router.get("/workspace/history", response_model=list[SettingHistoryOut])
async def get_workspace_settings_history(
    ctx: SettingsReadCtx,
    key: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SettingHistoryOut]:
    """The workspace's audit trail, newest first, optionally for one key."""
    svc = WorkspaceSettingsService(ctx.session, ctx.tenant_id)
    rows = await svc.history(key=key)
    ws_id = await svc.workspace_id()
    can_read = _can_read_sensitive(ctx)
    out = []
    for r in rows[:limit]:
        try:
            defn = get_definition(r.key)
        except KeyError:
            defn = None
        old_raw = r.old_value.get("v") if isinstance(r.old_value, dict) else r.old_value
        new_raw = r.new_value.get("v") if isinstance(r.new_value, dict) else r.new_value
        if defn is not None:
            old_val = _mask_if_sensitive(defn, old_raw, can_read)
            new_val = _mask_if_sensitive(defn, new_raw, can_read)
        else:
            old_val, new_val = old_raw, new_raw
        out.append(
            SettingHistoryOut(
                id=r.id,
                setting_id=r.setting_id,
                key=r.key,
                scope=Scope.WORKSPACE.value,
                scope_id=ws_id,
                old_value=old_val,
                new_value=new_val,
                action=r.action,
                changed_by=r.changed_by,
                change_reason=r.change_reason,
                source=r.source,
                created_at=r.created_at.isoformat() if r.created_at else "",
            )
        )
    return out


# ---------------------------------------------------------------------------
# Overrides (Raw Stored Values)
# ---------------------------------------------------------------------------


@router.get("/overrides", response_model=list[TenantSettingOut])
async def list_overrides(
    ctx: SettingsReadCtx,
    scope: Annotated[str | None, Query()] = None,
    scope_id: Annotated[uuid.UUID | None, Query()] = None,
    domain: Annotated[str | None, Query()] = None,
) -> list[TenantSettingOut]:
    """List explicitly configured overrides for this tenant."""
    svc = SettingsService(ctx.session, ctx.tenant_id)
    scope_enum = Scope(scope) if scope else None
    rows = await svc.list_overrides(scope=scope_enum, scope_id=scope_id, domain=domain)
    can_read = _can_read_sensitive(ctx)
    out = []
    for r in rows:
        raw = r.value.get("v") if isinstance(r.value, dict) else r.value
        try:
            defn = get_definition(r.key)
            out_val = _mask_if_sensitive(defn, raw, can_read)
        except KeyError:
            out_val = raw
        out.append(
            TenantSettingOut(
                id=r.id,
                key=r.key,
                scope=r.scope,
                scope_id=r.scope_id,
                value=out_val,
                updated_by=r.updated_by,
            )
        )
    return out


@router.put("/{key:path}", response_model=TenantSettingOut)
async def set_setting(
    key: str,
    body: SetSettingRequest,
    ctx: SettingsWriteCtx,
) -> TenantSettingOut:
    """Create or update a setting override at a specific scope."""
    try:
        get_definition(key)
    except KeyError:
        raise NotFoundError(f"setting {key!r} not found in registry") from None

    svc = SettingsService(ctx.session, ctx.tenant_id)
    row = await svc.set(
        key,
        body.value,
        scope=Scope(body.scope),
        scope_id=body.scope_id,
        user_id=ctx.user.id,
        reason=body.reason,
        permissions=ctx.permission_codes,
        expected_history_id=body.expected_history_id,
    )
    return TenantSettingOut(
        id=row.id,
        key=row.key,
        scope=row.scope,
        scope_id=row.scope_id,
        value=row.value.get("v"),
        updated_by=row.updated_by,
    )


@router.post("/bulk", response_model=list[TenantSettingOut])
async def bulk_set_settings(
    body: BulkSetSettingsRequest,
    ctx: SettingsWriteCtx,
) -> list[TenantSettingOut]:
    """Set multiple setting overrides at once at a specific scope."""
    svc = SettingsService(ctx.session, ctx.tenant_id)
    rows = await svc.bulk_set(
        body.settings,
        scope=Scope(body.scope),
        scope_id=body.scope_id,
        user_id=ctx.user.id,
        reason=body.reason,
        permissions=ctx.permission_codes,
        expected_history_ids=body.expected_history_ids,
    )
    return [
        TenantSettingOut(
            id=r.id,
            key=r.key,
            scope=r.scope,
            scope_id=r.scope_id,
            value=r.value.get("v"),
            updated_by=r.updated_by,
        )
        for r in rows
    ]


@router.post("/preview", response_model=SettingsPreviewOut)
async def preview_settings(
    body: BulkSetSettingsRequest,
    ctx: SettingsWriteCtx,
) -> SettingsPreviewOut:
    """Dry run of a save: every key checked, nothing written.

    The settings screen shows this diff before the owner commits, so a key that is invalid,
    forbidden at this scope, or needs approval is visible BEFORE the request is sent — not
    as a 400/403 after half the form was filled in.
    """
    svc = SettingsService(ctx.session, ctx.tenant_id)
    result = await svc.preview(
        body.settings,
        scope=Scope(body.scope),
        scope_id=body.scope_id,
        user_id=ctx.user.id,
        permissions=ctx.permission_codes,
    )
    # The dry run shows the before/after of every key in the batch, so a SENSITIVE key
    # would leak its stored value here exactly as it did through /effective.
    can_read = _can_read_sensitive(ctx)
    if not can_read:
        for entry in result.get("keys", []):
            defn = REGISTRY.get(entry.get("key", ""))
            if defn is not None and defn.sensitivity is Sensitivity.SENSITIVE:
                entry["current"] = _mask_if_sensitive(defn, entry.get("current"), can_read)
                entry["proposed"] = _mask_if_sensitive(defn, entry.get("proposed"), can_read)
    return SettingsPreviewOut(**result)


@router.delete("/{key:path}")
async def reset_setting(
    key: str,
    ctx: SettingsWriteCtx,
    body: ResetSettingRequest | None = None,
) -> dict[str, bool]:
    """Revert a setting at the given scope to its inherited value.

    The body is optional on purpose: `DELETE /settings/{key}` with no payload is the
    plain "give me the shop default back" call, so it reverts the tenant override
    instead of failing with 422. A caller that wants a branch/user override (or a
    reason on the audit trail) sends the payload exactly as before.
    """
    try:
        get_definition(key)
    except KeyError:
        raise NotFoundError(f"setting {key!r} not found in registry") from None

    scope = Scope(body.scope) if body is not None else Scope.TENANT
    svc = SettingsService(ctx.session, ctx.tenant_id)
    deleted = await svc.reset(
        key,
        scope=scope,
        scope_id=body.scope_id if body is not None else None,
        user_id=ctx.user.id,
        reason=body.reason if body is not None else None,
        permissions=ctx.permission_codes,
    )
    return {"deleted": deleted}


# ---------------------------------------------------------------------------
# Presets
# ---------------------------------------------------------------------------


@router.get("/presets")
async def list_presets(ctx: SettingsReadCtx) -> dict[str, dict[str, object]]:
    """List available business configuration presets with composition metadata."""
    out: dict[str, dict[str, object]] = {}
    for name, defn in PRESET_DEFS.items():
        out[name] = {
            "values": resolve_preset(name),
            "extends": defn.extends,
            "chain": preset_chain(name),
            "label_ar": defn.label_ar,
            "label_en": defn.label_en,
            "description_ar": defn.description_ar,
            "description_en": defn.description_en,
        }
    return out


@router.post("/presets/{preset_name}/preview")
async def preview_preset(
    preset_name: str,
    ctx: SettingsReadCtx,
) -> dict[str, object]:
    """Dry-run: show what would change if the preset were applied, without writing."""
    if preset_name not in PRESETS:
        raise NotFoundError(f"preset {preset_name!r} not found")
    svc = SettingsService(ctx.session, ctx.tenant_id)
    result = await svc.preview_preset(preset_name)
    # The preset dry run reports current -> target for every key it would touch, and
    # ``current_value`` is this tenant's stored value, so it needs the same mask.
    can_read = _can_read_sensitive(ctx)
    if not can_read:
        for row in result.get("changes", []):
            defn = REGISTRY.get(row.get("key", ""))
            if defn is not None and defn.sensitivity is Sensitivity.SENSITIVE:
                for field in ("current_value", "target_value"):
                    if field in row:
                        row[field] = _mask_if_sensitive(defn, row[field], can_read)
    return result


@router.post("/presets/{preset_name}")
async def apply_preset(
    preset_name: str,
    ctx: SettingsWriteCtx,
) -> dict[str, object]:
    """Apply a business-type preset to the tenant scope (atomic, with audit)."""
    if preset_name not in PRESETS:
        raise NotFoundError(f"preset {preset_name!r} not found")
    if "settings:write" not in ctx.permission_codes:
        raise PermissionDeniedError("applying a preset requires settings:write")

    svc = SettingsService(ctx.session, ctx.tenant_id)
    result = await svc.apply_preset(
        preset_name, user_id=ctx.user.id, permissions=ctx.permission_codes
    )
    return {
        "preset": preset_name,
        "applied_count": len(result["applied"]),
        "pending_approval": result["pending_approval"],
    }


# ---------------------------------------------------------------------------
# SLO Status (§168)
# ---------------------------------------------------------------------------


@router.get("/slo")
async def get_settings_slo(ctx: SettingsReadCtx) -> dict[str, object]:
    """Return the current SLO status for the settings control plane.

    Admin-only: requires ``settings:read``. Reads the live metrics counters
    and outbox gauges, and returns the compliance verdict for each SLO.
    """
    from app.modules.settings.slo import get_slo_status

    return await get_slo_status()


# ---------------------------------------------------------------------------
# Security posture (§18 session control)
# ---------------------------------------------------------------------------


@router.get("/security-posture")
async def get_security_posture(ctx: SettingsReadCtx) -> dict[str, object]:
    """What this deployment actually enforces today, in one read model.

    Section 18's "session control" page cannot offer a session-policy editor: the token
    lifetimes are deployment configuration (``ACCESS_TOKEN_TTL_SECONDS`` and
    ``REFRESH_TOKEN_TTL_SECONDS``) and no registry key owns them, so an editor there would
    write rows nothing reads. What the page CAN do honestly is show the values the running
    process enforces beside the security keys that ARE editable, so a reader sees the whole
    posture and knows which half to change where.

    Every field is read, never assumed: the four ``security.*`` keys through the resolver
    (the same values the password policy, the rotation sweep, the audit sweep and the IP
    gate read), and the two token lifetimes from the loaded configuration. The allowlist
    is reported as a count, never as its entries: the value is SENSITIVE and this route is
    not the place that hands it out.
    """
    from app.core.config import get_settings as _load_config

    service = SettingsService(ctx.session, ctx.tenant_id)
    strong_passwords = await service.value("security.require_strong_passwords")
    rotation_days = await service.value("security.api_key_rotation_days")
    retention_days = await service.value("security.audit_retention_days")
    allowlist = await service.value("security.ip_allowlist")
    config = _load_config()
    return {
        "password_policy": {"require_strong_passwords": bool(strong_passwords)},
        "sessions": {
            "access_token_ttl_seconds": int(config.access_token_ttl_seconds),
            "refresh_token_ttl_seconds": int(config.refresh_token_ttl_seconds),
        },
        "ip_allowlist": {
            "configured": bool(allowlist),
            "entries": len(allowlist or []),
        },
        "audit": {"retention_days": retention_days},
        "api_keys": {"rotation_days": rotation_days},
    }


# ---------------------------------------------------------------------------
# Change History & Audit
# ---------------------------------------------------------------------------


@router.get("/history", response_model=list[SettingHistoryOut])
async def get_settings_history(
    ctx: SettingsReadCtx,
    key: Annotated[str | None, Query()] = None,
    source: Annotated[str | None, Query()] = None,
    action: Annotated[str | None, Query()] = None,
    changed_by: Annotated[uuid.UUID | None, Query()] = None,
    since: Annotated[str | None, Query()] = None,
    until: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SettingHistoryOut]:
    """Return the audit log of settings changes, newest first, with filters (§174).

    Filter by ``key``, ``source`` (api/preset/restore/migration/rollback/change_request),
    ``action`` (set/reset), ``changed_by`` (user id), and/or a time range
    (``since`` / ``until`` as ISO 8601 timestamps).
    """
    from datetime import UTC
    from datetime import datetime as dt

    since_dt = None
    if since:
        try:
            since_dt = dt.fromisoformat(since)
            if since_dt.tzinfo is None:
                since_dt = since_dt.replace(tzinfo=UTC)
        except ValueError:
            raise ValidationError(f"invalid 'since' timestamp: {since!r}") from None

    until_dt = None
    if until:
        try:
            until_dt = dt.fromisoformat(until)
            if until_dt.tzinfo is None:
                until_dt = until_dt.replace(tzinfo=UTC)
        except ValueError:
            raise ValidationError(f"invalid 'until' timestamp: {until!r}") from None

    svc = SettingsService(ctx.session, ctx.tenant_id)
    rows = await svc.history(
        key=key,
        source=source,
        action=action,
        changed_by=changed_by,
        since=since_dt,
        until=until_dt,
        limit=limit,
    )
    can_read = _can_read_sensitive(ctx)
    out = []
    for r in rows:
        try:
            defn = get_definition(r.key)
        except KeyError:
            defn = None
        if defn is not None:
            old_raw = r.old_value.get("v") if isinstance(r.old_value, dict) else r.old_value
            new_raw = r.new_value.get("v") if isinstance(r.new_value, dict) else r.new_value
            old_val = _mask_if_sensitive(defn, old_raw, can_read)
            new_val = _mask_if_sensitive(defn, new_raw, can_read)
        else:
            old_val = r.old_value.get("v") if isinstance(r.old_value, dict) else r.old_value
            new_val = r.new_value.get("v") if isinstance(r.new_value, dict) else r.new_value
        out.append(
            SettingHistoryOut(
                id=r.id,
                setting_id=r.setting_id,
                key=r.key,
                scope=r.scope,
                scope_id=r.scope_id,
                old_value=old_val,
                new_value=new_val,
                action=r.action,
                changed_by=r.changed_by,
                change_reason=r.change_reason,
                source=r.source,
                created_at=r.created_at.isoformat() if r.created_at else "",
            )
        )
    return out


# ---------------------------------------------------------------------------
# Change Requests (§27–§30)
# ---------------------------------------------------------------------------


@router.post("/change-requests", response_model=ChangeRequestOut)
async def create_change_request(
    body: CreateChangeRequestInput,
    ctx: SettingsWriteCtx,
) -> ChangeRequestOut:
    """Create a change request for approval-gated settings."""
    svc = SettingsService(ctx.session, ctx.tenant_id)
    req = await svc.create_change_request(
        body.changes,
        scope=Scope(body.scope),
        scope_id=body.scope_id,
        user_id=ctx.user.id,
        reason=body.reason,
        permissions=ctx.permission_codes,
        resets=body.resets,
    )
    return _change_request_to_out(req, can_read_sensitive=_can_read_sensitive(ctx))


@router.get("/change-requests", response_model=list[ChangeRequestOut])
async def list_change_requests(
    ctx: SettingsReadCtx,
    status: Annotated[str | None, Query()] = None,
) -> list[ChangeRequestOut]:
    """List change requests, optionally filtered by status."""
    svc = SettingsService(ctx.session, ctx.tenant_id)
    rows = await svc.list_change_requests(status=status)
    can_read = _can_read_sensitive(ctx)
    return [_change_request_to_out(r, can_read_sensitive=can_read) for r in rows]


@router.post("/change-requests/{request_id}/approve", response_model=ChangeRequestOut)
async def approve_change_request(
    request_id: uuid.UUID,
    body: ReviewChangeRequestInput,
    ctx: SettingsWriteCtx,
) -> ChangeRequestOut:
    """Approve a pending change request and apply it."""
    # Reviewing is not writing: settings:approve, so a manager can sign off a proposal
    # without holding the power to change every key directly.
    if not ({"settings:approve", "settings:write"} & set(ctx.permission_codes)):
        raise PermissionDeniedError("approving a change request requires settings:approve")
    svc = SettingsService(ctx.session, ctx.tenant_id)
    req = await svc.approve_change_request(
        request_id,
        reviewer_id=ctx.user.id,
        review_note=body.review_note,
        permissions=ctx.permission_codes,
    )
    if req.status == "stale":
        # A stale decision is a state change, so it leaves as a normal Response (the
        # transaction commits) instead of an exception that rolled it back and left the
        # request `pending_approval` forever.
        stale_keys = list(getattr(req, "stale_keys", []) or [])
        return JSONResponse(
            status_code=409,
            content={
                "detail": "change request is stale: "
                + ", ".join(stale_keys)
                + " changed after it was submitted",
                "conflicting_keys": stale_keys,
                "change_request": _change_request_to_out(
                    req, can_read_sensitive=_can_read_sensitive(ctx)
                ).model_dump(mode="json"),
            },
        )
    return _change_request_to_out(req, can_read_sensitive=_can_read_sensitive(ctx))


@router.post("/change-requests/{request_id}/reject", response_model=ChangeRequestOut)
async def reject_change_request(
    request_id: uuid.UUID,
    body: ReviewChangeRequestInput,
    ctx: SettingsWriteCtx,
) -> ChangeRequestOut:
    """Reject a pending change request."""
    if not ({"settings:approve", "settings:write"} & set(ctx.permission_codes)):
        raise PermissionDeniedError("rejecting a change request requires settings:approve")
    svc = SettingsService(ctx.session, ctx.tenant_id)
    req = await svc.reject_change_request(
        request_id,
        reviewer_id=ctx.user.id,
        review_note=body.review_note,
    )
    return _change_request_to_out(req, can_read_sensitive=_can_read_sensitive(ctx))


# ---------------------------------------------------------------------------
# Rollback (§34)
# ---------------------------------------------------------------------------


@router.post("/rollback", response_model=TenantSettingOut | None)
async def rollback_setting(
    body: RollbackInput,
    ctx: SettingsWriteCtx,
) -> dict | None:
    """Roll back a setting to a previous revision's value.

    Creates a NEW revision with the restored value — does not delete history.
    For APPROVAL_REQUIRED settings, a change request is created instead.
    """
    if "settings:write" not in ctx.permission_codes:
        raise PermissionDeniedError("rollback requires settings:write")
    svc = SettingsService(ctx.session, ctx.tenant_id)
    result = await svc.rollback(
        body.history_id,
        user_id=ctx.user.id,
        reason=body.reason,
        permissions=ctx.permission_codes,
        bypass_approval=body.bypass_approval,
    )
    if result is None:
        return {"deleted": True, "message": "Setting reverted to inherited value"}
    # A change request was created for APPROVAL_REQUIRED settings.
    from app.modules.settings.models import SettingChangeRequest

    if isinstance(result, SettingChangeRequest):
        return {
            "change_request_id": str(result.id),
            "status": result.status,
            "message": "Rollback submitted as a change request for approval",
        }
    row = result
    return TenantSettingOut(
        id=row.id,
        key=row.key,
        scope=row.scope,
        scope_id=row.scope_id,
        value=_mask_if_sensitive(
            get_definition(row.key), row.value.get("v"), _can_read_sensitive(ctx)
        ),
        updated_by=row.updated_by,
    )


# ---------------------------------------------------------------------------
# Config Migrations (P4)
# ---------------------------------------------------------------------------


@router.get("/migrations", response_model=list[MigrationLogOut])
async def list_config_migrations(
    ctx: SettingsReadCtx,
) -> list[MigrationLogOut]:
    """List config migrations already applied to this tenant."""
    from app.modules.settings.models import SettingMigrationLog

    rows = (
        (
            await ctx.session.execute(
                select(SettingMigrationLog)
                .where(SettingMigrationLog.tenant_id == ctx.tenant_id)
                .order_by(SettingMigrationLog.created_at)
            )
        )
        .scalars()
        .all()
    )
    return [
        MigrationLogOut(
            id=r.id,
            migration_id=r.migration_id,
            description=r.description,
            applied_by=r.applied_by,
            created_at=r.created_at.isoformat() if r.created_at else "",
        )
        for r in rows
    ]


@router.post("/migrations/run", response_model=RunMigrationsOut)
async def run_config_migrations(
    ctx: SettingsWriteCtx,
) -> RunMigrationsOut:
    """Run all pending config migrations for this tenant. Idempotent."""
    if "settings:write" not in ctx.permission_codes:
        raise PermissionDeniedError("running config migrations requires settings:write")
    from app.modules.settings.config_migrations import run_pending

    applied = await run_pending(ctx.session, ctx.tenant_id, applied_by=ctx.user.id)
    from app.modules.settings.config_migrations import latest_version

    return RunMigrationsOut(applied=applied, current_version=latest_version())


# ---------------------------------------------------------------------------
# Tenant-Scoped Restore (§164)
# ---------------------------------------------------------------------------


@router.post("/restore")
async def restore_snapshot(
    body: RestoreSnapshotInput,
    ctx: SettingsWriteCtx,
) -> dict[str, int]:
    """Restore all tenant-level settings to their state before a timestamp (§164).

    Requires ``settings:write``. Tenant-scoped by RLS — only touches this
    tenant's overrides. Each change is recorded in history with a restore
    reason, and an audit log entry is written.
    """
    if "settings:write" not in ctx.permission_codes:
        raise PermissionDeniedError("restore requires settings:write")
    from datetime import UTC
    from datetime import datetime as dt

    try:
        snapshot_before = dt.fromisoformat(body.snapshot_before)
        if snapshot_before.tzinfo is None:
            snapshot_before = snapshot_before.replace(tzinfo=UTC)
    except ValueError:
        raise ValidationError(f"invalid ISO timestamp: {body.snapshot_before!r}") from None

    svc = SettingsService(ctx.session, ctx.tenant_id)
    result = await svc.restore_to_snapshot(
        snapshot_before,
        user_id=ctx.user.id,
        reason=body.reason,
        permissions=ctx.permission_codes,
        bypass_approval=body.bypass_approval,
    )
    # Audit the restore operation itself.
    await write_audit_row(
        ctx.session,
        ctx.tenant_id,
        ctx.user.id,
        "settings.restore",
        "tenant_settings",
        str(ctx.tenant_id),
        before={"snapshot_before": body.snapshot_before},
        after=result,
    )
    return result


def _change_request_to_out(r, *, can_read_sensitive: bool = False) -> ChangeRequestOut:
    """Convert a SettingChangeRequest ORM row to the API output schema.

    ``changes`` and ``applied_changes`` are whole {key: value} maps, so they go through
    the same mask as every other value-returning path — a reviewer without
    settings:read_sensitive sees the key and its status, never the stored secret.
    """
    return ChangeRequestOut(
        id=r.id,
        changes=_mask_mapping(r.changes, can_read_sensitive),
        resets=list(getattr(r, "resets", None) or []),
        applied_changes=_mask_mapping(r.applied_changes, can_read_sensitive),
        status=r.status,
        scope=r.scope,
        scope_id=r.scope_id,
        submitted_by=r.submitted_by,
        reviewed_by=r.reviewed_by,
        reason=r.reason,
        review_note=r.review_note,
        created_at=r.created_at.isoformat() if r.created_at else "",
        updated_at=r.updated_at.isoformat() if r.updated_at else "",
    )
