"""Reachability guard for ``app/modules/**`` — the mirror of the core guard.

``tests/test_no_dead_core_modules.py`` watches ``app.core.*`` only. The v10
external review found that ``app/modules/platform/dr.py``,
``app/modules/notifications/digest.py`` and ``app/modules/catalog/external/*``
had ZERO callers outside their own tests and CI could not see it, because none
of them lives under ``app.core``. That is the repo's dominant failure mode —
"complete, unit-tested, imported by nothing" — recurring a fourth time in two
waves. This file closes the same blind spot for the ``app/modules`` tree.

The technique, restated for modules
-----------------------------------
A module member file is *reachable* if some entry point the platform actually
runs imports it, directly or transitively. Entry points ("roots") are:

    ``app/main.py``        the ASGI composition root (wires every router)
    ``app/workers/run.py`` the worker-pool composition root
    ``scripts/**``         operational/provisioning entry points
    ``migrations/**``      alembic env + version modules (models must be
                           importable for the schema, exactly as the core
                           guard accepts ``app.core.model_registry``)

Reachability is the transitive closure of the import graph over those roots:
``main -> router -> service -> engine`` makes the engine reachable. A file only
imported by another file that is itself unreachable stays unreachable — which
is precisely how "the whole feature is dead" is caught, not just one leaf.

Imports (``import`` / ``from ... import``) are what actually bind a module into
the running application, so — like the core guard — this is an AST scan, not a
grep guess. No database, no Redis, no app import: it runs locally.

Two directions, as in the core guard
------------------------------------
``KNOWN_DEAD_MODULES`` records, with a reason, the module files that are dead
TODAY. Asserting they are still unreachable is what proves the detector can
report "dead"; a detector that returned a caller for everything would pass the
positive half vacuously. Every OTHER module file must be reachable — that is
the regression guard: if a refactor orphans one, this test goes red instead of
shipping silent dead code.

Wiring a dead module is the intended signal: implement its caller, delete its
entry here, and the positive assertion keeps it wired from then on.
"""

from __future__ import annotations

import ast
import pathlib
from collections.abc import Iterator

import pytest

# The backend package root: <repo>/backend/tests/test_no_dead_modules.py
BACKEND_ROOT = pathlib.Path(__file__).resolve().parents[1]

# The tree under audit: every non-empty module member file must be reachable.
MODULES_DIR = BACKEND_ROOT / "app" / "modules"

# Source roots scanned for imports. ``app`` is the running product; ``scripts``
# and ``migrations`` are operational entry points whose imports count, exactly
# as ``tests/test_no_dead_core_modules.py`` justifies.
SOURCE_ROOTS: tuple[str, ...] = ("app", "scripts", "migrations")

# Composition roots: dotted module names the platform boots directly. Anything
# reachable from these is live product code.
ROOT_MODULES: frozenset[str] = frozenset(
    {
        "app.main",
        "app.workers.run",
    }
)

# Module files with ZERO reachable importers today, and why. Kept rather than
# deleted: a deletion is the owner's call, and a wrong deletion is unrecoverable.
# Nothing here sits in a path owned by a concurrent agent: each is a feature
# genuinely awaiting its caller, honestly recorded rather than deleted.
_ETA_CORE_WHY = (
    "ETA eReceipt core: built and tested against the mock authority; the caller "
    "(sender worker + POS hook) lands with the ETA rollout."
)

# The old single reason said "the merchant assistant is not yet wired to a route", which stopped
# being true the day the chat and voice routes landed — and a stale reason on a dead-module list is
# how a list rots: nobody re-checks it because it already explains itself. Each entry now says which
# of the three real situations it is in, so the next reader can act on it instead of trusting it.
_VOICE_MERCHANT_ONLY_WHY = (
    "Voice layer for a caller the merchant assistant does not have: the chat and voice routes are "
    "live, but they serve the shop owner asking about his own shop, and this module's job only "
    "exists once someone else is on the line (a customer ringing the shop). Recorded, not deleted; "
    "it drops the day the inbound-caller product lands or the owner decides against it."
)

_VOICE_SUPERSEDED_WHY = (
    "Superseded by the wired path, kept rather than deleted: the live runtime already does this "
    "job against the database, so wiring this copy would create a second source of truth. Listed "
    "here so nobody re-wires it by mistake."
)

