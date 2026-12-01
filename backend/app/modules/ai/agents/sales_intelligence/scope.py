"""The analysis scope a chat thread carries, and the one way a tool reads it.

A merchant with more than one branch could not get a scoped answer: the thread's ``context``
column was stored and never read, so every tool answered for the whole shop and nothing said
which branch a number was about. This module turns that column into a VALIDATED scope and is the
single place a tool asks for it.

The wire shape is the one ``ai_chat_threads.context`` already documents, so no column, migration
or request field is added:

    {"period": "30d" | "2026-11-01..2026-11-30", "filters": {"branch": "<uuid>", ...}}

Every filter is checked before a statement runs: an unknown key, a malformed id or an impossible
period is refused with a message the model can relay, never quietly dropped. A scope that a read
cannot honour is refused by that read (see ``tools._SHOP_SCOPE_DIMENSIONS``), because silently
answering for the whole shop is the bug this module exists to close.

The scope travels to a tool in a context variable, the same way the asker's permissions do
(``sales_intelligence.permissions``): the shared runner does not hand a tool the thread, and it
must not be changed for one agent.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError

from app.core.errors import ValidationError

#: The longest window a scope may name. The tools' own ceilings are tighter; this only stops a
#: stored scope from being nonsense.
MAX_SCOPE_DAYS = 366

#: The channels an order can arrive on — the closed list in ``orders.channel``. A scope may name
#: one of these and nothing else, so "the webchat channel" can never become a free-text filter.
CHANNELS = (
    "whatsapp",
    "instagram",
    "messenger",
    "telegram",
    "webchat",
    "dashboard",
)

#: ``filters`` key -> the field it sets. Anything else in ``filters`` is refused by name.
_FILTER_FIELDS = {
    "branch": "branch_id",
    "warehouse": "warehouse_id",
    "register": "register_id",
    "employee": "employee_id",
    "channel": "channel",
    "compare": "compare_previous",
}

#: ``compare`` values that mean "also measure the window before this one".
_COMPARE_ON = ("previous", "true", "yes", "1")
_COMPARE_OFF = ("none", "", "false", "no", "0")


class AnalysisScope(BaseModel):
    """One validated scope: what the question is about, not just when.

    Empty (every field None, ``compare_previous`` False) means the whole shop, which is what every
    thread without a context means today.
    """

    model_config = ConfigDict(extra="forbid")

    # the window the merchant chose; None = the tool's own default
    period_days: int | None = Field(default=None, ge=1, le=MAX_SCOPE_DAYS)
    start: date | None = None
    end: date | None = None
    # what it is about — each one is an id in the shop's own tables
    branch_id: uuid.UUID | None = None  # locations.id
    warehouse_id: uuid.UUID | None = None  # warehouses.id
    register_id: uuid.UUID | None = None  # pos_registers.id
    employee_id: uuid.UUID | None = None  # users.id: the cashier or seller
    channel: str | None = None  # orders.channel
    # also measure the window immediately before this one, so a change can be stated
    compare_previous: bool = False

    @property
    def empty(self) -> bool:
        """True when nothing is scoped: the whole shop, the tool's own window."""
        return not any(
            (
                self.period_days,
                self.start,
                self.end,
                self.branch_id,
                self.warehouse_id,
                self.register_id,
                self.employee_id,
                self.channel,
                self.compare_previous,
            )
        )

    @property
    def custom_period(self) -> bool:
        return self.start is not None and self.end is not None

    def days(self, default: int) -> int:
        """The window length to measure: the scope's, else the tool's own default."""
        return int(self.period_days or default)

    def window(self, template, *, previous: bool = False):
        """This scope's window as an ``AnalysisPeriod``, from a resolved template period.

        ``template`` carries the shop's timezone and maturity policy (``_resolve_window``). A
        custom period is whole local days, so the last day the merchant named is included: the
        till runs to NOW but a period the owner typed ends at the end of its own day.
        """
        if not self.custom_period:
            if not previous:
                return template
            span = template.end - template.start
            return template.model_copy(
                update={"start": template.start - span, "end": template.start}
            )
        zone = _zone(template.timezone)
        start = datetime.combine(self.start, time.min, tzinfo=zone)
        end = datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=zone)
        if previous:
            span = end - start
            start, end = start - span, start
        return template.model_copy(
            update={"start": start, "end": end, "data_as_of": template.data_as_of}
        )

    def named(self) -> str:
        """How the answer says which branch/warehouse/channel it measured, in plain words."""
        parts = []
        if self.branch_id:
            parts.append("one branch")
        if self.warehouse_id:
            parts.append("one warehouse")
        if self.register_id:
            parts.append("one register")
        if self.employee_id:
            parts.append("one employee")
        if self.channel:
            parts.append(f"the {self.channel} channel")
        return ", ".join(parts) or "the whole shop"

    def as_context(self, existing: dict | None = None) -> dict:
        """The thread's ``context`` column with this scope written into it, nothing else lost."""
        filters = {
            key: str(value)
            for key, value in (
                ("branch", self.branch_id),
                ("warehouse", self.warehouse_id),
                ("register", self.register_id),
                ("employee", self.employee_id),
                ("channel", self.channel),
            )
            if value
        }
        if self.compare_previous:
            filters["compare"] = "previous"
        period = None
        if self.custom_period:
            period = f"{self.start.isoformat()}..{self.end.isoformat()}"
        elif self.period_days:
            period = f"{self.period_days}d"
        return {**(existing or {}), "period": period, "filters": filters}


def _zone(name: str):
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(str(name))
    except Exception:  # noqa: BLE001 — an unknown zone is the shop's setting, not the scope's
        return ZoneInfo("UTC")


