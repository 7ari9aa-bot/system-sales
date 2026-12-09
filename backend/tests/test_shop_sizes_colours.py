"""A shop's own size sets and colours, kept as data.

A shop that defined nothing sees exactly the lists the till has always offered, so nothing changes
for it. A shop that defined its own sees only its own, so it can drop a colour it never sells.
Names are cleaned the same way the size x colour matrix cleans them, and duplicates that differ only
by case or spaces are one entry.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import ValidationError
from app.modules.catalog.apparel.options import (
    DEFAULT_COLOURS,
    DEFAULT_SIZE_SETS,
    ShopOptionsService,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
async def _retail_core(db, tenant_ctx):
    """The route cases post to a real router, and the catalogue is gated on the
    subscription (``retail.core``): without this the gate answers ``not_entitled``
    and every route case fails with 403 before the handler runs. The service cases
    do not need it, but sharing the fixture keeps the file to one shape — the rows
    live in the test transaction and roll back with it."""
    from tests._pos_helpers import entitle_retail_core

    await entitle_retail_core(db, tenant_ctx.tenant_id)


async def test_a_shop_that_defined_nothing_sees_the_defaults(db, tenant_ctx) -> None:
    out = await ShopOptionsService.get(db, tenant_ctx.tenant_id)
    assert out["customised"] is False
    assert out["size_sets"] == DEFAULT_SIZE_SETS
    assert out["colours"] == DEFAULT_COLOURS


def test_the_defaults_are_the_lists_the_till_offered_before() -> None:
    assert DEFAULT_SIZE_SETS["clothing"] == ["S", "M", "L", "XL", "XXL"]
    assert DEFAULT_SIZE_SETS["pants"] == ["28", "30", "32", "34", "36", "38", "40", "42", "44"]
    # The built-in shoes are the full EU range now (settings map G13, phase 6): the old
    # 39–43 was a partial rack, and the size-system setting drives this list.
    assert DEFAULT_SIZE_SETS["shoes"] == [
        "36",
        "37",
        "38",
        "39",
        "40",
        "41",
        "42",
        "43",
        "44",
        "45",
        "46",
        "47",
    ]
    assert [c["name"] for c in DEFAULT_COLOURS][:3] == ["أسود", "أبيض", "كحلي"]
    # Ten the till always offered, plus the product form's eight quick swatches (D27,
    # phase 6) — the form's beige is dropped, the backend's #D6C3A5 is the one beige.
    assert len(DEFAULT_COLOURS) == 18
    assert [c for c in DEFAULT_COLOURS if c["name"] == "بيج"] == [{"name": "بيج", "hex": "#D6C3A5"}]
    assert "هافان" in [c["name"] for c in DEFAULT_COLOURS]
    assert all(c["hex"].startswith("#") for c in DEFAULT_COLOURS)


async def test_a_shop_can_save_its_own_size_sets_and_gets_only_those(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_size_sets(
        db, tid, {"رجالي": ["M", "L", "XL"], "مواليد": ["0-3", "3-6"]}
    )
    out = await ShopOptionsService.get(db, tid)
    assert out["size_sets"] == {"رجالي": ["M", "L", "XL"], "مواليد": ["0-3", "3-6"]}
    assert out["customised"] is True
    # colours were not touched, so they are still the defaults
    assert out["colours"] == DEFAULT_COLOURS


async def test_a_shop_can_save_its_own_colours_and_drops_the_ones_it_does_not_sell(
    db, tenant_ctx
) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(
        db, tid, [{"name": "أسود", "hex": "#000000"}, {"name": "عنابي", "hex": "#800020"}]
    )
    out = await ShopOptionsService.get(db, tid)
    assert [c["name"] for c in out["colours"]] == ["أسود", "عنابي"]
    assert out["size_sets"] == DEFAULT_SIZE_SETS


async def test_saving_again_replaces_the_previous_list_not_adds_to_it(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(db, tid, [{"name": "أسود"}, {"name": "أبيض"}])
    await ShopOptionsService.save_colours(db, tid, [{"name": "أحمر"}])
    assert [c["name"] for c in (await ShopOptionsService.get(db, tid))["colours"]] == ["أحمر"]


async def test_the_order_the_owner_gave_is_kept(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(db, tid, [{"name": "ج"}, {"name": "أ"}, {"name": "ب"}])
    assert [c["name"] for c in (await ShopOptionsService.get(db, tid))["colours"]] == [
        "ج",
        "أ",
        "ب",
    ]
    await ShopOptionsService.save_size_sets(db, tid, {"z": ["L", "S", "M"]})
    assert (await ShopOptionsService.get(db, tid))["size_sets"]["z"] == ["L", "S", "M"]


async def test_names_are_cleaned_like_the_matrix_cleans_them(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_size_sets(db, tid, {"  أطفال  ": ["٢ سنة", "  4   سنوات "]})
    out = await ShopOptionsService.get(db, tid)
    assert out["size_sets"] == {"أطفال": ["2 سنة", "4 سنوات"]}


async def test_duplicates_that_differ_only_by_case_or_spaces_are_one_entry(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(
        db, tid, [{"name": "Red"}, {"name": " red "}, {"name": "RED"}, {"name": "Blue"}]
    )
    assert [c["name"] for c in (await ShopOptionsService.get(db, tid))["colours"]] == [
        "Red",
        "Blue",
    ]
    await ShopOptionsService.save_size_sets(db, tid, {"a": ["m", "M", "L"]})
    # a letter size is upper-cased exactly as the matrix does, so "m" and "M" are one size
    assert (await ShopOptionsService.get(db, tid))["size_sets"]["a"] == ["M", "L"]


async def test_two_sets_with_the_same_name_are_refused(db, tenant_ctx) -> None:
    with pytest.raises(ValidationError, match="size set"):
        await ShopOptionsService.save_size_sets(
            db, tenant_ctx.tenant_id, {"رجالي": ["M"], " رجالي ": ["L"]}
        )


@pytest.mark.parametrize(
    "bad",
    [{}, {"a": []}, {"": ["M"]}, {"a": [""]}, {"a": ["  "]}, {"a": ["x" * 64]}],
)
async def test_an_empty_or_oversized_size_set_is_refused_and_changes_nothing(
    db, tenant_ctx, bad
) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_size_sets(db, tid, {"keep": ["M"]})
    with pytest.raises(ValidationError):
        await ShopOptionsService.save_size_sets(db, tid, bad)
    assert (await ShopOptionsService.get(db, tid))["size_sets"] == {"keep": ["M"]}


@pytest.mark.parametrize("bad", ["red", "#12345", "#GGGGGG", "#1234567", "rgb(1,2,3)", "<x>"])
async def test_a_colour_hex_must_be_a_six_digit_hash_code(db, tenant_ctx, bad) -> None:
    with pytest.raises(ValidationError, match="hex"):
        await ShopOptionsService.save_colours(db, tenant_ctx.tenant_id, [{"name": "x", "hex": bad}])


async def test_a_colour_hex_is_optional_and_stored_upper_case(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(db, tid, [{"name": "a"}, {"name": "b", "hex": "#aabbcc"}])
    cols = (await ShopOptionsService.get(db, tid))["colours"]
    assert cols[0]["hex"] is None
    assert cols[1]["hex"] == "#AABBCC"


async def test_an_empty_colour_list_or_a_colour_with_no_name_is_refused(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    for bad in ([], [{"name": ""}], [{"name": "   "}], [{}]):
        with pytest.raises(ValidationError):
            await ShopOptionsService.save_colours(db, tid, bad)


async def test_the_sizes_in_a_set_are_limited(db, tenant_ctx) -> None:
    with pytest.raises(ValidationError, match="at most"):
        await ShopOptionsService.save_size_sets(
            db, tenant_ctx.tenant_id, {"a": [str(i) for i in range(61)]}
        )
    with pytest.raises(ValidationError, match="at most"):
        await ShopOptionsService.save_size_sets(
            db, tenant_ctx.tenant_id, {f"s{i}": ["M"] for i in range(41)}
        )
    with pytest.raises(ValidationError, match="at most"):
        await ShopOptionsService.save_colours(
            db, tenant_ctx.tenant_id, [{"name": f"c{i}"} for i in range(201)]
        )


async def test_resetting_brings_the_defaults_back(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(db, tid, [{"name": "عنابي"}])
    await ShopOptionsService.save_size_sets(db, tid, {"x": ["M"]})
    await ShopOptionsService.reset(db, tid)
    out = await ShopOptionsService.get(db, tid)
    assert out["customised"] is False
    assert out["colours"] == DEFAULT_COLOURS
    assert out["size_sets"] == DEFAULT_SIZE_SETS


async def test_one_shops_lists_never_show_in_another(db, tenant_ctx) -> None:
    await ShopOptionsService.save_colours(db, tenant_ctx.tenant_id, [{"name": "عنابي"}])
    other = await ShopOptionsService.get(db, uuid.uuid4())
    assert other["customised"] is False
    assert other["colours"] == DEFAULT_COLOURS


async def test_the_defaults_returned_cannot_be_changed_by_a_caller(db, tenant_ctx) -> None:
    out = await ShopOptionsService.get(db, tenant_ctx.tenant_id)
    out["colours"].append({"name": "x", "hex": None})
    out["size_sets"]["clothing"].append("ZZ")
    again = await ShopOptionsService.get(db, tenant_ctx.tenant_id)
    assert len(again["colours"]) == len(DEFAULT_COLOURS)
    assert again["size_sets"]["clothing"] == ["S", "M", "L", "XL", "XXL"]


# ── the order a rack is read must use the shop's own letter sizes ─────────────────────────────


def test_the_rack_order_is_unchanged_for_the_built_in_letter_sizes() -> None:
    from app.modules.catalog.apparel.matrix import size_sort_key

    ordered = sorted(["XL", "S", "L", "M"], key=size_sort_key)
    assert ordered == ["S", "M", "L", "XL"]


# ── through the real routes ────────────────────────────────────────────────────────────────────


class _TestClient:
    """One app build per test: ``create_app()`` compiles every route's regexes, so
    rebuilding it per call costs minutes when the machine is busy (the seasons
    case makes seven calls and tripped the 300s per-test ceiling). The only thing
    that changes between calls is the permission set, so the overrides are
    re-pointed per call on the same app."""

    def __init__(self, db, tenant_ctx):
        from tests.security.test_role_authz_matrix import _authz_app

        self.db = db
        self.tenant_ctx = tenant_ctx
        self.app = _authz_app()

    async def __call__(self, method, path, *, perms, body=None):
        from httpx import ASGITransport, AsyncClient

        from app.modules.identity.deps import AuthedUser, TenantContext, get_db, get_tenant_ctx

        ctx = TenantContext(
            session=self.db,
            user=AuthedUser(
                id=self.tenant_ctx.user.id,
                tenant_id=self.tenant_ctx.tenant_id,
                role_code="x",
                is_platform_admin=False,
            ),
            tenant_id=self.tenant_ctx.tenant_id,
            role_code="x",
            permission_codes=perms,
        )
        db = self.db

        async def _db():
            yield db

        self.app.dependency_overrides[get_tenant_ctx] = lambda: ctx
        self.app.dependency_overrides[get_db] = _db
        async with AsyncClient(
            transport=ASGITransport(app=self.app), base_url="http://test", timeout=120
        ) as client:
            return await client.request(method, path, json=body)


READ = {"products:read"}
WRITE = {"products:read", "products:write"}
URL = "/api/v1/apparel/options"


async def test_the_route_returns_the_defaults_to_a_reader(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    r = await call("GET", URL, perms=READ)
    assert r.status_code == 200, r.text
    assert r.json()["customised"] is False
    assert len(r.json()["colours"]) == len(DEFAULT_COLOURS)


async def test_the_route_saves_colours_and_size_sets_for_a_writer(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    c = await call(
        "PUT",
        URL + "/colours",
        perms=WRITE,
        body={"colours": [{"name": "عنابي", "hex": "#800020"}]},
    )
    assert c.status_code == 200, c.text
    s = await call(
        "PUT",
        URL + "/size-sets",
        perms=WRITE,
        body={"size_sets": {"رجالي": ["M", "L"]}},
    )
    assert s.status_code == 200, s.text
    got = (await call("GET", URL, perms=READ)).json()
    assert got["customised"] is True
    assert got["colours"] == [{"name": "عنابي", "hex": "#800020"}]
    assert got["size_sets"] == {"رجالي": ["M", "L"]}


async def test_a_reader_cannot_save_or_reset(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    body = {"colours": [{"name": "x"}]}
    assert (await call("PUT", URL + "/colours", perms=READ, body=body)).status_code == 403
    assert (
        await call("PUT", URL + "/size-sets", perms=READ, body={"size_sets": {"a": ["M"]}})
    ).status_code == 403
    assert (await call("DELETE", URL, perms=READ)).status_code == 403


async def test_the_route_refuses_a_bad_colour_with_a_clear_error(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    r = await call(
        "PUT",
        URL + "/colours",
        perms=WRITE,
        body={"colours": [{"name": "x", "hex": "red"}]},
    )
    assert r.status_code in (400, 422), r.text
    assert (await call("GET", URL, perms=READ)).json()["customised"] is False


async def test_the_route_resets_to_the_defaults(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    await call("PUT", URL + "/colours", perms=WRITE, body={"colours": [{"name": "x"}]})
    r = await call("DELETE", URL, perms=WRITE)
    assert r.status_code == 200, r.text
    assert r.json()["customised"] is False
    assert len(r.json()["colours"]) == len(DEFAULT_COLOURS)


# ── gaps found by mutation ─────────────────────────────────────────────────────────────────────


async def test_size_sets_come_back_in_the_order_the_owner_gave_not_by_name(db, tenant_ctx) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_size_sets(
        db, tid, {"ز": ["M"], "أ": ["M"], "م": ["M"], "ب": ["M"]}
    )
    assert list((await ShopOptionsService.get(db, tid))["size_sets"]) == ["ز", "أ", "م", "ب"]


async def test_every_query_names_the_shop_it_is_for(db, tenant_ctx, monkeypatch) -> None:
    """Row-level security is the backstop. Each statement must also name the shop itself, so a
    missing policy or a privileged connection can never read or wipe another shop's lists."""
    tid = tenant_ctx.tenant_id
    seen: list[str] = []
    real = db.execute

    async def spy(stmt, *a, **k):
        seen.append(str(stmt.compile()))
        return await real(stmt, *a, **k)

    monkeypatch.setattr(db, "execute", spy)
    await ShopOptionsService.save_size_sets(db, tid, {"a": ["M"]})
    await ShopOptionsService.save_colours(db, tid, [{"name": "x"}])
    await ShopOptionsService.get(db, tid)
    await ShopOptionsService.reset(db, tid)
    own = [q for q in seen if "shop_size_sets" in q or "shop_colours" in q]
    assert own, "no statement touched the shop's lists"
    for q in own:
        if q.lstrip().upper().startswith(("SELECT", "DELETE")):
            assert "tenant_id =" in q, f"statement does not name the shop: {q[:90]}"


