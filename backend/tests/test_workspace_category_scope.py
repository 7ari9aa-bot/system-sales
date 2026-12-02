"""A business plants its own category tree, and never reads another business's.

`_has_categories` used to count the whole account, so choosing apparel on a fresh workspace
found the first workspace's categories, planted nothing, and the new workspace opened with an
empty tree. The count now asks about the workspace the request is working in, and an unscoped
caller (worker, job, script) keeps the account-wide answer because it has no workspace to be
wrong about.

These are the DB tests the fix was missing: they prove the second workspace in one account gets
its own tree, that the rows land stamped with their own workspace, and that re-choosing does not
plant twice inside a workspace.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.shop_type import APPAREL_STARTER_TREE, _has_categories, choose_vertical
from app.core.tenancy import reset_current_scope, set_current_scope
from app.modules.catalog.models import Category
from app.modules.identity.models import Workspace

pytestmark = pytest.mark.asyncio

TREE_SIZE = sum(1 + len(children) for children in APPAREL_STARTER_TREE.values())


async def _two_workspaces(db, tid):
    first = Workspace(tenant_id=tid, name="محل أول", slug=f"w1-{uuid.uuid4().hex[:6]}")
    second = Workspace(tenant_id=tid, name="محل تاني", slug=f"w2-{uuid.uuid4().hex[:6]}")
    db.add_all([first, second])
    await db.flush()
    return first, second


async def _rows_of(db, workspace_id):
    return list(
        (
            await db.execute(
                select(Category)
                .where(Category.workspace_id == workspace_id)
                .order_by(Category.name)
            )
        ).scalars()
    )


async def test_the_second_workspace_in_one_account_gets_its_own_tree(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    first, second = await _two_workspaces(db, tid)

    token = set_current_scope(first.id, None)
    try:
        planted_first = await choose_vertical(db, tid, "apparel", user_id=tenant_ctx.user.id)
    finally:
        reset_current_scope(token)

    token = set_current_scope(second.id, None)
    try:
        planted_second = await choose_vertical(db, tid, "apparel", user_id=tenant_ctx.user.id)
    finally:
        reset_current_scope(token)

    assert planted_first["categories_created"] == TREE_SIZE
    assert planted_second["categories_created"] == TREE_SIZE, (
        "the second business saw the first one's categories and planted nothing"
    )

    first_rows = await _rows_of(db, first.id)
    second_rows = await _rows_of(db, second.id)
    assert len(first_rows) == TREE_SIZE
    assert len(second_rows) == TREE_SIZE
    assert {c.id for c in first_rows}.isdisjoint({c.id for c in second_rows})
    # Each tree is rooted in its own workspace, with the same branches as data.
    assert {c.name for c in second_rows if c.parent_id is None} == set(APPAREL_STARTER_TREE)


async def test_the_scoped_check_answers_about_its_own_workspace_only(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    first, second = await _two_workspaces(db, tid)

    token = set_current_scope(first.id, None)
    try:
        await choose_vertical(db, tid, "apparel", user_id=tenant_ctx.user.id)
    finally:
        reset_current_scope(token)

    token = set_current_scope(second.id, None)
    try:
        assert await _has_categories(db, tid) is False
    finally:
        reset_current_scope(token)

    token = set_current_scope(first.id, None)
    try:
        assert await _has_categories(db, tid) is True
    finally:
        reset_current_scope(token)


async def test_re_choosing_inside_one_workspace_does_not_plant_twice(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    first, _second = await _two_workspaces(db, tid)

    token = set_current_scope(first.id, None)
    try:
        await choose_vertical(db, tid, "apparel", user_id=tenant_ctx.user.id)
        again = await choose_vertical(db, tid, "apparel", user_id=tenant_ctx.user.id)
        assert again["categories_created"] == 0
        assert len(await _rows_of(db, first.id)) == TREE_SIZE
    finally:
        reset_current_scope(token)


async def test_an_unscoped_caller_keeps_the_account_wide_answer(db, tenant_ctx) -> None:
    """Workers and jobs have no workspace to be wrong about, so NULL keeps its old meaning."""
    tid = tenant_ctx.tenant_id
    first, _second = await _two_workspaces(db, tid)

    assert await _has_categories(db, tid) is False

    token = set_current_scope(first.id, None)
    try:
        await choose_vertical(db, tid, "apparel", user_id=tenant_ctx.user.id)
    finally:
        reset_current_scope(token)

    assert await _has_categories(db, tid) is True