def _uuid_or_refuse(value: object, key: str) -> uuid.UUID | None:
    """A filter id, or a refusal that names the filter and what it must be."""
    if value is None or value == "":
        return None
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"scope filter '{key}' must be an id (a UUID), not {value!r}") from exc


def _parse_period(period: object) -> tuple[int | None, date | None, date | None]:
    """``"30d"``, ``"2026-11-01..2026-11-30"`` or nothing, as (days, start, end).

    A period the merchant's UI wrote is data, so it is parsed and refused here rather than handed
    to a tool that would guess what it meant.
    """
    if period is None or period == "":
        return None, None, None
    text = str(period).strip().lower()
    if text in ("all", "none", "any"):
        return None, None, None
    if ".." in text:
        first, _, last = text.partition("..")
        try:
            start = date.fromisoformat(first.strip())
            end = date.fromisoformat(last.strip())
        except ValueError as exc:
            raise ValidationError(
                f"scope period {period!r} must be two dates as YYYY-MM-DD..YYYY-MM-DD"
            ) from exc
        return None, start, end
    if text.endswith("d"):
        text = text[:-1]
    try:
        days = int(text)
    except ValueError as exc:
        raise ValidationError(
            f"scope period {period!r} must be a number of days ('30d') or a date range "
            "('2026-11-01..2026-11-30')"
        ) from exc
    return days, None, None


def _parse_filters(filters: object) -> dict:
    """``filters`` as scope fields. An unknown key is refused BY NAME, never dropped."""
    if filters is None or filters == {}:
        return {}
    if not isinstance(filters, dict):
        raise ValidationError("scope filters must be an object of names to values")
    unknown = [str(k) for k in filters if k not in _FILTER_FIELDS]
    if unknown:
        raise ValidationError(
            f"scope filters {', '.join(sorted(unknown))} are not supported. Supported: "
            + ", ".join(sorted(_FILTER_FIELDS))
        )
    fields: dict = {}
    for key, value in filters.items():
        field = _FILTER_FIELDS[key]
        if field == "compare_previous":
            lowered = str(value).strip().lower()
            if lowered not in _COMPARE_ON and lowered not in _COMPARE_OFF:
                raise ValidationError(
                    f"scope filter 'compare' must be 'previous' or 'none', not {value!r}"
                )
            fields[field] = lowered in _COMPARE_ON
        elif field == "channel":
            lowered = str(value).strip().lower()
            if lowered and lowered not in CHANNELS:
                raise ValidationError(
                    f"scope filter 'channel' must be one of: {', '.join(CHANNELS)} (got {value!r})"
                )
            fields[field] = lowered or None
        else:
            fields[field] = _uuid_or_refuse(value, key)
    return fields


def _checked(scope: AnalysisScope) -> AnalysisScope:
    """The rules a single field cannot state: a period is either days or two dates, and a date
    range has to be possible."""
    if scope.start is not None or scope.end is not None:
        if scope.start is None or scope.end is None:
            raise ValidationError(
                "scope period needs both a start and an end date (YYYY-MM-DD..YYYY-MM-DD)"
            )
        if scope.start > scope.end:
            raise ValidationError(
                f"scope period starts after it ends ({scope.start}..{scope.end})"
            )
        span = (scope.end - scope.start).days + 1
        if span > MAX_SCOPE_DAYS:
            raise ValidationError(
                f"scope period covers {span} days; the most it can cover is {MAX_SCOPE_DAYS}"
            )
        if scope.period_days is not None:
            raise ValidationError(
                "scope period is either a number of days or a date range, not both"
            )
    return scope


def from_thread_context(context: dict | None) -> AnalysisScope:
    """The validated scope a stored thread context describes. Empty means the whole shop.

    Raises ``ValidationError`` (a 422 the UI shows) rather than answering for the wrong branch: a
    scope that cannot be read is never replaced by "no scope".
    """
    if not context:
        return AnalysisScope()
    if not isinstance(context, dict):
        raise ValidationError("thread context must be an object")
    period_days, start, end = _parse_period(context.get("period"))
    fields = {"period_days": period_days, "start": start, "end": end}
    fields.update(_parse_filters(context.get("filters")))
    try:
        return _checked(AnalysisScope(**fields))
    except PydanticValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ())) or "scope"
        raise ValidationError(f"scope {where}: {first.get('msg', 'is not valid')}") from exc


def from_mapping(scope: dict | None) -> AnalysisScope:
    """A scope as ``AnalysisScope`` fields (a tool result, a test, a stored payload)."""
    if not scope:
        return AnalysisScope()
    try:
        return _checked(AnalysisScope.model_validate(scope))
    except PydanticValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ())) or "scope"
        raise ValidationError(f"scope {where}: {first.get('msg', 'is not valid')}") from exc


_SCOPE: ContextVar[AnalysisScope | None] = ContextVar("si_analysis_scope", default=None)


@contextmanager
def analysing_with(scope: AnalysisScope | None) -> Iterator[None]:
    """Within this block, a tool that honours a scope sees ``scope`` as the thread's.

    Set around ONE analysis run, exactly as ``permissions.asking_with`` sets the asker: a run that
    never set it reads an empty scope, which is the whole shop — never another thread's branch.
    """
    token = _SCOPE.set(scope if scope is not None else AnalysisScope())
    try:
        yield
    finally:
        _SCOPE.reset(token)


def current() -> AnalysisScope:
    """The scope of the run in progress; the whole shop when none was set."""
    return _SCOPE.get() or AnalysisScope()
