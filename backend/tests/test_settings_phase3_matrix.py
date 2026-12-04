"""Phase 3 settings validation matrix — every registry key, over the real HTTP API.

For each key the matrix records, from EXECUTED requests against PostgreSQL:

* ``default``            — what ``GET /settings/effective/{key}`` answers before any override
* ``set_ok``             — the key accepts a valid value through ``PUT /settings/{key}``
* ``persisted``          — ``GET /settings/effective/{key}`` and ``GET /settings/overrides``
                           then return the value that was written
* ``invalid_rejected``   — an out-of-contract value is refused (4xx) and does NOT overwrite
* ``reset_ok``           — ``DELETE /settings/{key}`` removes the override and the value falls
                           back to the default
* ``owner_write``        — the owner (``settings:write``) may change it at tenant scope
* ``manager_tenant``     — a manager (``settings:branch_write`` only) is refused at tenant scope
* ``manager_branch``     — a manager may change it at branch scope IFF ``branch_delegable``
* ``staff_write``        — a read-only member is refused

The results are written to JSON so the report can be generated from executed output rather
than from memory. Assertions are limited to invariants that must hold for EVERY key; a key
that breaks one is reported per key and then asserted, so the test fails loudly.
"""

from __future__ import annotations

import json
import os
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from httpx import ASGITransport, AsyncClient

from app.modules.identity.models import Location, Workspace
from app.modules.settings.registry import REGISTRY, SettingType
from tests._pos_helpers import ctx_for
from tests.test_pos_sale_http import _app

pytestmark = pytest.mark.asyncio

OUT = os.environ.get("SETTINGS_MATRIX_OUT", "/tmp/settings_matrix_results.json")

# Never mutated by this audit: the security/auth/email layer belongs to another model.
EXCLUDED_DOMAINS = {"security"}
EXCLUDED_KEYS = {
    # auth/session lifetime: identity layer owns it (documented as out of scope)
    "team.session_timeout_minutes",
}


def in_scope(key: str) -> bool:
    defn = REGISTRY[key]
    return defn.domain not in EXCLUDED_DOMAINS and key not in EXCLUDED_KEYS


def valid_value(defn) -> Any:
    """A value that satisfies the definition and differs from the default where possible."""
    if defn.type is SettingType.BOOL:
        return not bool(defn.default)
    if defn.type is SettingType.NUMBER:
        lo = defn.min_value
        hi = defn.max_value
        candidate = (float(defn.default or 0)) + 7
        if hi is not None:
            candidate = min(candidate, hi)
        if lo is not None:
            candidate = max(candidate, lo)
        if candidate == defn.default:
            candidate = lo if lo is not None else 0
        return int(candidate) if float(candidate).is_integer() else candidate
    if defn.type is SettingType.STRING:
        maxlen = defn.max_length or 64
        body = "p3test"
        return body[: max(1, maxlen)]
    if defn.type is SettingType.ENUM:
        allowed = list(defn.allowed_values or ())
        for value in allowed:
            if value != defn.default:
                return value
        return allowed[0] if allowed else defn.default
    if defn.type is SettingType.LIST:
        if defn.item_type is SettingType.NUMBER:
            return [3, 4]
        if defn.item_type is SettingType.ENUM and defn.allowed_values:
            return [list(defn.allowed_values)[0]]
        return ["p3test"]
    raise AssertionError(f"unhandled type {defn.type}")


def invalid_value(defn) -> Any:
    """A value that MUST be refused."""
    if defn.type is SettingType.BOOL:
        return "not-a-bool"
    if defn.type is SettingType.NUMBER:
        if defn.min_value is not None:
            return defn.min_value - 1
        if defn.max_value is not None:
            return defn.max_value + 1
        return "not-a-number"
    if defn.type is SettingType.STRING:
        if defn.max_length is not None:
            return "x" * (defn.max_length + 1)
        return 12345
    if defn.type is SettingType.ENUM:
        return "__p3_invalid__"
    if defn.type is SettingType.LIST:
        return "not-a-list"
    raise AssertionError(f"unhandled type {defn.type}")


async def _client(ctx) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=_app(ctx)), base_url="http://t")


