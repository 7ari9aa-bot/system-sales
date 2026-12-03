"""The daily report names its own parameter instead of answering a bare 422.

It takes exactly one business day, so `business_date` is the parameter — but a caller that follows
the ranged reports and sends `start`/`end` (or forgets the date entirely) used to get a FastAPI 422
that named neither. The screen had no way to tell the owner what to do.
"""

from __future__ import annotations

import pytest

import app.main  # noqa: F401  (registers every model before the mapper is configured)
from app.modules.errors import ValidationError
from app.modules.pos.router import daily_report


class _Ctx:
    """Only the shape the route touches before it validates: it must not reach the service."""

    session = None
    tenant_id = None


@pytest.mark.parametrize(
    "kwargs",
    [{"start": "2026-12-01", "end": "2026-12-03"}, {"start": "2026-12-01"}, {"end": "2026-12-03"}],
)
async def test_start_and_end_are_refused_by_name(kwargs) -> None:
    with pytest.raises(ValidationError) as err:
        await daily_report(ctx=_Ctx(), **kwargs)
    message = str(err.value)
    assert "business_date" in message
    assert "start" in message and "end" in message


async def test_a_missing_date_says_which_parameter_to_send() -> None:
    # The sentence is Arabic in the API itself (the shop reads it), so the guard checks that it
    # names the parameter and its format instead of pinning an English phrase.
    with pytest.raises(ValidationError) as err:
        await daily_report(ctx=_Ctx())
    message = str(err.value)
    assert "business_date" in message
    assert "YYYY-MM-DD" in message
    assert "مطلوب" in message


async def test_a_bad_date_says_the_format() -> None:
    with pytest.raises(ValidationError) as err:
        await daily_report(ctx=_Ctx(), business_date="03/12/2026")
    assert "YYYY-MM-DD" in str(err.value)
