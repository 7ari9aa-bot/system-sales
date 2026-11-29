"""A metric that names a table must name a table that exists.

The semantic registry is what an answer is built from: a definition carries the table it
reads and the column that carries its event, and the compiler turns that into SQL. So the
definition is a claim about the database, and a claim nobody checks rots. ``collected_revenue``
said it read ``payments``; the table is ``order_payments``, and nothing noticed because the
compiled statement was written separately from the definition it claims to implement.

Three things are enforced here:

* every table a definition names is a real table in the models;
* every registered metric either compiles, is a composite, or is listed in ``DEFERRED``
  with the reason it cannot be computed yet — "declared but silently uncomputable" is how
  a dashboard shows zero for something that was never measured;
* ``DEFERRED`` has no entries that actually compile, so the list cannot rot the other way.
"""

from __future__ import annotations

import importlib

import pytest

# Import the modules whose tables the definitions read, so Base.metadata is populated:
# the application loads its models lazily and an unimported module contributes nothing.
for _module in (
    "catalog",
    "orders",
    "inventory",
    "purchasing",
    "financial",
    "expenses",
    "customers",
    "taxation",
    "einvoice",
    "pos",
    "pricing",
):
    importlib.import_module(f"app.applications.apparel.modules.{_module}.models")

from app.applications.apparel.modules.analytics.compiler import (  # noqa: E402
    _STATEMENTS,
    DEFERRED,
    computable_metric_names,
)
from app.applications.apparel.modules.analytics.semantic import all_metrics  # noqa: E402
from app.core.db import Base  # noqa: E402

#: Schema-qualified names in metadata ("apparel.orders"); the registry names the table.
TABLES = {name.split(".")[-1] for name in Base.metadata.tables}


def _sources(definition) -> list[str]:
    return [token for token in definition.source.replace("+", " ").split() if token]


@pytest.mark.parametrize("name", sorted(all_metrics()))
def test_every_named_source_is_a_real_table(name: str) -> None:
    definition = all_metrics()[name]
    if definition.source == "composite":
        return  # computed from its components, reads no table of its own
    unknown = [table for table in _sources(definition) if table not in TABLES]
    assert not unknown, (
        f"{name} claims to read {unknown}, which is not a table in the models — "
        "either the definition or the statement is describing a database we do not have"
    )


@pytest.mark.parametrize("name", sorted(all_metrics()))
def test_every_metric_is_computable_or_deferred_with_a_reason(name: str) -> None:
    definition = all_metrics()[name]
    if definition.source == "composite":
        return
    assert name in _STATEMENTS or name in DEFERRED, (
        f"{name} is registered but has neither a compiled statement nor an entry in "
        "DEFERRED: it would answer 'zero' forever and nothing would say so"
    )


def test_deferred_metrics_say_why() -> None:
    silent = sorted(name for name, reason in DEFERRED.items() if len(reason.strip()) < 20)
    assert not silent, f"deferred with no real reason: {silent}"


def test_deferred_does_not_list_metrics_that_compile() -> None:
    contradictory = sorted(set(DEFERRED) & set(_STATEMENTS))
    assert not contradictory, (
        f"{contradictory} are deferred and compiled at once: one of the two is stale"
    )


def test_a_deferred_metric_is_never_offered_as_computable() -> None:
    offered = computable_metric_names()
    assert not (offered & set(DEFERRED)), "a deferred metric must not be advertised as computable"


def test_every_compiled_statement_is_tenant_scoped() -> None:
    """The compiler asserts this at run time; a new statement should fail here instead."""
    unscoped = sorted(
        name for name, (sql, _alias) in _STATEMENTS.items() if ":tenant_id" not in sql
    )
    assert not unscoped, f"statements that read across tenants: {unscoped}"


def test_the_sector_metrics_the_report_asked_for_are_registered() -> None:
    """The report's §14 list, so a definition cannot be dropped by a refactor."""
    required = {
        "sell_through",
        "sell_through_by_size",
        "sell_through_by_colour",
        "size_stockout_rate",
        "return_rate_by_variant",
        "variant_gross_margin",
        "season_aging",
        "units_sold",
    }
    missing = sorted(required - set(all_metrics()))
    assert not missing, f"registered metrics lost in a refactor: {missing}"