async def _branch(db, tenant_ctx) -> uuid.UUID:
    ws = (
        await db.execute(sa.select(Workspace).where(Workspace.tenant_id == tenant_ctx.tenant_id))
    ).scalar_one_or_none()
    if ws is None:
        ws = Workspace(tenant_id=tenant_ctx.tenant_id, name="main", slug=f"w{uuid.uuid4().hex[:6]}")
        db.add(ws)
        await db.flush()
    loc = Location(
        tenant_id=tenant_ctx.tenant_id,
        workspace_id=ws.id,
        name="Cairo",
        code=f"C{uuid.uuid4().hex[:5]}",
    )
    db.add(loc)
    await db.flush()
    return loc.id


async def test_settings_matrix(db, tenant_ctx) -> None:
    owner = await ctx_for(db, tenant_ctx, "owner")
    manager = await ctx_for(db, tenant_ctx, "manager")
    staff = await ctx_for(db, tenant_ctx, "cashier")
    branch_id = await _branch(db, tenant_ctx)

    results: dict[str, dict[str, Any]] = {}
    failures: list[str] = []

    async with await _client(owner) as c, await _client(manager) as m, await _client(staff) as s:
        for key, defn in REGISTRY.items():
            if not in_scope(key):
                results[key] = {"status": "OUT_OF_SCOPE"}
                continue
            r: dict[str, Any] = {
                "domain": defn.domain,
                "type": str(defn.type),
                "default": defn.default,
                "apply_mode": str(defn.apply_mode),
                "sensitivity": str(defn.sensitivity),
                "branch_delegable": defn.branch_delegable,
                "allowed": list(defn.allowed_values) if defn.allowed_values else None,
                "min": defn.min_value,
                "max": defn.max_value,
                "max_length": defn.max_length,
            }

            # 1. default read
            g = await c.get(f"/api/v1/settings/effective/{key}")
            r["default_read_status"] = g.status_code
            if g.status_code == 200:
                body = g.json()
                r["default_read"] = body["value"]
                r["default_read_is_default"] = body["is_default"]
                if body["value"] != defn.default:
                    failures.append(f"{key}: effective {body['value']!r} != registry default")
                    r["default_matches_registry"] = False
                else:
                    r["default_matches_registry"] = True
            else:
                failures.append(f"{key}: GET effective -> {g.status_code}")
                r["default_matches_registry"] = None

            # 2. valid write
            val = valid_value(defn)
            p = await c.put(f"/api/v1/settings/{key}", json={"value": val, "scope": "tenant"})
            r["valid_value"] = val
            r["set_status"] = p.status_code
            if defn.apply_mode == "approval_required":
                # Direct writes must be refused; the approved flow is exercised separately.
                r["set_ok"] = False
                r["set_blocked_by_approval"] = p.status_code == 400
                if p.status_code != 400:
                    failures.append(f"{key}: approval-gated write -> {p.status_code} (expected 400)")
            else:
                r["set_ok"] = p.status_code == 200
                if p.status_code != 200:
                    failures.append(f"{key}: PUT valid -> {p.status_code} {p.text[:120]}")
                    r["set_error"] = p.text[:200]

            # 3. persisted read-back (effective + overrides list)
            g2 = await c.get(f"/api/v1/settings/effective/{key}")
            r["readback_status"] = g2.status_code
            r["readback"] = g2.json().get("value") if g2.status_code == 200 else None
            r["persisted"] = g2.status_code == 200 and g2.json()["value"] == val
            if r["set_ok"] and not r["persisted"]:
                failures.append(f"{key}: wrote {val!r}, read back {r['readback']!r}")

            ov = await c.get("/api/v1/settings/overrides", params={"scope": "tenant"})
            rows = ov.json() if ov.status_code == 200 else []
            r["override_row"] = any(x["key"] == key for x in rows)

            # 4. invalid rejected
            bad = invalid_value(defn)
            pb = await c.put(f"/api/v1/settings/{key}", json={"value": bad, "scope": "tenant"})
            r["invalid_value"] = repr(bad)[:40]
            r["invalid_status"] = pb.status_code
            r["invalid_rejected"] = 400 <= pb.status_code < 500
            if not r["invalid_rejected"]:
                failures.append(f"{key}: invalid {bad!r} accepted ({pb.status_code})")
            # a rejected write must not have overwritten the stored value
            g3 = await c.get(f"/api/v1/settings/effective/{key}")
            r["value_after_invalid"] = g3.json().get("value") if g3.status_code == 200 else None
            r["invalid_did_not_overwrite"] = r["value_after_invalid"] == (
                val if r["set_ok"] else defn.default
            )
            if not r["invalid_did_not_overwrite"]:
                failures.append(f"{key}: rejected write still changed the value")

            # 5. reset
            d = await c.request("DELETE", f"/api/v1/settings/{key}", json={"scope": "tenant"})
            r["reset_status"] = d.status_code
            g4 = await c.get(f"/api/v1/settings/effective/{key}")
            r["reset_ok"] = (
                d.status_code in (200, 204)
                and g4.status_code == 200
                and g4.json()["value"] == defn.default
            )
            if r["set_ok"] and not r["reset_ok"]:
                failures.append(f"{key}: reset -> {d.status_code}, value {g4.json().get('value')!r}")

            # 6. permissions
            r["owner_write"] = r["set_ok"] or r.get("set_blocked_by_approval", False)
            pm = await m.put(f"/api/v1/settings/{key}", json={"value": val, "scope": "tenant"})
            r["manager_tenant_status"] = pm.status_code
            r["manager_tenant_refused"] = pm.status_code in (400, 403)
            if pm.status_code == 400:
                r["manager_tenant_note"] = pm.text[:120]
            if not r["manager_tenant_refused"]:
                failures.append(f"{key}: manager wrote at tenant scope ({pm.status_code})")
                await c.request("DELETE", f"/api/v1/settings/{key}", json={"scope": "tenant"})
            ps = await s.put(f"/api/v1/settings/{key}", json={"value": val, "scope": "tenant"})
            r["staff_status"] = ps.status_code
            r["staff_refused"] = ps.status_code in (400, 403)
            if not r["staff_refused"]:
                failures.append(f"{key}: staff wrote at tenant scope ({ps.status_code})")
                await c.request("DELETE", f"/api/v1/settings/{key}", json={"scope": "tenant"})
            pbr = await m.put(
                f"/api/v1/settings/{key}",
                json={"value": val, "scope": "branch", "scope_id": str(branch_id)},
            )
            r["manager_branch_status"] = pbr.status_code
            branch_allowed = "branch" in [str(x) for x in defn.scopes]
            expected = 200 if (defn.branch_delegable and branch_allowed) else (
                400 if not branch_allowed else 403
            )
            r["manager_branch_as_expected"] = pbr.status_code == expected
            if not r["manager_branch_as_expected"]:
                failures.append(
                    f"{key}: manager branch write -> {pbr.status_code} (expected {expected}, "
                    f"branch_delegable={defn.branch_delegable}, branch_allowed={branch_allowed})"
                )
            if pbr.status_code == 200:
                await c.request(
                    "DELETE",
                    f"/api/v1/settings/{key}",
                    json={"scope": "branch", "scope_id": str(branch_id)},
                )
            results[key] = r

    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1, default=str)

    assert failures == [], f"{len(failures)} matrix failures:\n" + "\n".join(failures[:40])