KNOWN_DEAD_MODULES: dict[str, str] = {
    # --- voice: unwired until the assistant turn service owns the call ---
    "app.modules.voice.application.customer_context": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.application.hardening": _VOICE_SUPERSEDED_WHY,
    "app.modules.voice.application.inbound_calls": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.application.merchant_intelligence": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.application.omnichannel": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.application.turn_orchestrator": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.calls": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.channels": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.contracts": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.metrics": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.recording": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.resilience": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.domain.routing": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.runtime.livekit_sip": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.runtime.providers": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.runtime.recovery": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.security.channel_identity": _VOICE_MERCHANT_ONLY_WHY,
    "app.modules.voice.security.identity_verification": _VOICE_MERCHANT_ONLY_WHY,
    # Deliberately not wired yet: the mapping from route group to product, kept and coverage-tested
    # so that enforcement has no undecided route when the installation tables land. Its own
    # docstring says so ("Nothing gates on this yet"). Drops the day a gate reads it.
    "app.modules.applications.routing": (
        "route group -> product map, tested for coverage, waiting on the installation tables; "
        "nothing gates on it yet by design"
    ),
    # E-invoicing (ZATCA SA, ETA EG, Peppol AE; commit 33b5364f). The provider engines, the
    # registry and the orchestrating service are built and unit-tested, but no route or worker
    # submits a document yet: a fiscal submission is a per-country rollout decision (certificates,
    # onboarding, sandbox to production), not a one-line call. Drop an entry when its caller lands.
    "app.modules.einvoice.providers.eta.mock_authority": _ETA_CORE_WHY,
    # Sales Intelligence analytics layer (spec §5-11) — pure, LLM-free
    # contracts and math: the metric contracts, the exact midpoint drivers,
    # the maturity classifier, the number policy, the confidence engine, and
    # the two validators. Unit-tested; their CALLERS are the query compiler
    # and the sales-intelligence agent loop (next phase), per the spec's
    # dependency order (Phase 1 contracts before Phase 4+ engines).
    "app.modules.analytics.coverage": "SI Phase 7 controller — agent loop lands later.",
    # evaluation.synthetic and evaluation.golden are no longer recorded:
    # golden.py imports the generator, and the operator harness
    # (scripts/run_golden_eval.py — scripts count as import roots) runs the
    # golden scenarios. The dead-module allow-list no longer shields them.
    # The SI agent module itself — its composition root is the Phase 10
    # API route (POST /ai/sales/analyses) that lands next wave; the tools
    # register into the platform registry at import time.
    # The §8 M2 turn coordinator (turn.py) and its intake/referents pair were
    # recorded here until P1-7: hooks.py now runs every customer turn through
    # run_customer_turn, so they are reachable and belong off this list.
    # §166's digest module is REACHABLE as of the notification-preferences work:
    # the router's GET /notifications/digest builds its answer with
    # NotificationAggregator, and the dispatch gate asks it
    # (_in_quiet_hours) whether a person is inside their quiet window. Only the
    # HOLD side (add_to_digest) still has no flush worker, and nothing calls it,
    # so the module is live without the drop risk this entry used to describe.
    # §161 / ADR-038 external-commerce feature (Shopify/WooCommerce/CSV). The
    # SourceOfTruthPolicy model backs a migration-created table and every half
    # is unit-tested, but no route or worker yet constructs an adapter — that
    # needs a per-tenant connector-config surface that stores the shop's
    # credentials (Integration) and drives sync. Recorded, not deleted, until
    # that intake exists. (The CSV half of §161 is now live: it is reached from
    # the catalog router's ``/imports/*`` intake, so it is no longer listed here.)
    "app.modules.catalog.external.shopify_adapter": (
        "§161 Shopify sync. No connector-config route/worker constructs a "
        "ShopifyAdapter yet; sync_products already delegates to the live "
        "CatalogService.upsert_from_external, so only the intake is missing."
    ),
    "app.modules.catalog.external.source_of_truth": (
        "§161 source-of-truth policy model + service. Reached only by "
        "shopify_adapter (itself dead) and its tests; kept with it so the "
        "feature is not half-deleted. Table source_of_truth_policies exists."
    ),
    # Brand Marketing activation: the workspace ships in shadow with
    # publish/autonomy off, so the activation pipeline (bake-off, cost,
    # stages, takedown) has no live caller yet. Recorded, not deleted,
    # until activation is wired behind its gate.
    "app.modules.marketing.activation.bakeoff": "Marketing shadow: activation not wired.",
    "app.modules.marketing.activation.cost": "Marketing shadow: activation not wired.",
    "app.modules.marketing.activation.fake_provider": "Marketing shadow: activation not wired.",
    "app.modules.marketing.activation.shadow": "Marketing shadow: activation not wired.",
    "app.modules.marketing.activation.stages": "Marketing shadow: activation not wired.",
    "app.modules.marketing.activation.takedown": "Marketing shadow: activation not wired.",
}


