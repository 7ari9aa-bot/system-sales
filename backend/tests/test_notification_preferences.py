"""The person's own notification settings: two channels, one window, one clock.

The table has existed since §166 but nothing could write it, and the model had been
pointed at a per-channel shape the dispatcher never used — so the digest aggregator
raised AttributeError the moment a row existed. These tests pin the parts that do
not need Postgres: the window arithmetic, the accepted time shape, the schema's
"something to change" rule, and the fact that the routes exist under /users/me.
"""

from __future__ import annotations

from datetime import time

import pytest
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import text

from app.core.errors import ValidationError
from app.modules.notifications.digest import NotificationAggregator
from app.modules.notifications.models import NotificationPreference
from app.modules.notifications.router import me_router, router
from app.modules.notifications.schemas import NotificationPreferencesUpdate
from app.modules.notifications.service import NotificationPreferencesService

# --------------------------------------------------------------- the window --


def _pref(start: time | None, end: time | None) -> NotificationPreference:
    return NotificationPreference(quiet_start=start, quiet_end=end)


def test_no_window_means_never_quiet() -> None:
    assert NotificationAggregator._in_quiet_hours(_pref(None, None), now_time=time(3, 0)) is False


def test_a_daytime_window_holds_only_inside_it() -> None:
    pref = _pref(time(13, 0), time(15, 0))
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(12, 59)) is False
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(14, 0)) is True
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(15, 1)) is False


def test_an_overnight_window_wraps_around_midnight() -> None:
    """22:00 → 07:00 is the window people actually set."""
    pref = _pref(time(22, 0), time(7, 0))
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(23, 30)) is True
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(3, 0)) is True
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(12, 0)) is False


def test_the_window_is_compared_against_a_supplied_local_clock() -> None:
    """The caller resolves the person's zone; this function must not assume UTC."""
    pref = _pref(time(22, 0), time(7, 0))
    # 23:00 in Cairo is 21:00 UTC: reading it as UTC would call this "not quiet"
    assert NotificationAggregator._in_quiet_hours(pref, now_time=time(23, 0)) is True


# ----------------------------------------------------------- the time shape --


def test_hhmm_is_parsed() -> None:
    assert NotificationPreferencesService._parse_time("22:05", "start") == time(22, 5)
    assert NotificationPreferencesService._parse_time("07:00", "end") == time(7, 0)


@pytest.mark.parametrize("bad", ["2200", "25:00", "22:60", "ten", "", "22:00:00"])
def test_anything_else_is_refused(bad: str) -> None:
    with pytest.raises(ValidationError):
        NotificationPreferencesService._parse_time(bad, "start")


# --------------------------------------------------------------- the schema --


def test_an_empty_update_is_refused() -> None:
    with pytest.raises(PydanticValidationError):
        NotificationPreferencesUpdate()


def test_one_switch_is_a_valid_update() -> None:
    assert NotificationPreferencesUpdate(email_enabled=False).email_enabled is False


# ---------------------------------------------------------------- the shape --


def test_one_row_per_person_and_no_second_clock() -> None:
    """A per-channel shape and a stored timezone would both be lies the model tells."""
    assert not hasattr(NotificationPreference, "channel")
    assert not hasattr(NotificationPreference, "timezone")
    # Live defect (2026-12-07): the model also mixed in WorkspaceScopeMixin, so
    # it declared workspace_id / location_id — columns the table never had (the
    # creation migration never added them, and no later migration did). Every ORM
    # read of a preference row then raised UndefinedColumn and the GET
    # /users/me/notification-preferences 500d for every user, which the unified
    # notifications page showed as "تعذر قراءة إعدادات إشعاراتك.". The row is
    # one-per-(tenant, user) by unique index; workspace/location scoping is
    # meaningless for it.
    assert not hasattr(NotificationPreference, "workspace_id")
    assert not hasattr(NotificationPreference, "location_id")
    for column in ("in_app_enabled", "email_enabled", "push_enabled", "quiet_start", "quiet_end"):
        assert column in NotificationPreference.__table__.columns
    assert "workspace_id" not in NotificationPreference.__table__.columns
    assert "location_id" not in NotificationPreference.__table__.columns


def test_the_personal_routes_sit_under_users_me() -> None:
    me_paths = {
        (method, route.path)
        for route in me_router.routes
        for method in getattr(route, "methods", set())
    }
    assert ("GET", "/users/me/notification-preferences") in me_paths
    assert ("PUT", "/users/me/notification-preferences") in me_paths
    # and the workspace bell routes are untouched
    assert any(route.path.startswith("/notifications") for route in router.routes)


# ------------------------------------------------- the read, against Postgres --
# The shape pin above catches the model/table drift without a database. This
# test proves the endpoint's actual read path — get_or_create, then update —
# works against a database built from the migrations, i.e. the production
# shape of the table (no workspace_id / location_id columns).


async def test_get_or_create_reads_and_writes_the_real_table(db, tenant_ctx) -> None:
    """The GET behind the unified notifications page must read, not 500.

    Live defect (2026-12-07): GET /users/me/notification-preferences failed on
    production for every user — the model's WorkspaceScopeMixin declared
    workspace_id / location_id, columns the production table never had — so the
    page showed "تعذر قراءة إعدادات إشعاراتك." while rendering local defaults.
    On the unfixed model the very first SELECT raises UndefinedColumn.
    """
    tenant_id = tenant_ctx.tenant_id
    user_id = tenant_ctx.user.id

    # Production's table lacks the two scope columns migration bb22cc33dd44 was
    # supposed to add (it is recorded as applied — alembic_version is head
    # fe2026120527 — and its sibling adds ARE present on orders/conversations/
    # messages/delivery_attempts; only the notification_preferences adds are
    # missing). A fresh DB built from the migrations HAS the columns, so the
    # test drops them inside its own transaction — the fixture rolls the DDL
    # back — to exercise the production shape, not the fresh-DB one.
    await db.execute(
        text(
            "ALTER TABLE notification_preferences "
            "DROP COLUMN IF EXISTS workspace_id, DROP COLUMN IF EXISTS location_id"
        )
    )

    assert await NotificationPreferencesService.read(db, tenant_id, user_id) is None

    pref = await NotificationPreferencesService.get_or_create(db, tenant_id, user_id)
    assert pref.email_enabled is True
    assert pref.push_enabled is False
    assert pref.quiet_start is None
    assert pref.quiet_end is None

    again = await NotificationPreferencesService.get_or_create(db, tenant_id, user_id)
    assert again.id == pref.id

    updated = await NotificationPreferencesService.update(
        db,
        tenant_id,
        user_id,
        email_enabled=False,
        quiet_start="22:00",
        quiet_end="07:00",
    )
    assert updated.email_enabled is False
    assert updated.quiet_start == time(22, 0)
    assert updated.quiet_end == time(7, 0)
    assert (await NotificationPreferencesService.read(db, tenant_id, user_id)).id == pref.id