async def test_a_failed_save_leaves_the_previous_size_sets_untouched(
    db, tenant_ctx, monkeypatch
) -> None:
    """Replace is delete-then-insert: if the insert fails the old lists must still be there, with
    no savepoint wrapped around the call from outside."""
    from app.modules.catalog.models import ShopSizeSet

    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_size_sets(db, tid, {"keep": ["M"]})
    real_add = db.add
    calls = {"n": 0}

    def flaky(obj):
        if isinstance(obj, ShopSizeSet):
            calls["n"] += 1
            raise RuntimeError("boom")
        return real_add(obj)

    monkeypatch.setattr(db, "add", flaky)
    with pytest.raises(RuntimeError):
        await ShopOptionsService.save_size_sets(db, tid, {"new": ["L"]})
    monkeypatch.setattr(db, "add", real_add)
    assert (await ShopOptionsService.get(db, tid))["size_sets"] == {"keep": ["M"]}


async def test_a_failed_save_leaves_the_previous_colours_untouched(
    db, tenant_ctx, monkeypatch
) -> None:
    from app.modules.catalog.models import ShopColour

    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(db, tid, [{"name": "keep"}])
    real_add = db.add

    def flaky(obj):
        if isinstance(obj, ShopColour):
            raise RuntimeError("boom")
        return real_add(obj)

    monkeypatch.setattr(db, "add", flaky)
    with pytest.raises(RuntimeError):
        await ShopOptionsService.save_colours(db, tid, [{"name": "new"}])
    monkeypatch.setattr(db, "add", real_add)
    assert [c["name"] for c in (await ShopOptionsService.get(db, tid))["colours"]] == ["keep"]


