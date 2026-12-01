"""AUTOMATION schedules — the cron parser, re-exported from its core home.

The parser moved to ``app.core.cron`` when section 14's Scheduled reports needed
the same five-field, UTC, pure implementation: a cron parser is a capability
rather than a domain, and importing it from this module would have added an
analytics -> automation edge for a function that owns no tables and touches no
session.

This module stays because it is the name the engine, the worker and
``tests/test_automation_schedule.py`` already import. It re-exports rather than
re-implements, so there is exactly one parser and no chance of the two
disagreeing about when a schedule fires.
"""

from __future__ import annotations

from app.core.cron import (
    CronError,
    CronSpec,
    next_after,
    next_run_at,
    parse_cron,
)

__all__ = ["CronError", "CronSpec", "next_after", "next_run_at", "parse_cron"]
