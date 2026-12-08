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
    # a stock ask is a second subject the metric read cannot answer:
    # «مخزون القميص كام ومبيعات النهاردة كام؟» routed to sales alone drops it
    "مخزون",
    "المخزون",
    "فاضل",
    "متبقي",
    "stock",
    "inventory",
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

#: «كام فاتورة» is a COUNT, and `si_metric` reports it as ``orders_placed``. «فاتورة» sits on the
#: needs-the-model list because a NAMED invoice («فاتورة رقم ٥») is a record, not a count — so the
#: count phrase is read here and cut out before that guard runs. Measured on fihrist.world:
#: «مبيعات آخر 3 أيام كام فاتورة وبكام؟» paid a whole decision round (3.7 s, 150 tokens) only to
#: call si_metric anyway, and the answer turn then cost another 5.6 s.
_COUNT_ASK = re.compile(
    r"(?:كام|كم|عدد|how\s*many)\s*(?:ال)?(?:فاتوره|فواتير|اوردر|اوردرات|orders?|invoices?)"
)

#: «أكتر صنف اتباع» is one read: ``si_shop view=products`` is the same report the owner's
#: «أفضل المنتجات» screen shows, so the answer and the screen cannot disagree. It is decided here
#: because «صنف» is on the needs-the-model list, and that round cost 2.75 s before the read even
#: started (measured on fihrist.world: 10.03 s total against 6.47 s for a one-round question).
_BEST_SELLER_WORDS: tuple[str, ...] = (
    "اكتر صنف",
    "اكثر صنف",
    "اكتر منتج",
    "اكثر منتج",
    "اكتر مبيعا",
    "الاكثر مبيعا",
    "افضل صنف",
    "افضل منتج",
    "افضل منتجات",
    "افضل المنتجات",
    "اكتر الاصناف",
    "اكثر الاصناف",
    "اكتر المنتجات",
    "اكثر المنتجات",
    "بيتباع اكتر",
    "بيبيع اكتر",
    "top product",
    "top seller",
    "best sell",
)
#: Shapes that need more than one read: a comparison, a breakdown, a reason, or a season label
#: (the label lives on the product, and the router would have to resolve it before the read).
_BEST_SELLER_NEEDS_THE_MODEL: tuple[str, ...] = (
    "قارن",
    "مقارن",
    "حسب",
    "لكل",
    "توزيع",
    "تقسيم",
    "تفصيل",
    "compare",
    "breakdown",
    "split",
    "by ",
    # a stock question is not a sales question
    "مخزون",
    "stock",
)

#: Periods the router can name EXACTLY. Anything else (a named month, a quarter, a date
#: range) returns None: `days` is the only period the tool takes, and guessing it would
#: answer about a different period than the one asked about.
#: A metric window is ``days`` SHOP DAYS ending at the question's own moment, today included
#: (``capabilities._period_window``), so ``days=1`` is exactly «today»: from the shop's midnight
#: to now. It used to end at today's midnight, which is why this tuple refused to answer at all —
#: the router answering «كام أوردر النهاردة؟» would have reported yesterday under today's name.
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


#: The words that name a CUSTOMER DEBT, and the words that say the question is about customers
#: rather than suppliers. Both are needed: «مديونية الموردين» is a supplier balance and belongs to
#: a different ledger, and «أرصدة» alone says nothing about whose.
_DEBT_WORDS: tuple[str, ...] = (
    "مديون",
    "ديون",
    "مستحقات",
    "عليه فلوس",
    "عليهم فلوس",
    "owes",
    "owed",
    "receivable",
    "debt",
)
_CUSTOMER_WORDS: tuple[str, ...] = ("عميل", "عملاء", "عملا", "زبون", "زباين", "customer")
_SUPPLIER_WORDS: tuple[str, ...] = ("مورد", "موردين", "supplier", "vendor")

#: Shapes that need more than the receivables read: a period (the balance is as-of-now, not a
#: window), a comparison, a breakdown, or a reason. Any hit keeps the ordinary path.
_DEBT_NEEDS_THE_MODEL: tuple[str, ...] = (
    "قارن",
    "مقارن",
    "حسب",
    "لكل",
    "توزيع",
    "تقسيم",
    "compare",
    "versus",
    "breakdown",
    "by ",
    "split",
    # a branch is a different cut of the same fact, and the receivables read is tenant-wide:
    # routing «مديونية العملاء في فرع…» to it would answer about the whole shop while the
    # question named one branch.
    "فرع",
    "branch",
    "مخزن",
)
#: Reason words are matched as STANDALONE words, not as substrings. «ليه» is a substring of
#: «عليه», so a substring check reads «وكام عليه» as «why» and hands a debt question back to the
#: model — measured: it made the route decline its own target question.
_REASON_WORDS: tuple[str, ...] = ("ليه", "لماذا", "السبب", "سبب", "why")
_ARABIC = "\u0621-\u064a"


