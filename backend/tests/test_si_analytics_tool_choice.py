"""Tool-choice boundaries: why/trend/comparison questions start at si_analytics.

Live 2026-12-09: «ليه المبيعات نزلت؟» was answered from the old
si_sales_analysis decomposition, with no period stated and no chart,
because that tool's description still claimed «ليه المبيعات وقعت؟»,
si_sales_metrics pointed why-questions at it, it was offered before
si_analytics, and the tool-choice eval had no si_analytics case at all.
These pins keep the boundaries unambiguous for the model — descriptions
carry the guidance even for a shop whose owner edited the prompt (the
canonical-only prompt swap never overwrites an owner edit). No routing
code: the model still decides, from words that no longer contradict.
"""

from __future__ import annotations

import importlib.util
import pathlib

from app.modules.ai.agents.sales_intelligence import tools as si_tools
from app.modules.ai.agents.sales_intelligence.prompts import SI_SYSTEM_PROMPT
from app.modules.ai.tools import TOOLS
from app.modules.analytics import metric_tools, registry
from scripts import eval_si_tool_choice as ev


def _desc(name: str) -> str:
    si_tools.register_si_tools()
    return TOOLS[name].description


def test_analytics_is_offered_before_the_old_decomposition() -> None:
    assert si_tools.SI_TOOLS.index("si_analytics") < si_tools.SI_TOOLS.index("si_sales_analysis")


def test_analytics_description_claims_why_trend_and_comparison_first() -> None:
    text = _desc("si_analytics")
    assert "first read" in text.lower()
    for phrase in ("ليه المبيعات نزلت؟", "ليه المبيعات وقعت؟"):
        assert phrase in text
    assert "compare_periods" in text
    # The period must be stated: the description tells the model to repeat it.
    assert "period" in text and "comparison" in text


def test_sales_analysis_no_longer_claims_the_why_question() -> None:
    text = _desc("si_sales_analysis")
    assert "Use it for «ليه المبيعات وقعت؟»" not in text
    # It is the deeper decomposition, explicitly not the first why read.
    assert "si_analytics" in text and "compare_periods" in text
    assert "not the first" in text.lower()


def test_sales_metrics_when_not_points_why_to_analytics() -> None:
    text = _desc("si_sales_metrics")
    assert "Not for why sales moved (si_sales_analysis)" not in text
    assert "si_analytics" in text


def test_catalog_capability_texts_do_not_reclaim_why() -> None:
    catalog = {name: text for name, _p, _r, text in si_tools.SI_TOOL_CATALOG}
    assert "Why sales moved" not in catalog["si_sales_analysis"]
    assert "why" in catalog["si_analytics"].lower()


def test_prompt_contrasts_analytics_first_and_states_the_period() -> None:
    # The prompt contrasts the tools without naming them: tool names must not
    # be written where the owner could be shown them (identity guard), and
    # the descriptions above carry the names and the same boundary.
    assert "Analytics first for why, trend and comparison" in SI_SYSTEM_PROMPT
    assert "compare_periods" in SI_SYSTEM_PROMPT
    assert "not the deeper decomposition or the plain-figure sales tool" in SI_SYSTEM_PROMPT
    assert "state all three" in SI_SYSTEM_PROMPT
    for name in ("si_analytics", "si_sales_analysis", "si_sales_metrics"):
        assert name not in SI_SYSTEM_PROMPT


def test_eval_why_trend_comparison_cases_expect_analytics() -> None:
    by_q = {c.q: c for c in ev.CASES}
    for q in ("ليه المبيعات نزلت؟", "ليه المبيعات وقعت الأسبوع ده؟"):
        assert q in by_q, q
        assert by_q[q].ok == ("si_analytics",), (q, by_q[q].ok)
        assert by_q[q].args.get("view") == "compare_periods", q
    # Every si_analytics view is exercised by at least one eval question.
    covered = {c.args["view"] for c in ev.CASES if "si_analytics" in c.ok and "view" in c.args}
    assert set(metric_tools.VIEW_NAMES) <= covered


def test_aov_basis_label_states_the_full_formula() -> None:
    label = registry.BASIS_AR["aov"]
    assert "صافي المبيعات" in label
    assert "بعد" in label and "المرتجعات" in label
    assert "عدد الطلبات" in label
    # Same label on the catalog surface the cards/facts read.
    entry = next(e for e in registry.catalog() if e["id"] == "aov")
    assert entry["basis_label"] == label


def test_prompt_migration_is_canonical_only_and_matches_the_prompt() -> None:
    versions = pathlib.Path(__file__).parent.parent / "migrations/versions"

    def _load(stem: str):
        path = versions / f"{stem}.py"
        assert path.exists(), f"prompt migration {stem} is missing"
        spec = importlib.util.spec_from_file_location(stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    # The canonical chain is unbroken: each swap replaces exactly what the
    # previous one wrote (0904 analytics, 0905 analytics-first, 0906 trim,
    # then 1602 marketing/colour/period, then 1604 the analytics contrast
    # phrase this branch adds on top of it).
    m0904 = _load("fe2026120904_si_analytics_tool_prompt")
    m0905 = _load("fe2026120905_si_prompt_analytics_first")
    m0906 = _load("fe2026120906_si_prompt_trimmed_no_tool_names")
    m1602 = _load("fe2026121602_si_prompt_marketing_colour_period")
    module = _load("fe2026121604_si_prompt_analytics_contrast")
    path = versions / "fe2026121604_si_prompt_analytics_contrast.py"
    assert m0905.down_revision == "fe2026120904"
    assert m0905._OLD == m0904._NEW
    assert m0906.down_revision == "fe2026120905"
    assert m0906._OLD == m0905._NEW
    assert module.down_revision == "fe2026121603"
    assert module._OLD == m1602._NEW
    assert module._NEW == SI_SYSTEM_PROMPT
    assert module._OLD != module._NEW
    # Canonical-only: the swap is conditioned on holding the old text, so
    # an owner-edited prompt is never overwritten.
    source = path.read_text(encoding="utf-8")
    assert "AND system_prompt =" in source