# ── D27: adding one colour merges, never replaces ────────────────────────────────────────────


async def test_adding_one_colour_keeps_the_whole_palette(db, tenant_ctx) -> None:
    """The product form's old PUT replaced the palette with its local list; add_colour
    merges one colour in and leaves the other seventeen alone (settings map D27)."""
    tid = tenant_ctx.tenant_id
    merged = await ShopOptionsService.add_colour(db, tid, {"name": "تركوازي", "hex": "#40E0D0"})
    assert len(merged) == len(DEFAULT_COLOURS) + 1
    assert merged[-1] == {"name": "تركوازي", "hex": "#40E0D0"}
    assert [c["name"] for c in merged[: len(DEFAULT_COLOURS)]] == [
        c["name"] for c in DEFAULT_COLOURS
    ]
    stored = (await ShopOptionsService.get(db, tid))["colours"]
    assert stored == merged


async def test_adding_a_colour_that_is_already_there_updates_its_shade_in_place(
    db, tenant_ctx
) -> None:
    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_colours(db, tid, [{"name": "أسود", "hex": "#000000"}])
    merged = await ShopOptionsService.add_colour(db, tid, {"name": " أسود ", "hex": "#111111"})
    assert merged == [{"name": "أسود", "hex": "#111111"}]


async def test_adding_a_colour_through_the_route_merges_too(db, tenant_ctx) -> None:
    call = _TestClient(db, tenant_ctx)
    r = await call(
        "POST",
        URL + "/colours/add",
        perms=WRITE,
        body={"name": "تركوازي", "hex": "#40E0D0"},
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["colours"]) == len(DEFAULT_COLOURS) + 1
    assert r.json()["colours"][-1] == {"name": "تركوازي", "hex": "#40E0D0"}
    assert (
        await call("POST", URL + "/colours/add", perms=READ, body={"name": "x"})
    ).status_code == 403