def _standalone(text: str, word: str) -> bool:
    """The word on its own, not glued inside another one («ليه» inside «عليه» is not «why»)."""
    return re.search(rf"(?<![{_ARABIC}]){re.escape(word)}(?![{_ARABIC}])", text) is not None


_DEBT_WORDS_N = tuple(_normalise(word) for word in _DEBT_WORDS)
_CUSTOMER_WORDS_N = tuple(_normalise(word) for word in _CUSTOMER_WORDS)
_SUPPLIER_WORDS_N = tuple(_normalise(word) for word in _SUPPLIER_WORDS)
_DEBT_NEEDS_THE_MODEL_N = tuple(_normalise(word) for word in _DEBT_NEEDS_THE_MODEL)
_BEST_SELLER_WORDS_N: tuple[str, ...] = tuple(_normalise(word) for word in _BEST_SELLER_WORDS)
_BEST_SELLER_NEEDS_N: tuple[str, ...] = tuple(
    _normalise(word) for word in _BEST_SELLER_NEEDS_THE_MODEL
)
_PERIOD_WORDS_N = tuple(
    _normalise(word)
    for word in _TODAY + _YESTERDAY + _THIS_MONTH + _THIS_WEEK + ("فترة", "period", "شهر", "month")
)


#: «صافي بعد المرتجعات» is answered by the till's OWN read, not by the orders metric.
#: Measured live: «مبيعات آخر 3 أيام كام فاتورة وبكام صافي بعد المرتجعات» was routed to
#: ``si_metric`` (orders grand total + refunds), so the total it read was 17,508.49 — a different
#: source from the sales report the owner reads (16,211.93 gross / 15,432.07 after discount) — and
#: the net the till already computes was never in the result, so the answer said the system had no
#: ready net. The till view returns sales_total, returns_total, net_sales and the rate from the
#: same receipts, so one read answers all four figures the question names.
_NET_WORDS: tuple[str, ...] = ("صافي", "الصافي", "net")
_RETURN_WORDS: tuple[str, ...] = (
    "مرتجع",
    "مرتجعات",
    "المرتجعات",
    "استرجاع",
    "مرتجعا",
    "refund",
    "refunds",
    "returned",
    "returns",
)
_SALES_WORDS: tuple[str, ...] = ("مبيعات", "المبيعات", "بيع", "بعت", "sales", "revenue")
#: Shapes that need more than this one read: a comparison, a breakdown, a reason, a season label,
#: a named invoice, or a second subject (stock, expenses, customers).
_NET_NEEDS_THE_MODEL: tuple[str, ...] = (
    "قارن",
    "مقارن",
    "حسب",
    "لكل",
    "توزيع",
    "تقسيم",
    "تفصيل",
    "compare",
    "breakdown",
    "split",
    "by ",
    "مخزون",
    "stock",
    # «فاضل منه كام قطعة؟» is a stock ask with no «مخزون» in it. Routing the
    # compound question to the till read alone makes the answer round
    # tools=None, so the stock half can never be read (live 2026-12-08:
    # neither the 4 pieces nor the net 0 was answered).
    "فاضل",
    "متبقي",
    "الكمية",
    "كام قطعة",
    "inventory",
    "remaining",
    "left in stock",
    "مصروف",
    "expense",
    "عميل",
    "customer",
    "فاتورة رقم",
    "invoice number",
    "موسم",
    "season",
)
_NET_WORDS_N = tuple(_normalise(word) for word in _NET_WORDS)
_RETURN_WORDS_N = tuple(_normalise(word) for word in _RETURN_WORDS)
_SALES_WORDS_N = tuple(_normalise(word) for word in _SALES_WORDS)
_NET_NEEDS_N = tuple(_normalise(word) for word in _NET_NEEDS_THE_MODEL)


