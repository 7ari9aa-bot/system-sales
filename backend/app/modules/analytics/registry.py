"""Governed P0 metric registry — the one definition every surface shares.

Design: research_notes/fihrist-analytics-system-design-20261209-0831.
Cards page, assistant metric tools and (later) alerts all read these
definitions and call ``metric_service``; no surface re-derives a number.

Pinned decisions (changing one bumps ``REGISTRY_VERSION``):
* Net sales = the money definition the shop already trusts
  (``services/revenue.py``): till sale receipts + captured non-till
  payments, minus return lines and non-till refunds. Item-level metrics
  use the profit report's order basis (non-cancelled, non-draft orders
  by ``placed_at``) so product numbers reconcile with that report.
* Sell-through denominator is ONE: units sold / (units sold + units on
  hand now) — the existing sell-through report's definition. Received
  quantity is reported alongside, never silently swapped in.
* Margin is cost-gated: cost comes from the stock ledger's booked
  ``cost_value`` at sale time; units with no cost evidence lower the
  coverage figure and, below the gate, the margin is refused rather
  than flattered.
* COD refusal is not a return. No refusal capture exists yet (audit
  2026-12-09), so ``cod_refusal_rate`` is registered as unavailable
  with the capture it needs — it never borrows return numbers.
* Every metric carries a minimum-n honesty threshold and a freshness
  tier. Below min-n a computable real number still shows, WITH its n
  and a small-n caveat — hiding real invoices reads as "no data".
  ``insufficient_data`` is reserved for numbers that cannot be computed
  honestly (zero denominator, cost-coverage gate, missing capture);
  never an invented or annualised figure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

REGISTRY_VERSION = "2"


@dataclass(frozen=True)
class MetricSpec:
    id: str
    name_ar: str
    definition_ar: str
    formula: str
    unit: str  # money | count | pct | ratio | days | weeks
    dimensions: tuple[str, ...] = ()
    min_n: int = 1
    freshness: str = "live"  # live | daily_rollup | snapshot
    available: bool = True
    unavailable_reason_ar: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)


_SPECS: tuple[MetricSpec, ...] = (
    MetricSpec(
        "net_sales",
        "صافي المبيعات",
        "الفلوس اللي دخلت المحل من البيع بعد خصم المرتجعات، في الفترة المختارة.",
        "till sale receipts + captured non-till payments - return lines - non-till refunds",
        "money",
        ("day", "channel", "branch"),
        min_n=1,
    ),
    MetricSpec(
        "net_sales_trend",
        "اتجاه المبيعات",
        "صافي المبيعات يوم بيوم في الفترة، عشان تشوف ماشية طالعة ولا نازلة.",
        "net_sales bucketed by merchant-local day",
        "money",
        ("day",),
        min_n=1,
    ),
    MetricSpec(
        "period_over_period",
        "المقارنة بالفترة اللي فاتت",
        "صافي مبيعات الفترة مقارنة بالفترة اللي قبلها بنفس الطول، بالفرق والنسبة وعدد الطلبات.",
        "(net_sales - previous net_sales) and pct, pct suppressed when base orders < 20",
        "pct",
        (),
        min_n=20,
        warnings=("النسبة بتتخفى لو طلبات الفترة اللي فاتت أقل من ٢٠، ويظهر الفرق بس.",),
    ),
    MetricSpec(
        "orders_count",
        "عدد الطلبات",
        "عدد الطلبات والفواتير في الفترة، من غير الملغي والمسودات.",
        "count orders not in (cancelled, draft), placed in period",
        "count",
        ("channel", "branch", "cashier"),
        min_n=1,
    ),
    MetricSpec(
        "aov",
        "متوسط قيمة الطلب",
        "متوسط الفاتورة الواحدة: إجمالي المبيعات قبل المرتجعات على عدد الطلبات.",
        "gross revenue / orders_count (existing §55 definition)",
        "money",
        ("channel", "branch", "cashier"),
        min_n=10,
        warnings=("أقل من ١٠ طلبات المتوسط بيظهر مع تنبيه إنه تقريبي وعدد الطلبات.",),
    ),
    MetricSpec(
        "upt",
        "متوسط القطع في الطلب",
        "متوسط عدد القطع في الطلب الواحد.",
        "units sold / orders_count",
        "ratio",
        ("channel", "branch"),
        min_n=10,
    ),
    MetricSpec(
        "gross_margin",
        "هامش الربح",
        "من كل ١٠٠ جنيه بيع، كام بيتبقى بعد تكلفة البضاعة. بيتحسب بس لما التكلفة مسجلة.",
        "(item net revenue - booked cost at sale) / item net revenue; refused when "
        "cost coverage < 80% of units",
        "pct",
        ("product", "category", "channel"),
        min_n=10,
        warnings=("لو تكلفة أكتر من ٢٠٪ من القطع مش مسجلة، الهامش بيترفض بدل ما يطلع غلط.",),
    ),
    MetricSpec(
        "best_sellers",
        "الأكثر مبيعًا",
        "المنتجات مرتبة بعدد القطع المباعة وصافي قيمتها.",
        "rank products by units sold, then net item revenue",
        "count",
        ("product", "variant", "category"),
        min_n=1,
    ),
    MetricSpec(
        "most_profitable",
        "الأكثر ربحًا",
        "المنتجات مرتبة بالربح الإجمالي (البيع ناقص التكلفة)، قائمة لوحدها غير الأكثر مبيعًا.",
        "rank products by gross profit where cost is known; coverage stated",
        "money",
        ("product", "variant", "category"),
        min_n=1,
    ),
    MetricSpec(
        "sell_through",
        "نسبة تصريف المخزون",
        "من كل اللي كان عندك من الموديل (اللي اتباع + اللي لسه على الرف)، كام في المية اتباع.",
        "units sold / (units sold + units on hand now) — pinned denominator, "
        "same as the existing sell-through report",
        "pct",
        ("variant", "size", "colour", "product", "category"),
        min_n=1,
    ),
    MetricSpec(
        "size_curve",
        "منحنى المقاسات والألوان",
        "لكل مقاس ولون: اتباع كام، فاضل كام، ونسبة التصريف — عشان تعرف المقاس الراكد من اللي خلص.",
        "sell_through + sold + on_hand grouped by size and by colour",
        "pct",
        ("size", "colour"),
        min_n=1,
    ),
    MetricSpec(
        "dead_stock",
        "البضاعة الراكدة",
        "قطع على الرف ما اتبعتش من فترة طويلة، وقيمتها بسعر التكلفة عشان تعرف الفلوس المركونة.",
        "on_hand > 0 and no sale in N days (default 60); value at avg cost",
        "money",
        ("variant", "category", "branch"),
        min_n=1,
    ),
    MetricSpec(
        "weeks_of_supply",
        "المخزون يكفي كام أسبوع",
        "المخزون الحالي يكفي كام أسبوع بمعدل البيع في آخر ٨ أسابيع. "
        "اللي ما بيتبعش بيبان كده صراحة.",
        "on_hand / (units sold trailing 56d / 8); zero velocity = not_selling, never infinity",
        "weeks",
        ("variant", "category"),
        min_n=1,
    ),
    MetricSpec(
        "return_rate",
        "نسبة المرتجعات",
        "القطع اللي رجعت على القطع اللي اتباعت، وبأسباب الرجوع زي ما اتسجلت.",
        "returned units (pos_return_lines in period) / units sold in period; "
        "by variant and recorded reason",
        "pct",
        ("variant", "reason", "channel"),
        min_n=20,
        warnings=("أقل من ٢٠ قطعة مباعة النسبة بتظهر مع تنبيه وعدد القطع.",),
    ),
    MetricSpec(
        "cod_refusal_rate",
        "نسبة رفض الاستلام",
        "طلبات الدفع عند الاستلام اللي العميل رفض يستلمها. دي مش مرتجعات وبتتحسب لوحدها.",
        "refused COD orders / COD orders dispatched",
        "pct",
        ("channel",),
        min_n=20,
        available=False,
        unavailable_reason_ar=(
            "رفض الاستلام مش بيتسجل في النظام لسه، فمش هنحسبه من المرتجعات. "
            "محتاج تسجيل حالة الرفض على الطلب الأول."
        ),
    ),
    MetricSpec(
        "channel_sales",
        "المبيعات حسب القناة",
        "المبيعات والطلبات من كل قناة: المحل، واتساب، ماسنجر، إنستجرام، الموقع.",
        "orders basis grouped by orders.channel (null channel stated as unrecorded)",
        "money",
        ("channel",),
        min_n=1,
        warnings=("الطلبات اللي قناتها مش مسجلة بتظهر في سطر لوحدها، مش بتتوزع.",),
    ),
    MetricSpec(
        "branch_performance",
        "أداء الفروع",
        "مبيعات كل فرع وعدد فواتيره من إيصالات الكاشير.",
        "pos sale receipts grouped by register warehouse",
        "money",
        ("branch",),
        min_n=1,
    ),
    MetricSpec(
        "cashier_performance",
        "أداء الكاشير والورديات",
        "مبيعات كل كاشير وعدد فواتيره ووردياته. "
        "المقارنة العادلة محتاجة ساعات الشغل، فالأرقام الخام بس.",
        "pos sale receipts grouped by sold_by / session cashier",
        "money",
        ("cashier", "shift"),
        min_n=10,
        warnings=("ما ترتبش الكاشير على أرقام قليلة أو من غير ساعات الشغل.",),
    ),
    MetricSpec(
        "busy_hours",
        "ساعات الزحمة",
        "المبيعات والفواتير حسب ساعة اليوم ويوم الأسبوع، بتوقيت المحل.",
        "pos sale receipts + orders bucketed by local hour x weekday",
        "count",
        ("hour", "weekday"),
        min_n=20,
    ),
    MetricSpec(
        "chat_funnel",
        "من المحادثة للطلب",
        "كام محادثة بقت طلب. محتاج ربط الطلب بالمحادثة اللي جه منها.",
        "orders with conversation_id / conversations started in period",
        "pct",
        ("channel",),
        min_n=20,
        warnings=("الربط لسه بيتبني: الطلبات القديمة من غير محادثة مرتبطة مش هتتحسب.",),
    ),
    MetricSpec(
        "inventory_snapshot",
        "لقطة المخزون اليومية",
        "المخزون وقيمته بالتكلفة في نهاية كل يوم، أساس حساب الدوران والراكد بعد كده.",
        "daily snapshot of inventory_balances valued at variant avg cost",
        "money",
        ("variant", "branch"),
        min_n=1,
        freshness="snapshot",
    ),
)

REGISTRY: dict[str, MetricSpec] = {spec.id: spec for spec in _SPECS}


def get_spec(metric_id: str) -> MetricSpec:
    """Unknown metric fails loudly — never degrade to a guessed number."""
    try:
        return REGISTRY[metric_id]
    except KeyError:
        raise KeyError(f"unknown metric: {metric_id} (registry v{REGISTRY_VERSION})") from None


def catalog() -> list[dict]:
    """JSON-ready registry for the cards page and list_metrics tool."""
    return [
        {
            "id": s.id,
            "name_ar": s.name_ar,
            "definition_ar": s.definition_ar,
            "formula": s.formula,
            "unit": s.unit,
            "dimensions": list(s.dimensions),
            "min_n": s.min_n,
            "freshness": s.freshness,
            "available": s.available,
            "unavailable_reason_ar": s.unavailable_reason_ar,
            "warnings": list(s.warnings),
            "version": REGISTRY_VERSION,
        }
        for s in _SPECS
    ]
