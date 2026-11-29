"""Where sector applications declare what they own.

The platform must never import an application, so it cannot hold a list of
sector names either: the day it does, adding a sector means editing platform
code. This registry is the neutral seam. An application registers its claims at
startup; platform code asks the registry and learns only "someone owns this",
never who that someone's business rules are.

Claims are namespaced by kind so one table answers every ownership question the
architecture asks: settings domains, permission namespaces, route prefixes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

SETTINGS_DOMAIN = "settings_domain"
PERMISSION_NAMESPACE = "permission_namespace"
ROUTE_PREFIX = "route_prefix"

KINDS = frozenset({SETTINGS_DOMAIN, PERMISSION_NAMESPACE, ROUTE_PREFIX})


@dataclass(frozen=True, slots=True)
class Claim:
    """One name, owned by one application."""

    kind: str
    name: str
    application: str


_CLAIMS: dict[tuple[str, str], Claim] = {}

#: How an application says whether a held-code set satisfies one of its codes.
#:
#: A sector may carry a bridge from the platform-era codes to its own (apparel does, while roles
#: are still platform-era). The platform must not know that rule, so the application registers the
#: answer and the shell asks the registry instead of comparing strings.
_SATISFIES: dict[str, Callable[[str, frozenset[str]], bool]] = {}


def register(
    application: str,
    *,
    settings_domains: tuple[str, ...] = (),
    permission_namespaces: tuple[str, ...] = (),
    route_prefixes: tuple[str, ...] = (),
    satisfies: Callable[[str, frozenset[str]], bool] | None = None,
) -> None:
    """Record what ``application`` owns.

    A name claimed twice is an error, not a merge: two applications answering to
    the same settings domain or permission namespace is how an access check ends
    up with two owners and no answer.
    """
    if not application:
        raise ValueError("an application must have a key")
    if satisfies is not None:
        _SATISFIES[application] = satisfies

    for kind, names in (
        (SETTINGS_DOMAIN, settings_domains),
        (PERMISSION_NAMESPACE, permission_namespaces),
        (ROUTE_PREFIX, route_prefixes),
    ):
        for name in names:
            if not name:
                raise ValueError(f"{application}: empty {kind} name")
            existing = _CLAIMS.get((kind, name))
            if existing is not None and existing.application != application:
                raise ValueError(
                    f"{kind} {name!r} is already claimed by {existing.application!r}, "
                    f"cannot also belong to {application!r}"
                )
            _CLAIMS[(kind, name)] = Claim(kind=kind, name=name, application=application)


_ENSURED = False


def ensure_registered() -> None:
    """Register the shipped applications once, whoever asks first.

    Registration runs at startup, but the registry is also read by guards that
    answer questions in tests, scripts and workers that never boot the web app.
    Answering "nobody owns this domain" because a startup hook did not run is a
    false refusal: it reads as an unanswered ownership question when the answer is
    written in the application's own manifest. So the first read seeds the registry,
    and startup stays idempotent (``register`` overwrites the same claims).
    """
    global _ENSURED
    if _ENSURED:
        return
    _ENSURED = True
    from app.applications.registry import register_all

    register_all()


def owner(kind: str, name: str) -> str | None:
    """The application owning ``name``, or ``None`` when nobody claimed it."""
    ensure_registered()
    claim = _CLAIMS.get((kind, name))
    return claim.application if claim else None


def claims(kind: str) -> dict[str, str]:
    """Every claimed name of ``kind`` mapped to its application."""
    ensure_registered()
    if kind not in KINDS:
        raise ValueError(f"unknown claim kind: {kind!r}")
    return {
        name: claim.application
        for (claim_kind, name), claim in _CLAIMS.items()
        if claim_kind == kind
    }


def satisfies(application: str, code: str, held_codes: frozenset[str] | set[str]) -> bool:
    """Does this caller hold ``code`` in ``application``?

    With no registered rule the answer is plain membership: an application that has not taught the
    platform a bridge is judged by the codes it declares. Unknown is never "yes".
    """
    resolver = _SATISFIES.get(application)
    if resolver is None:
        return code in held_codes
    return resolver(code, frozenset(held_codes))


def applications() -> tuple[str, ...]:
    return tuple(sorted({claim.application for claim in _CLAIMS.values()}))


def clear() -> None:
    """Drop every claim. Tests only: production registers once, at startup."""
    _CLAIMS.clear()