def _debt_route(text: str) -> list[dict] | None:
    """«مين أكتر عميل مديونية؟» is one read (``si_shop view=receivables``), decided in code.

    Measured live on production: the same question took 12.7 s because «عميل» is a word the router
    hands to the model, so the run paid a tool-selection round before it could read anything. The
    shape here is exact — a debt word, a customer word, no period, no comparison, no supplier — so
    the read runs before the first model call and the model's first turn is the answer turn.
    Everything else (a supplier balance, a windowed debt, a per-branch split, a named customer)
    returns None and keeps the two-round path: a wrong route answers a different question.
    """
    if not any(word in text for word in _DEBT_WORDS_N):
        return None
    if not any(word in text for word in _CUSTOMER_WORDS_N):
        return None
    if any(word in text for word in _SUPPLIER_WORDS_N):
        return None
    if any(word in text for word in _DEBT_NEEDS_THE_MODEL_N):
        return None
    if any(_standalone(text, _normalise(word)) for word in _REASON_WORDS):
        return None
    if _WINDOW.search(text) or any(word in text for word in _PERIOD_WORDS_N):
        return None
    if _metric(text) is not None:
        return None
    return [{"name": "si_shop", "arguments": {"view": "receivables", "limit": 5}}]


def _metrics(text: str) -> list[str]:
    """Every metric the question names, in table order, without repeats."""
    hits: list[str] = []
    for metric, words in _METRIC_WORDS_N:
        if metric not in hits and any(word in text for word in words):
            hits.append(metric)
    return hits


def _best_seller_route(text: str, *, today: date, default_days: int) -> list[dict] | None:
    """«أكتر صنف اتباع إيه؟» is one read (``si_shop view=products``), decided in code.

    The shape must be exact — a best-seller word, a period ``days`` can hold, and nothing that
    asks for a comparison, a split, a reason, a season or the stock — because a wrong route
    answers a different question than the owner asked. Everything else keeps the two-round path.
    """
    if not any(word in text for word in _BEST_SELLER_WORDS_N):
        return None
    if any(word in text for word in _BEST_SELLER_NEEDS_N):
        return None
    if _SEASON_LABEL.search(text) or "موسم" in text or "season" in text:
        return None
    if any(_standalone(text, _normalise(word)) for word in _REASON_WORDS):
        return None
    days = _days(text, today, default_days)
    if days is None:
        return None
    return [{"name": "si_shop", "arguments": {"view": "products", "days": days, "limit": 5}}]


def _metric(text: str) -> str | None:
    """The single metric the question names, or None when it names none or several."""
    hits = _metrics(text)
    return hits[0] if len(hits) == 1 else None


def _days(text: str, today: date, default_days: int) -> int | None:
    """The period as a day count, or None when the question names a period days cannot hold."""
    found = _WINDOW.search(text)
    if found:
        return max(1, min(int(found.group(1)), 90))
    if any(_normalise(word) in text for word in _TODAY):
        # A one-day window starts at the shop's midnight, so it IS today.
        return 1
    if any(_normalise(word) in text for word in _YESTERDAY):
        return None
    if any(_normalise(word) in text for word in _THIS_MONTH):
        # Days so far this month, today included: the 1st is one day, the 15th is fifteen.
        return today.day
    if any(_normalise(word) in text for word in _THIS_WEEK):
        # Days so far this week, today included (Monday is one day).
        return today.isoweekday()
    # A named month, a quarter, a year, or an explicit range: days cannot express it.
    if re.search(
        r"\b(19|20)\d{2}\b"
        r"|\d{1,2}/\d{1,2}"
        r"|يناير|فبراير|مارس|ابريل|مايو|يونيو|يوليو|اغسطس|سبتمبر|اكتوبر|نوفمبر|ديسمبر",
        text,
    ):
        return None
    return default_days


def _net_after_returns_route(text: str, *, today: date, default_days: int) -> list[dict] | None:
    """«صافي بعد المرتجعات» is one till read (``si_shop view=cashier``), decided in code.

    The shape is exact: a net word, a sales word (a returns word is optional: «صافي المبيعات»
    means sales minus returns), and a period the tool can name exactly. Everything else (a
    comparison, a breakdown, a reason, a season, a named invoice, a second subject) returns None
    and keeps the model path: a wrong route answers another question.
    """
    if not any(word in text for word in _NET_WORDS_N):
        return None
    # A returns word is not required: «صافي المبيعات» means sales minus returns in a shop, and the
    # till read carries both figures, so the net is answered either way.
    if not any(word in text for word in _SALES_WORDS_N):
        return None
    if any(word in text for word in _NET_NEEDS_N):
        return None
    days = _days(text, today, default_days)
    if days is None:
        return None
    return [{"name": "si_shop", "arguments": {"view": "cashier", "days": days}}]