async def test_approval_gated_keys_go_through_change_requests(db, tenant_ctx) -> None:
    """The 3 in-scope APPROVAL_REQUIRED keys can only be changed by the approved flow.

    A direct PUT is refused (the matrix records that); this proves the real path works:
    submit -> approve -> the value is persisted.
    """
    import dataclasses

    from app.modules.identity.deps import TenantContext
    from app.modules.identity.models import Role, TenantUser, User

    owner = await ctx_for(db, tenant_ctx, "owner")
    role = (await db.execute(sa.select(Role).where(Role.code == "owner"))).scalar_one()
    reviewer = User(
        email=f"reviewer-{uuid.uuid4().hex[:8]}@test.local",
        password_hash="x",
        full_name="Second Owner",
    )
    db.add(reviewer)
    await db.flush()
    db.add(TenantUser(tenant_id=tenant_ctx.tenant_id, user_id=reviewer.id, role_id=role.id))
    await db.flush()
    # Four eyes: the reviewer must not be the submitter, so a second owner signs off.
    approver = dataclasses.replace(
        owner, user=reviewer, permission_codes=set(owner.permission_codes)
    )
    assert isinstance(approver, TenantContext)
    results = {}
    async with await _client(owner) as c, await _client(approver) as a:
        for key in ("billing.auto_renew", "billing.currency", "billing.notify_before_renewal_days"):
            defn = REGISTRY[key]
            value = valid_value(defn)
            created = await c.post(
                "/api/v1/settings/change-requests",
                json={"changes": {key: value}, "scope": "tenant", "reason": "phase3 matrix"},
            )
            row = {"create_status": created.status_code}
            if created.status_code in (200, 201):
                req_id = created.json()["id"]
                approved = await a.post(
                    f"/api/v1/settings/change-requests/{req_id}/approve",
                    json={"review_note": "approved in phase 3 matrix"},
                )
                row["approve_status"] = approved.status_code
                row["approve_body"] = approved.text[:200]
                eff = await c.get(f"/api/v1/settings/effective/{key}")
                row["value"] = eff.json().get("value") if eff.status_code == 200 else None
                row["persisted"] = row["value"] == value
            results[key] = row
    with open(OUT.replace(".json", "_approval.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1, default=str)
    bad = {k: v for k, v in results.items() if not v.get("persisted")}
    assert bad == {}, f"approval flow did not persist: {bad}"


async def test_settings_survive_a_process_restart(tmp_path) -> None:
    """A value written and COMMITTED is read back by a different OS process.

    That is what "restart-persisted" means here: the settings resolver keeps no
    in-process state (``cache.WIRED_INTO_READ_PATH`` is False), so the only place a
    value can live is the database. The second process opens its own engine and reads
    through the same ``SettingsService`` the API uses.
    """
    from tests._pos_helpers import make_tenant, purge_test_tenant

    db_url = os.environ["DATABASE_URL_APP"]
    admin_url = os.environ["DATABASE_URL_ADMIN"]
    engine, factory, tenant_id, user_id = await make_tenant(db_url, "p3restart")
    try:
        from app.core.db import bind_tenant
        from app.modules.settings.service import SettingsService

        async with factory() as s:
            await bind_tenant(s, tenant_id)
            svc = SettingsService(s, tenant_id)
            await svc.set(
                "pos.return_max_days", 45, permissions=None, bypass_approval=True
            )
            await svc.set(
                "print.invoice_prefix", "RST", permissions=None, bypass_approval=True
            )
            await s.commit()
        await engine.dispose()

        script = (
            "import asyncio, json, os\n"
            "from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker\n"
            "from app.core.db import bind_tenant\n"
            "from app.modules.settings.service import SettingsService\n"
            "async def main():\n"
            "    e = create_async_engine(os.environ['DATABASE_URL_APP'],\n"
            "        connect_args={'statement_cache_size': 0})\n"
            "    f = async_sessionmaker(e, expire_on_commit=False)\n"
            "    async with f() as s:\n"
            f"        await bind_tenant(s, '{tenant_id}')\n"
            f"        svc = SettingsService(s, '{tenant_id}')\n"
            "        out = {k: await svc.value(k) for k in\n"
            "               ('pos.return_max_days', 'print.invoice_prefix')}\n"
            "    await e.dispose()\n"
            "    print(json.dumps(out, default=str))\n"
            "asyncio.run(main())\n"
        )
        import subprocess
        import sys

        env = dict(os.environ)
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            env=env,
            cwd=os.getcwd(),
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        assert out["pos.return_max_days"] == 45, out
        assert out["print.invoice_prefix"] == "RST", out
        (tmp_path / "restart.json").write_text(json.dumps(out))
        with open(OUT.replace(".json", "_restart.json"), "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1, default=str)
    finally:
        from sqlalchemy.ext.asyncio import create_async_engine as _cae

        cleanup = _cae(admin_url, connect_args={"statement_cache_size": 0})
        try:
            async with cleanup.begin() as conn:
                for table in (
                    "tenant_settings_history",
                    "tenant_settings",
                    "setting_change_requests",
                ):
                    await conn.execute(
                        sa.text(f"DELETE FROM {table} WHERE tenant_id = :t"),  # noqa: S608
                        {"t": tenant_id},
                    )
        finally:
            await cleanup.dispose()
        await purge_test_tenant(admin_url, tenant_id, user_id)
