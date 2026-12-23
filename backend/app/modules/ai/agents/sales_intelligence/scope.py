"""Branch/workspace scope for owner-assistant reads — enforced in code.

Review loop round 1 (team2 E2/E3): ``analytics_agent.include_branches``
was a prompt sentence ("analyse only these branch IDs") and the
workspace (business) scope reached only the metric tools, so raw reads
returned tenant-wide rows across branches/businesses whenever the
model ignored the hint. Scope is now a server-side predicate:

* Branch scope: ``run_sales_analysis`` binds the setting's branch IDs
  here for the whole turn (``branch_scope``); branch-bearing reads add
  ``branch_predicate(<warehouse column>)`` to their SQL. Empty setting
  = all branches (the setting's own contract); a garbage ID fails
  closed at bind time instead of silently widening to all.
* Workspace scope: the request's validated ``current_scope()``
  (identity.deps.resolve_scope) — rows pinned to another workspace are
  excluded; NULL-workspace rows are tenant-wide by the §151 contract
  and stay visible, exactly as the screens treat them.

Predicates are always-on SQL fragments with NULL-guarded bind params,
so a scoped and an unscoped turn run the same statement shape and no
call site can forget the filter by forgetting a conditional. Column /
alias arguments are server constants, validated as plain identifiers.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from contextlib import contextmanager
from contextvars import ContextVar

_BRANCHES: ContextVar[frozenset[uuid.UUID] | None] = ContextVar(
    "si_allowed_branch_ids", default=None
)

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?$")


def _check_ident(column: str) -> str:
    if not _IDENT.match(column):
        raise ValueError(f"scope predicate column must be a plain identifier, got {column!r}")
    return column


@contextmanager
def branch_scope(branch_ids: Iterable[object] | None):
    """Bind the turn's allowed branches. None/empty = all branches.

    A non-UUID entry raises: a misconfigured restriction must fail
    closed (the turn errors honestly), never read as "all branches".
    """
    allowed: frozenset[uuid.UUID] | None = None
    if branch_ids:
        allowed = frozenset(uuid.UUID(str(b)) for b in branch_ids)
    token = _BRANCHES.set(allowed)
    try:
        yield
    finally:
        _BRANCHES.reset(token)


def allowed_branch_ids() -> frozenset[uuid.UUID] | None:
    """The turn's allowed branch IDs, or None when unrestricted."""
    return _BRANCHES.get()


def branch_param() -> dict:
    allowed = _BRANCHES.get()
    return {"allowed_branch_ids": None if allowed is None else sorted(str(b) for b in allowed)}


def branch_predicate(column: str) -> tuple[str, dict]:
    """SQL fragment + params restricting ``column`` (a warehouse/branch
    id) to the turn's allowed branches; unrestricted when unbound."""
    column = _check_ident(column)
    fragment = (
        f" AND (CAST(:allowed_branch_ids AS uuid[]) IS NULL"
        f" OR {column} = ANY(CAST(:allowed_branch_ids AS uuid[])))"
    )
    return fragment, branch_param()


def workspace_param() -> dict:
    from app.core.tenancy import current_scope

    workspace_id, _location_id = current_scope()
    return {"scope_workspace_id": None if workspace_id is None else str(workspace_id)}


def workspace_predicate(alias: str) -> tuple[str, dict]:
    """SQL fragment + params excluding rows pinned to another workspace
    than the request's validated scope (NULL = tenant-wide, visible)."""
    alias = _check_ident(alias)
    fragment = (
        f" AND (CAST(:scope_workspace_id AS uuid) IS NULL"
        f" OR {alias}.workspace_id IS NULL"
        f" OR {alias}.workspace_id = CAST(:scope_workspace_id AS uuid))"
    )
    return fragment, workspace_param()
