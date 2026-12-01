"""The scheduler's two job tables, checked where a mistake is silent.

``scheduler_worker`` has two ways to make something run: ``GLOBAL_SWEEPERS``
(zero-argument, cross-tenant, called every interval) and ``RECURRING_JOBS``
(per-tenant, seeded as a ``scheduled_jobs`` row and dispatched to a registered
handler with ``(session, tenant_id, payload)``).

Putting an entry in the wrong table does not raise at import and does not fail
a request: the global loop does ``await handler()``, so a non-callable value is
caught by the per-sweeper ``except`` and logged once a minute forever, and the
recurring loop simply never seeds a row. Either way the feature is dead and the
only evidence is a log line nobody reads. This module parses the source with
``ast`` rather than importing it, so the check runs on any interpreter, with or
without the backend's dependencies installed.
"""

from __future__ import annotations

import ast
import pathlib

SOURCE = pathlib.Path(__file__).resolve().parents[1] / "app" / "workers" / "scheduler_worker.py"

#: The dict names this module guards.
GLOBAL = "GLOBAL_SWEEPERS"
RECURRING = "RECURRING_JOBS"


def _module() -> ast.Module:
    return ast.parse(SOURCE.read_text(encoding="utf-8"))


def _assigned_dict(name: str) -> ast.Dict:
    for node in _module().body:
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = node.targets
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            assert isinstance(value, ast.Dict), f"{name} is not a dict literal"
            return value
    raise AssertionError(f"{name} not found in {SOURCE.name}")


def _entries(name: str) -> dict[str, ast.expr]:
    """Key -> the tuple's second element (the handler), for every entry."""
    found: dict[str, ast.expr] = {}
    table = _assigned_dict(name)
    for key, value in zip(table.keys, table.values, strict=True):
        if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
            continue
        assert isinstance(value, ast.Tuple) and len(value.elts) == 2, (
            f"{name}[{key.value}] is not a (interval, handler) pair"
        )
        found[key.value] = value.elts[1]
    return found


def test_every_global_sweeper_is_wired_to_something_callable():
    """The bug this test exists for: ``"automation.schedules": (interval, {})``.

    A dict literal in the handler slot type-checks as an expression and the
    annotation only says ``Callable[[], object]``, so nothing complains until
    the loop tries to call it.
    """
    non_callable = {
        name: ast.unparse(value)
        for name, value in _entries(GLOBAL).items()
        if isinstance(value, (ast.Dict, ast.List, ast.Set, ast.Constant, ast.Tuple))
    }
    assert not non_callable, f"global sweepers wired to a non-callable: {non_callable}"


def test_every_recurring_job_has_a_registered_handler():
    """A handler nobody seeds never runs; a seeded job with no handler fails every attempt."""
    registered = {
        node.args[0].value
        for node in ast.walk(_module())
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "register_job_handler"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    produced = set(_entries(RECURRING))
    assert produced - registered == set(), "recurring jobs with no handler"
    # The reverse direction is not asserted: several handlers are triggered by
    # domain code (an order, a webhook) rather than by a recurring row.


def test_the_workflow_schedule_poll_is_a_per_tenant_recurring_job():
    """§15 Schedules. ``run_due_schedules`` takes a tenant_id and the claim needs the
    tenant GUC bound, which only the recurring-job path provides — the global
    sweeper path has no session at all."""
    assert "automation.schedules" in _entries(RECURRING)
    assert "automation.schedules" not in _entries(GLOBAL)