def _module_name_for(path: pathlib.Path) -> str:
    """Dotted module name for a source file; ``__init__.py`` maps to its package."""
    parts = list(path.relative_to(BACKEND_ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _referenced_names(tree: ast.AST, module: str, is_package: bool) -> set[str]:
    """Every dotted name this file binds via import statements.

    ``import a.b.c`` yields a.b.c plus every package prefix (importing a module
    executes its parent packages); ``from a.b import c`` yields a.b and a.b.c.
    Both spellings of the same dependency are recorded so the closure follows
    either.
    """
    names: set[str] = set()

    def add_with_prefixes(dotted: str) -> None:
        bits = dotted.split(".")
        for i in range(1, len(bits) + 1):
            names.add(".".join(bits[:i]))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add_with_prefixes(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = module.split(".") if is_package else module.split(".")[:-1]
                if node.level > 1:
                    base = base[: -(node.level - 1)]
                target = ".".join([*base, node.module]) if node.module else ".".join(base)
            else:
                target = node.module or ""
            if not target:
                continue
            add_with_prefixes(target)
            for alias in node.names:
                if alias.name != "*":
                    names.add(f"{target}.{alias.name}")
    return names


def _iter_source_files() -> Iterator[pathlib.Path]:
    """Non-test Python files under the source roots (package inits included)."""
    for root in SOURCE_ROOTS:
        base = BACKEND_ROOT / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            if path.name.startswith("test_") or path.name == "conftest.py":
                yield from ()
                continue
            yield path


def _module_dependencies() -> dict[str, set[str]]:
    """Dotted module name -> set of dotted names it binds via imports."""
    deps: dict[str, set[str]] = {}
    for path in _iter_source_files():
        module = _module_name_for(path)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:  # a blind detector is worse than a red test
            raise AssertionError(f"cannot parse {path}: {exc}") from exc
        referenced = _referenced_names(tree, module, path.name == "__init__.py")
        referenced.discard(module)
        deps.setdefault(module, set()).update(referenced)
    return deps


def reachable_modules() -> set[str]:
    """Transitive closure of the import graph from the composition roots."""
    deps = _module_dependencies()
    reachable: set[str] = set()
    stack = [name for name in ROOT_MODULES if name in deps]
    # scripts/** and migrations/** files are themselves entry points run by an
    # operator or alembic — treat every module there as a root.
    stack += [name for name in deps if name.startswith("scripts") or name.startswith("migrations")]
    while stack:
        name = stack.pop()
        if name in reachable:
            continue
        reachable.add(name)
        stack.extend(deps.get(name, ()))
    return reachable


def _candidate_module_files() -> list[pathlib.Path]:
    """Every non-empty module member file (package ``__init__.py`` excluded)."""
    files: list[pathlib.Path] = []
    for path in sorted(MODULES_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        if path.name == "__init__.py":
            # A package init runs whenever the package is imported; flagging an
            # (often docstring-only) init as dead would be noise, not signal.
            continue
        files.append(path)
    return files


def dead_module_files() -> list[str]:
    """Dotted names of unreachable module member files not on the allow-list."""
    reachable = reachable_modules()
    dead: list[str] = []
    for path in _candidate_module_files():
        module = _module_name_for(path)
        if module in KNOWN_DEAD_MODULES:
            continue
        if module not in reachable:
            dead.append(module)
    return dead


def test_every_module_file_is_reachable_or_recorded() -> None:
    """A module file imported by nothing the platform runs is silent dead code.

    This is the guard the core detector missed: a module orphaned from every
    router, worker and script passes its own unit tests forever while shipping
    unused. Fix by wiring a real caller (preferred — routers, workers and
    permission-checked routes already exist for most of these) or, only when
    deletion would lose a spec'd feature that is not yet scheduled, record it
    in ``KNOWN_DEAD_MODULES`` with the reason.
    """
    dead = dead_module_files()
    assert not dead, (
        "unreachable app/modules file(s) with no caller outside their tests:\n  "
        + "\n  ".join(dead)
        + "\nEach is imported (directly or transitively) by nothing in the "
        "composition roots. Wire it behind a live route/worker, or add it to "
        "KNOWN_DEAD_MODULES with the reason if it is a known feature awaiting "
        "its caller."
    )


@pytest.mark.parametrize("module", sorted(KNOWN_DEAD_MODULES))
def test_known_dead_module_files_have_no_reachable_importer(module: str) -> None:
    """The allow-list must be honest: these are still, in fact, dead.

    If this fails because someone wired the module, that is the guard working —
    delete the entry so the positive test takes over and keeps it wired.
    """
    assert module not in reachable_modules(), (
        f"{module} is recorded as dead but is now reachable. Remove it from "
        f"KNOWN_DEAD_MODULES so test_every_module_file_is_reachable_or_recorded "
        f"keeps it wired."
    )


def test_detector_distinguishes_wired_from_dead() -> None:
    """Proof the detector discriminates, so neither half can pass vacuously.

    A router is the clearest wired case (``main`` imports every one); a member
    of a wholly-unimported feature is the clearest dead case. Both directions
    are pinned here plus an impossible name, so the wired/dead split above is
    known to be a real measurement rather than an always-true or always-false
    predicate.
    """
    reachable = reachable_modules()
    assert "app.modules.identity.router" in reachable, (
        "detector found no path to a router main.py wires — the closure is broken"
    )
    assert "app.modules.identity.deps" in reachable, (
        "detector found no path to a service-layer dependency of a live router"
    )
    # A file that only its own tests import cannot be reached from a root. The
    # example is taken FROM the allow-list rather than hard-coded: this assertion
    # used to name ``notifications.digest``, and when the digest route was wired
    # the detector was right and the example was stale — the guard failed on a
    # module that had stopped being dead. Reading the list keeps the negative case
    # honest without pinning a module that may legitimately get its caller.
    dead_example = next(iter(sorted(KNOWN_DEAD_MODULES)), None)
    assert dead_example is not None, "the allow-list is empty: nothing pins the dead half"
    assert dead_example not in reachable, (
        f"detector reached {dead_example}, recorded as dead — the transitive "
        "closure is over-permissive"
    )
    assert "app.modules.not_a_real_module" not in reachable, (
        "detector matches a module that does not exist"
    )


def test_every_dead_voice_module_says_which_of_the_three_situations_it_is_in():
    """The list used to carry ONE reason for nineteen modules, and it was false: it said the
    merchant assistant was not yet wired to a route. It was wired. A list that explains itself
    wrongly is worse than a bare list, because the next reader stops checking. So each entry names
    a situation from a closed set, and a new entry cannot invent a fourth story."""
    from tests.test_no_dead_modules import (  # noqa: PLC0415 - the module under test
        _VOICE_MERCHANT_ONLY_WHY,
        _VOICE_SUPERSEDED_WHY,
        KNOWN_DEAD_MODULES,
    )

    known = {_VOICE_MERCHANT_ONLY_WHY, _VOICE_SUPERSEDED_WHY}
    voice_entries = {
        name: reason
        for name, reason in KNOWN_DEAD_MODULES.items()
        if name.startswith("app.modules.voice.")
    }
    assert voice_entries, "the voice entries are the reason this guard exists"
    for name, reason in voice_entries.items():
        assert reason in known, f"{name} carries a reason outside the closed set: {reason!r}"

    # The superseded one is a money decision, not a taste one: the live runtime caps a call at
    # MAX_CALL_DURATION and reserves against the database budget, so wiring this in-memory copy
    # would give the shop two budgets that disagree.
    from app.modules.voice.application import limits  # noqa: PLC0415 - evidence for the decision

    assert limits.MAX_CALL_DURATION.total_seconds() > 0
    assert "app.modules.voice.application.hardening" in voice_entries
    assert voice_entries["app.modules.voice.application.hardening"] == _VOICE_SUPERSEDED_WHY
