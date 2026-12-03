"""The data repair that gives pre-intake products their category.

`POST /products/intake` threw `category_id` away (fixed in 30b98a93 / 267832b9), so the rows it
created are still `category_id = NULL` in the live shop. The migration's entire job is the SQL
it emits and the order it emits it in, so this runs `upgrade()` against a recording bind and
checks the statements — a real database here would only prove Postgres can run an UPDATE.

The three traps this guards, each one measured on the live shop:
  * a rule that runs before the tenant is bound does nothing at all under FORCE ROW LEVEL
    SECURITY and still reports success (the `fe2026120307` lesson);
  * a repair without `category_id IS NULL` overwrites a category the shopkeeper chose;
  * «تيشيرت» must be claimed before «قميص» — «تيشيرت قطن رجالي» contains neither "shirt"
    nor a shirt-only marker, but a looser keyword set would let the shirt rule take it.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

VERSIONS_DIR = Path(__file__).resolve().parent.parent / "migrations" / "versions"
BACKFILL = VERSIONS_DIR / "fe2026120310_product_category_backfill.py"


class _Result:
    def __init__(self, scalar=None, rows=()):
        self._scalar = scalar
        self._rows = list(rows)

    def scalar(self):
        return self._scalar

    def __iter__(self):
        return iter(self._rows)


class _Bind:
    """Records (sql, params); answers the two reads the migration makes."""

    def __init__(self, tenants):
        self.tenants = list(tenants)
        self.calls: list[tuple[str, dict]] = []

    def execute(self, sql, params=None):
        text = str(sql)
        params = dict(params or {})
        self.calls.append((text, params))
        if "to_regclass" in text:
            return _Result(scalar="public.products")
        if "FROM tenants" in text:
            return _Result(rows=[(t,) for t in self.tenants])
        return _Result()


class _Op:
    def __init__(self, bind):
        self._bind = bind

    def get_bind(self):
        return self._bind


def _run(tenants=("t-a",)):
    spec = importlib.util.spec_from_file_location("cat_backfill_under_test", BACKFILL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    bind = _Bind(tenants)
    module.op = _Op(bind)
    module.upgrade()
    return bind.calls


def _updates(calls):
    return [(text, params) for text, params in calls if text.lstrip().startswith("UPDATE")]


def test_every_update_runs_after_its_tenant_is_bound():
    calls = _run(tenants=("t-a", "t-b"))
    assert _updates(calls), "the repair emitted no UPDATE at all"
    bound: set[str] = set()
    for text, params in calls:
        if "set_config('app.tenant_id'" in text:
            value = params.get("tenant_id")
            if value:
                bound.add(value)
            else:
                bound.clear()  # the closing reset
            continue
        if text.lstrip().startswith("UPDATE"):
            assert params["tenant"] in bound, (
                "an UPDATE ran without app.tenant_id set: under FORCE ROW LEVEL SECURITY it "
                "matches nothing and still reports success"
            )


def test_the_repair_never_overwrites_a_category_the_shop_already_chose():
    for text, _params in _updates(_run()):
        assert "p.category_id IS NULL" in text


def test_the_t_shirt_rule_is_claimed_before_the_shirt_rule():
    names = [params["name"] for _text, params in _updates(_run())]
    assert "تيشيرتات" in names and "قمصان" in names
    assert names.index("تيشيرتات") < names.index("قمصان")


def test_no_category_is_invented_and_missing_ones_are_left_alone():
    calls = _run()
    joined = " ".join(text for text, _p in calls).upper()
    assert "INSERT" not in joined
    for text, _params in _updates(calls):
        # A category the shop does not have leaves the row untouched instead of linking it
        # to a name that only exists in this migration.
        assert "EXISTS (" in text and "c.name = :name" in text


def test_a_shop_with_no_categories_is_skipped_without_an_update():
    calls = _run(tenants=())
    assert not _updates(calls)