_CHANNEL_WORDS: tuple[str, ...] = (
    "واتساب",
    "whatsapp",
    "ماسنجر",
    "messenger",
    "انستجرام",
    "إنستجرام",
    "instagram",
    "فيسبوك",
    "facebook",
    "تيليجرام",
    "telegram",
    "ويب شات",
    "webchat",
    "القناة",
    "القنوات",
)
_CHANNEL_TROUBLE: tuple[str, ...] = (
    "مش شغال",
    "مش بيشتغل",
    "مش شغاله",
    "مش بتوصل",
    "مش بتوصلي",
    "مش بيرد",
    "مفيش رد",
    "انقطع",
    "مربوط",
    "متصل",
    "حالة الربط",
    "not working",
    "not connected",
    "disconnected",
)
_CHANNEL_WORDS_N = tuple(_normalise(w) for w in _CHANNEL_WORDS)
_CHANNEL_TROUBLE_N = tuple(_normalise(w) for w in _CHANNEL_TROUBLE)


def _channel_state_route(text: str) -> list[dict] | None:
    """«ليه واتساب مش شغال؟» is one live-state read, decided in code.

    Troubleshooting from the manual alone listed generic causes to an owner
    whose WhatsApp was simply never connected (live 2026-12-08). The shape
    is exact — a channel named, trouble or connection state asked — so the
    integrations state is read before the first model call and the answer
    leads with what is actually true. A pure how-to («ازاي أربط واتساب؟»)
    carries no trouble word and keeps the knowledge path.
    """
    if not any(word in text for word in _CHANNEL_WORDS_N):
        return None
    if not any(word in text for word in _CHANNEL_TROUBLE_N):
        return None
    return [{"name": "si_shop", "arguments": {"view": "channels"}}]


# ── Live 2026-12-08 shapes that must not depend on a model round ─────────
#
# «رقم 01012345678 اشترى ايه؟» and «القميص الكتان فاضل منه كام؟» each failed
# twice before a retry answered: the first model round (choosing the tool)
# is exactly the round a provider hiccup kills, and nothing had been read
# yet, so there was no measured floor to fall back on. These shapes are as
# decidable in code as a metric question, so they are read before the model
# is asked anything; a provider failure then still answers from the read.

_PHONE = re.compile(r"(?<!\d)(?:\+?20)?0?1[0125]\d{8}(?!\d)")
_CUSTOMER_ASK = ("اشتري", "اشترى", "طلب", "عميل", "اوردر", "أوردر", "bought", "ordered")


def _phone_customer_route(text: str) -> list[dict] | None:
    """«رقم 01012345678 اشترى ايه؟» is one customer read by phone."""
    found = _PHONE.search(text.replace(" ", ""))
    if not found:
        return None
    if not any(_normalise(word) in text for word in _CUSTOMER_ASK):
        return None
    return [{"name": "si_shop", "arguments": {"view": "customer", "query": found.group(0)}}]


_STOCK_ASK = ("فاضل", "متبقي", "باقي", "المتبقي", "left", "remaining")
_STOCK_STOP = {
    "فاضل",
    "متبقي",
    "المتبقي",
    "باقي",
    "منه",
    "منها",
    "كام",
    "كم",
    "عدد",
    "قطعه",
    "قطعة",
    "القطع",
    "مخزون",
    "المخزون",
    "عندنا",
    "في",
    "من",
    "ايه",
    "إيه",
    "هو",
    "هي",
    "ده",
    "دي",
    "المنتج",
    "منتج",
    "صنف",
    "الصنف",
}


def _product_stock_route(text: str) -> list[dict] | None:
    """«القميص الكتان فاضل منه كام؟» is one product read; the name is what
    remains once the question's own words are taken out."""
    if not any(_normalise(word) in text for word in _STOCK_ASK):
        return None
    if "كام" not in text and "كم" not in text and "عدد" not in text:
        return None
    stop = {_normalise(word) for word in _STOCK_STOP}
    name = " ".join(
        token.strip("؟?.,،")
        for token in text.split()
        if _normalise(token.strip("؟?.,،")) not in stop
    ).strip()
    if len(name) < 2:
        return None
    return [{"name": "si_shop", "arguments": {"view": "product", "query": name}}]


_SUPPLIER_PURCHASE = re.compile(r"(?:اشترينا|اشتريت|جبنا|خدنا)\s+من\s+(.+?)\s+بكام")