# ── G13: the size-system setting drives the built-in shoe sizes ─────────────────────────────


async def test_the_size_system_drives_the_built_in_shoe_sizes(db, tenant_ctx) -> None:
    from app.modules.settings.service import SettingsService

    tid = tenant_ctx.tenant_id
    out = await ShopOptionsService.get(db, tid)
    assert out["size_system"] == "EU"
    assert out["size_sets"]["shoes"][0] == "36"

    await SettingsService(db, tid).set("catalog.size_system", "US")
    out = await ShopOptionsService.get(db, tid)
    assert out["size_system"] == "US"
    assert out["size_sets"]["shoes"] == ["4", "5", "6", "7", "8", "9", "10", "11", "12", "13"]
    # The other sets are untouched by the system.
    assert out["size_sets"]["clothing"] == ["S", "M", "L", "XL", "XXL"]


async def test_the_size_system_never_rewrites_a_saved_set(db, tenant_ctx) -> None:
    from app.modules.settings.service import SettingsService

    tid = tenant_ctx.tenant_id
    await ShopOptionsService.save_size_sets(db, tid, {"shoes": ["39", "40"]})
    await SettingsService(db, tid).set("catalog.size_system", "UK")
    out = await ShopOptionsService.get(db, tid)
    assert out["size_sets"]["shoes"] == ["39", "40"]
