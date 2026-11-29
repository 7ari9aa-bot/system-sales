"""The sectors the platform sells to, and which of them can be signed up for.

A signup picks one of these, and the choice is what the account opens on: the
application, its dashboard, its settings and the features its plan includes. The list
lives in `core` rather than in the applications package because two layers have to agree
on it and must not import each other: identity validates the choice at the write boundary,
billing turns it into the inclusions a plan carries, and the applications package owns the
keys those inclusions point at. `core` is the one place all three may read.

`status` is the honest answer to "can a customer start on this today": `live` means the
application exists and its routers are gated on it; `soon` means the page exists but the
signup is refused with a reason instead of opening an empty store. A sector moves to
`live` when its application is installed and its inclusion keys exist - not before.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SectorApplication:
    key: str
    status: str  # "live" | "soon"
    #: What the permanent free plan turns on for this sector.
    free: tuple[str, ...] = ()
    #: What the trial adds on top of `free` and takes back when it ends.
    trial: tuple[str, ...] = ()

    @property
    def is_open(self) -> bool:
        return self.status == "live"


SECTOR_APPLICATIONS: dict[str, SectorApplication] = {
    # A clothing shop cannot sell without the shop itself and its customers.
    "apparel": SectorApplication(
        key="apparel",
        status="live",
        free=("apparel", "apparel.customers"),
        trial=("apparel.purchasing", "apparel.warehouse", "apparel.inventory_advanced"),
    ),
    "restaurants": SectorApplication(key="restaurants", status="soon"),
    "pharmacies": SectorApplication(key="pharmacies", status="soon"),
}

#: The sector a signup lands on when it does not name one. Every account that predates
#: the choice is an apparel store, so this is not a guess, it is the history.
DEFAULT_SECTOR = "apparel"


def sector_for(key: str | None) -> SectorApplication:
    """The sector for `key`, or the default when nothing was asked for.

    An unknown key is a client mistake, not a silent default: callers that validate
    input ask `SECTOR_APPLICATIONS` first. This helper is for the read paths that must
    always answer with a usable application.
    """
    return SECTOR_APPLICATIONS.get(key or "", SECTOR_APPLICATIONS[DEFAULT_SECTOR])