def _supplier_purchases_route(text: str, *, today: date, default_days: int) -> list[dict] | None:
    """«اشترينا من المتحدة بكام؟» is one purchases read for that supplier.

    No period named means the widest window the read takes, stated in the
    answer — never a silent 30 days under an all-time question.
    """
    found = _SUPPLIER_PURCHASE.search(text)
    if not found:
        return None
    name = found.group(1).strip(" ؟?.,،")
    if len(name) < 2:
        return None
    named_period = any(
        _normalise(word) in text for word in (*_TODAY, *_THIS_MONTH, *_THIS_WEEK, *_YESTERDAY)
    )
    days = _days(text, today, default_days) if named_period else 366
    if days is None:
        return None
    return [
        {"name": "si_finance", "arguments": {"report": "purchases", "query": name, "days": days}}
    ]


_REPLY_AGENT_WORDS = (
    "وكيل الرد",
    "وكيل الردود",
    "الوكيل بيرد",
    "وكيل بيرد",
    "إيجنت العملاء",
    "ايجنت العملاء",
    "وكيل العملاء",
    "reply agent",
)
_REPLY_AGENT_ASK = ("عمل", "رد", "نشاط", "اشتغل", "بيعمل", "اخبار", "أخبار", "حاله", "حالة")


def _reply_agent_route(text: str, *, today: date, default_days: int) -> list[dict] | None:
    """«وكيل الرد عمل ايه النهارده؟» is one oversight read in ONE window.

    Left to the model it mixed a today read with a 366-day read and hedged
    between them (live 2026-12-08). The window is the question's own.
    """
    if not any(_normalise(word) in text for word in _REPLY_AGENT_WORDS):
        return None
    if not any(_normalise(word) in text for word in _REPLY_AGENT_ASK):
        return None
    days = _days(text, today, default_days)
    if days is None:
        return None
    return [{"name": "si_shop", "arguments": {"view": "reply_agent", "days": days}}]


def route(question: str, *, today: date, default_days: int = 30) -> list[dict] | None:
    """The tool calls this question can be answered with, decided without a model.

    Returns a list shaped like the model's own tool calls (``name`` + ``arguments``), or
    ``None`` meaning «this question needs the model to decide what to read».
    """
    text = _normalise(question)
    if not text:
        return None
    channel_state = _channel_state_route(text)
    if channel_state is not None:
        return channel_state
    for live_route in (
        _phone_customer_route(text),
        _product_stock_route(text),
        _supplier_purchases_route(text, today=today, default_days=default_days),
        _reply_agent_route(text, today=today, default_days=default_days),
    ):
        if live_route is not None:
            return live_route
    # A customer-debt question is one read, and it must be decided BEFORE the word list below:
    # «عميل» is on that list, so the receivables read would otherwise never be routed at all.
    debt = _debt_route(text)
    if debt is not None:
        return debt
    # A question that MENTIONS debt but is not a pure debt question (a period, a branch, a reason,
    # or a second metric alongside it) is not a metric question either: the metric route would
    # answer its sales half and silently drop the debt half. Measured: «مديونية العملاء ومبيعات
    # النهاردة» was routed to sales-today alone. The model reads both halves.
    if any(word in text for word in _DEBT_WORDS_N):
        return None
    # A net-after-returns question reads the till before the word lists: «مبيعات» would
    # otherwise route it to the orders metric, which is a different source from the
    # report the owner reads and carries no net.
    net_route = _net_after_returns_route(text, today=today, default_days=default_days)
    if net_route is not None:
        return net_route
    best = _best_seller_route(text, today=today, default_days=default_days)
    if best is not None:
        return best
    # A count ask («كام فاتورة») is answered by the same read as the money metric beside it, so it
    # is lifted out before the needs-the-model guard and folded back in as ``orders_placed``.
    count_ask = _COUNT_ASK.search(text)
    without_count = text.replace(count_ask.group(0), " ") if count_ask else text
    if any(word in without_count for word in _NEEDS_THE_MODEL_N):
        return None
    if _SEASON_LABEL.search(text) or "موسم" in text or "season" in text:
        return None
    metrics = _metrics(text)
    if count_ask and "orders_placed" not in metrics:
        metrics.append("orders_placed")
    if not metrics:
        return None
    days = _days(text, today, default_days)
    if days is None:
        return None
    # One read answers every metric the question names: the tool takes a comma list, and asking
    # the model to pick between two metrics it already read is the round this route removes.
    return [
        {
            "name": "si_metric",
            "arguments": {"mode": "value", "metric_name": ",".join(metrics), "days": days},
        }
    ]
