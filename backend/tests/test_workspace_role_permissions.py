"""A workspace's own role reaches the request's permission codes.

The audit found ``build_tenant_context`` reading ``TenantUser.role_id`` only:
``WorkspaceMembership.role_id`` was never read on the request path, so the role a
person holds in one business inside an account did not affect what they could do
there — and the Cairo shop's cashier carried the distribution company's codes.
These cases pin the new lookup without a database: the helper is fed a session
that answers exactly what the query would have returned.
"""

from __future__ import annotations

import uuid

from app.platform.identity.deps import _workspace_role_permissions


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class _FakeSession:
    """Answers the two shapes the helper executes, and records them."""

    def __init__(self, role_id, codes):
        self._role_id = role_id
        self._codes = codes
        self.statements: list[str] = []

    async def execute(self, statement):
        sql = str(statement)
        self.statements.append(sql)
        if "workspace_memberships" in sql:
            return _Rows([self._role_id])
        return _Rows([(code,) for code in self._codes])


async def test_the_workspace_role_codes_are_returned() -> None:
    role_id = uuid.uuid4()
    session = _FakeSession(role_id, ["apparel.catalog.write", "apparel.pos.use"])

    codes = await _workspace_role_permissions(
        session, user_id=uuid.uuid4(), workspace_id=uuid.uuid4()
    )

    assert codes == {"apparel.catalog.write", "apparel.pos.use"}
    assert "workspace_memberships" in session.statements[0]


async def test_a_person_with_no_membership_gets_nothing_and_costs_one_query() -> None:
    """No row means no workspace role: an empty set, never the tenant's codes."""
    session = _FakeSession(None, ["apparel.catalog.write"])

    codes = await _workspace_role_permissions(
        session, user_id=uuid.uuid4(), workspace_id=uuid.uuid4()
    )

    assert codes == set()
    assert len(session.statements) == 1


async def test_a_membership_without_a_role_grants_nothing_extra() -> None:
    session = _FakeSession(None, ["apparel.catalog.write"])

    assert (
        await _workspace_role_permissions(session, user_id=uuid.uuid4(), workspace_id=uuid.uuid4())
        == set()
    )


def test_the_request_path_unions_the_workspace_role_into_the_permission_codes() -> None:
    """Source-level: the context builder actually calls it, additively."""
    import inspect

    from app.platform.identity import deps

    source = inspect.getsource(deps.build_tenant_context)
    assert "_workspace_role_permissions(" in source
    assert "perms |=" in source, "the workspace role must add to, never replace, the tenant codes"
