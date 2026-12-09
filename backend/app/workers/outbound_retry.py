"""Which refused sends may be tried again on their own, and when.

A send ends in one of three ways (see ``message_worker``): SENT, FAILED (the provider answered and
refused) or UNKNOWN (no answer, so the message may have arrived). Only the middle one is ever
retried here, and only when Meta's own error code says the refusal is temporary:

* UNKNOWN is never retried. The request may have reached the customer, so a second send could
  deliver the same message twice. That rule is older than this module and is not touched.
* A refusal whose code is not in ``TRANSIENT_GRAPH_CODES`` is treated as final, exactly as before.
  The table is deliberately short and only holds codes Meta documents as temporary: guessing from
  free text would retry refusals that can never succeed (a closed 24-hour window, a dead token)
  and could resend a message that did arrive.
* The 24-hour window and the channel policy are checked again on every attempt by
  ``_deliver_one``, so a retry that waited past the window fails instead of being sent.
"""

from __future__ import annotations

import random
import re

# Meta Graph API error reference. Rate limits and "try again later" only; nothing about
# permissions, tokens, recipients or content.
TRANSIENT_GRAPH_CODES: frozenset[int] = frozenset(
    {
        1,  # unknown error, "please retry your request later"
        2,  # service temporarily unavailable
        4,  # application request limit reached
        17,  # user request limit reached
        32,  # page request limit reached
        613,  # calls to this API have exceeded the rate limit
        80007,  # rate limit (WhatsApp Business management)
        130429,  # WhatsApp Cloud API throughput reached
        131016,  # WhatsApp service temporarily unavailable
        131056,  # WhatsApp pair rate limit (too many messages to one number)
    }
)

#: Meta's own "try again" flag on the error object. It outranks our table:
#: a code we have never seen that Meta calls transient is transient.
_IS_TRANSIENT = re.compile(r"""['"]is_transient['"]\s*:\s*(?:true|True)""")

#: Our circuit breaker refused BEFORE the provider was called. The message
#: was never attempted, so it must defer like a rate limit — classifying it
#: as a definitive refusal failed messages for good during a provider outage
#: the breaker exists to ride out.
_CIRCUIT_OPEN = re.compile(r"circuit '[^']+' is open")

# Seconds to wait before attempt 2, 3 and 4. After the last one the message fails for good.
RETRY_DELAYS_SECONDS: tuple[int, ...] = (60, 300, 1800)

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)
_CODE = re.compile(r"""['"]code['"]\s*:\s*(\d+)""")
_HASH_CODE = re.compile(r"\(#(\d+)\)")


def graph_error_code(error_text: str | None) -> int | None:
    """The Graph error ``code`` quoted in a provider error message, if there is exactly one.

    Adapters raise ``... HTTP 429 - {"error": {"code": 130429, ...}}``. Only a numeric ``code``
    key inside that quoted body counts; prose that merely mentions a number does not.
    """
    if not error_text:
        return None
    found: set[int] = set()
    for blob in _JSON_OBJECT.findall(error_text):
        found.update(int(m) for m in _CODE.findall(blob))
    found.update(int(m) for m in _HASH_CODE.findall(error_text))
    return found.pop() if len(found) == 1 else None


def is_transient_refusal(error_text: str | None) -> bool:
    """True only when the refusal says to try again later.

    Three signals, in order: our breaker never let the call out (not an
    attempt at all), Meta flagged the error ``is_transient``, or the code
    is in the documented-temporary table. A definitive refusal (dead token,
    closed window, restriction) matches none of them and stays final.
    """
    if not error_text:
        return False
    if _CIRCUIT_OPEN.search(error_text) or _IS_TRANSIENT.search(error_text):
        return True
    code = graph_error_code(error_text)
    return code is not None and code in TRANSIENT_GRAPH_CODES


def next_retry_delay(failed_attempts: int, *, rng: random.Random | None = None) -> int | None:
    """Seconds to wait after ``failed_attempts`` refusals, or None once the budget is spent.

    Equal jitter (half fixed, half random — the Stripe/Svix shape): a rate
    limit refuses a whole batch at once, and fixed 60/300/1800 delays would
    send that batch back in the same second to be refused again together.
    The fixed half keeps a pair-rate-limit refusal from retrying instantly.
    """
    if failed_attempts < 1 or failed_attempts > len(RETRY_DELAYS_SECONDS):
        return None
    cap = RETRY_DELAYS_SECONDS[failed_attempts - 1]
    return cap // 2 + (rng or random).randint(0, cap - cap // 2)
