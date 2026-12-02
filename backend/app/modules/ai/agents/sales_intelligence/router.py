"""The deterministic router: answer the questions whose shape is already known, in code.

Why this file exists, in the words of the platform guides it follows:

* OpenAI, Latency optimization (developers.openai.com/api/docs/guides/latency-optimization)
  lists seven levers and puts this one last on purpose: **«Don't default to an LLM. Use
  application code when you already know the answer… Each of these can remove a model call
  from the user's wait»**, with a worked example that collapses three sequential calls into
  two by routing the known case in code and reading in parallel.
* The same guide: **«Each sequential model or tool call adds another wait.»** On this
  assistant the first round is the model choosing which tool to call and with which
  arguments. Measured on production it cost 5–9.5s of a 12–17s reply, for questions whose
  shape («a metric, over a period») is decided by a handful of words.

So a question that names ONE metric and ONE period does not need a model round to decide
what to read: the router reads it here and hands the tool result to the model, which then
does the one thing only it can do — write the answer in the shop's voice.

**The router is deliberately shy.** Anything with a comparison, a breakdown, a named
product/customer, more than one metric, or a period it cannot express exactly returns
``None``, and the caller keeps the existing two-round path. A wrong route is worse than a
slow one: it would answer a different question than the owner asked.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

#: Metric names this router may choose. Every one of them is computed by `si_metric`, so a
#: route can never name something the tool would refuse.
METRICS: tuple[str, ...] = (
    "delivered_revenue",
    "orders_placed",
    "collected_revenue",
    "refund_amount",
)

#: Ordered keyword table. The first metric whose words appear wins, so the narrower readings
#: sit above the broad one: «كام أوردر» is a count, not revenue, even in a shop that says
#: «مبيعات» for money.
_METRIC_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "refund_amount",
        ("مرتجع", "مرتجعات", "المرتجعات", "استرجاع", "refund", "refunds", "returned"),
    ),
    (
        "collected_revenue",
        ("التحصيل", "محصل", "المحصل", "تحصيلات", "collected", "cash collected"),
    ),
    (
        "orders_placed",
        (
            "عدد الطلبات",
            "عدد الاوردرات",
            "عدد الأوردرات",
            "كام طلب",
            "كام أوردر",
            "كام اوردر",
            "الطلبات",
            "الأوردرات",
            "الاوردرات",
            "orders",
            "order count",
        ),
    ),
    (
        "delivered_revenue",
        (
            "مبيعات",
            "المبيعات",
            "بعت",
            "بعنا",
            "إيراد",
            "ايراد",
            "الإيراد",
            "الدخل",
            "sales",
            "revenue",
        ),
    ),
)

#: Shapes that need more than one read, or a read this router cannot name exactly. Any hit
#: sends the question down the normal path untouched.
_NEEDS_THE_MODEL: tuple[str, ...] = (
    # comparisons
    "قارن",
    "مقارنة",
    "مقارنه",
    "مقابل",
    "بالشهر",
    "بالفترة",
    "عن الشهر",
    "compare",
    "versus",
    "vs ",
    # breakdowns / splits
    "حسب",
    "لكل",
    "توزيع",
    "تقسيم",
    "تفصيل",
    "breakdown",
    "by ",
    "split",
    # named things the router cannot resolve
    "صنف",
    "منتج",
    "زبون",
    "عميل",
    "فاتورة",
    "أوردر رقم",
    "اوردر رقم",
    "مورد",
    "فرع",
    "مخزن",
    "product",
    "customer",
    "invoice",
    "supplier",
    "branch",
    # reasons and judgement
    "ليه",
    "لماذا",
    "السبب",
    "سبب",
    "أفضل",
    "احسن",
    "أحسن",
    "why",
    "best",
    "worst",
)

#: The shop's own season labels (SS26, FW26, SS25…). A season is an attribute of the PRODUCT:
#: sales lines carry none, so no ``days`` window can answer a season question and the metric
#: route has no way to honour the word. Measured live on c1f422d8: «مبيعات موسم SS26 كانت كام؟»
#: was routed to ``si_metric(value, sales, days=30)`` — the label silently dropped — and the
#: owner was told «مفيش أي مبيعات مسجلة في آخر 30 يوم» about a season the shelf read can name.
#: The router therefore refuses any season question and lets the ordinary path read the shelf.
_SEASON_LABEL = re.compile(r"(?<![a-z])(?:ss|fw|aw|pre[- ]?fall|resort)\s?\d{2}(?![0-9])")

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_WINDOW = re.compile(
    r"(?:اخر|آخر|أخر|خلال|فى|في|last|past)\s*(\d{1,3})\s*(?:يوم|أيام|ايام|day|days)"
)

#: Periods the router can name EXACTLY. Anything else (a named month, a quarter, a date
#: range) returns None: `days` is the only period the tool takes, and guessing it would
#: answer about a different period than the one asked about.
#: A metric window ends at midnight today (``capabilities._period_window``: ``end`` is the start
#: of today, because today is immature for delivered-based metrics). So NO ``days`` value means
#: "today": ``days=1`` is yesterday, and the router answering «كام أوردر النهاردة؟» with it told
#: the owner yesterday's number under today's name — measured live twice, «آخر يوم (أمس)».
_TODAY = ("النهاردة", "النهارده", "اليوم", "today")
#: «امبارح» is a single past day, and ``days`` counts back from today, so no count expresses it
#: (2 includes today). Left to the default it silently became a 30-day answer to a yesterday
#: question, so the router refuses it and the ordinary path states its assumption instead.
_YESTERDAY = ("امبارح", "إمبارح", "امبارحه", "أمس", "امس", "yesterday")
_THIS_MONTH = ("الشهر ده", "الشهر دا", "هذا الشهر", "الشهر الحالي", "this month")
_THIS_WEEK = ("الأسبوع ده", "الاسبوع ده", "هذا الأسبوع", "this week")


def _normalise(question: str) -> str:
    """Lowercase, unify Arabic letter forms and digits, and squeeze whitespace.

    The same question arrives written several ways («أكبر» / «اكبر», Arabic-Indic digits, a
    stray tatweel), and a keyword table that only matches one spelling is a table that
    silently declines half its traffic.
    """
    text = unicodedata.normalize("NFKC", question or "").translate(_ARABIC_DIGITS).lower()
    for form in ("\u0640",):  # tatweel
        text = text.replace(form, "")
    text = re.sub(r"[أإآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", text).strip()


# The tables above are written the way a person writes («أفضل», «مقارنة»); the question is
# normalised before it is matched («افضل», «مقارنه»), so the tables are normalised the same
# way ONCE here. Matching raw table words against a normalised question is how a guard word
# silently stops guarding.
_METRIC_WORDS_N: tuple[tuple[str, tuple[str, ...]], ...] = tuple(
    (metric, tuple(_normalise(word) for word in words)) for metric, words in _METRIC_WORDS
)
_NEEDS_THE_MODEL_N: tuple[str, ...] = tuple(_normalise(word) for word in _NEEDS_THE_MODEL)


def _metric(text: str) -> str | None:
    """The single metric the question names, or None when it names none or several."""
    hits: list[str] = []
    for metric, words in _METRIC_WORDS_N:
        if any(word in text for word in words):
            hits.append(metric)
    return hits[0] if len(hits) == 1 else None


def _days(text: str, today: date, default_days: int) -> int | None:
    """The period as a day count, or None when the question names a period days cannot hold."""
    found = _WINDOW.search(text)
    if found:
        return max(1, min(int(found.group(1)), 90))
    if any(_normalise(word) in text for word in _TODAY):
        # Today is not expressible: the window ends at midnight, so every count stops at
        # yesterday. Refuse and let the ordinary path answer with its window stated.
        return None
    if any(_normalise(word) in text for word in _YESTERDAY):
        return None
    if any(_normalise(word) in text for word in _THIS_MONTH):
        # Days completed so far this month: on the 15th that is 14 (1..14), because today is not
        # in any metric window. On the 1st there is no completed day at all.
        completed = (today - today.replace(day=1)).days
        return completed or None
    if any(_normalise(word) in text for word in _THIS_WEEK):
        # Same rule: the completed days of this week, never today.
        return today.isoweekday() - 1 or None
    # A named month, a quarter, a year, or an explicit range: days cannot express it.
    if re.search(
        r"\b(19|20)\d{2}\b"
        r"|\d{1,2}/\d{1,2}"
        r"|يناير|فبراير|مارس|ابريل|مايو|يونيو|يوليو|اغسطس|سبتمبر|اكتوبر|نوفمبر|ديسمبر",
        text,
    ):
        return None
    return default_days


def route(question: str, *, today: date, default_days: int = 30) -> list[dict] | None:
    """The tool calls this question can be answered with, decided without a model.

    Returns a list shaped like the model's own tool calls (``name`` + ``arguments``), or
    ``None`` meaning «this question needs the model to decide what to read».
    """
    text = _normalise(question)
    if not text:
        return None
    if any(word in text for word in _NEEDS_THE_MODEL_N):
        return None
    if _SEASON_LABEL.search(text) or "موسم" in text or "season" in text:
        return None
    metric = _metric(text)
    if metric is None:
        return None
    days = _days(text, today, default_days)
    if days is None:
        return None
    return [
        {
            "name": "si_metric",
            "arguments": {"mode": "value", "metric_name": metric, "days": days},
        }
    ]
