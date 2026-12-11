"""FIHRIST v2 Phase 4D — analytics evidence envelope wiring.

Completeness, insufficient-data refusal, no profit without cost, period
correctness, tenant fail-closed, finding/recommendation/action-proposal
separation, flag off = untouched, and the golden regression seeds
(white 17 / beige 18 / total 35, net 450, low-stock 8) preserved through
the envelope. Pure unit + dispatch monkeypatch: no DB, no model.
"""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.analytics import evidence_envelope as ee
from app.modules.analytics import metric_service, metric_tools, registry

TENANT = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_TENANT = uuid.UUID("22222222-2222-2222-2222-222222222222")
SINCE = datetime(2026, 12, 1, tzinfo=UTC)
UNTIL = datetime(2026, 12, 8, tzinfo=UTC)
AS_OF = datetime(2026, 12, 8, 6, 0, tzinfo=UTC)


def ctx(**overrides) -> ee.EvidenceContext:
    kwargs = {
        "tenant_id": TENANT,
        "timezone_name": "Africa/Cairo",
        "filters": {"view": "get_metric", "metric_id": "net_sales"},
        "as_of": AS_OF,
        "currency": "EGP",
        "expected_since": SINCE,
        "expected_until": UNTIL,
    }
    kwargs.update(overrides)
    return ee.EvidenceContext(**kwargs)


def envelope(metric_id="net_sales", **overrides) -> dict:
    """A metric_service-shaped envelope (the honesty envelope today)."""
    base = metric_service.envelope(
        metric_id,
        since=SINCE,
        until=UNTIL,
        value="450.00",
        n=4,
        rows=[],
    )
    base["period"] = {
        **base["period"],
        "label_ar": "آخر ٧ يوم",
    }
    base["comparison_period"] = {
        "since": (SINCE - (UNTIL - SINCE)).isoformat(),
        "until": SINCE.isoformat(),
        "label_ar": "الـ٧ يوم اللي قبلهم",
    }
    base.update(overrides)
    return base


# --- completeness ----------------------------------------------------------


def test_envelope_is_complete_and_preserves_the_measured_number():
    wrapped = ee.build_evidence_envelope(envelope(), ctx())
    env = wrapped["evidence_envelope"]
    assert ee.validate_evidence_envelope(env) == []
    assert env["metric_id"] == "net_sales"
    assert env["definition"]["definition_ar"] == registry.get_spec("net_sales").definition_ar
    assert env["definition"]["formula"] == registry.get_spec("net_sales").formula
    assert env["period"]["since"] == SINCE.isoformat()
    assert env["period"]["until"] == UNTIL.isoformat()
    assert env["period"]["timezone"] == "Africa/Cairo"
    assert env["timezone"] == "Africa/Cairo"
    # Cairo is UTC+2 in December: the local bounds name the shop day.
    assert env["period"]["since_local"].startswith("2026-12-01T02:00")
    assert env["freshness"]["as_of"] == AS_OF.isoformat()
    assert env["freshness"]["tier"] == registry.get_spec("net_sales").freshness
    assert env["filters"]["view"] == "get_metric"
    assert env["result"] == {
        "status": "ok",
        "value": "450.00",
        "unit": "money",
        "n": 4,
        "coverage": None,
        "rows_count": 0,
    }
    assert env["evidence"][0]["ref"].startswith("ev_")
    assert env["evidence"][0]["value"] == "450.00"
    assert env["limitations"] == list(registry.get_spec("net_sales").warnings)
    assert env["findings"] == env["recommendations"] == env["action_proposals"] == []
    assert env["refusal"] is None
    assert env["access"] == "read_only" and env["risk_level"] == "L1"
    assert wrapped["value"] == "450.00"  # net 450 seed, untouched


def test_input_envelope_is_never_mutated():
    original = envelope()
    snapshot = copy.deepcopy(original)
    ee.build_evidence_envelope(original, ctx())
    assert original == snapshot


def test_evidence_ref_is_tenant_and_period_bound():
    mine = ee.build_evidence_envelope(envelope(), ctx())["evidence_envelope"]
    theirs = ee.build_evidence_envelope(envelope(), ctx(tenant_id=OTHER_TENANT))[
        "evidence_envelope"
    ]
    assert mine["evidence"][0]["ref"] != theirs["evidence"][0]["ref"]


# --- golden regression seeds ------------------------------------------------


def test_golden_seeds_white_beige_lowstock_survive_the_envelope():
    size_curve = envelope(
        "size_curve",
        value="62.5",
        n=56,
        rows=[
            {"label": "أبيض", "units_sold": 10, "on_hand": 17},
            {"label": "بيج", "units_sold": 9, "on_hand": 18},
        ],
    )
    wrapped = ee.build_evidence_envelope(size_curve, ctx())
    rows = {row["label"]: row["on_hand"] for row in wrapped["rows"]}
    assert rows == {"أبيض": 17, "بيج": 18}
    assert sum(rows.values()) == 35
    assert wrapped["evidence_envelope"]["result"]["rows_count"] == 2

    low_stock = envelope(
        "inventory_snapshot",
        value="8",
        n=8,
        rows=[{"variant_id": str(i), "on_hand": q} for i, q in enumerate([1, 1, 2, 2, 1, 2, 1, 2])],
    )
    wrapped = ee.build_evidence_envelope(low_stock, ctx())
    assert len(wrapped["rows"]) == 8  # complete low-stock list, not truncated
    assert wrapped["evidence_envelope"]["result"]["value"] == "8"


# --- refusal: insufficient data / unavailable / empty -----------------------


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"status": "insufficient_data", "value": None}, "insufficient_data"),
        ({"status": "unavailable", "value": None}, "unavailable"),
        ({"status": "ok", "value": None, "rows": []}, "insufficient_data"),
        ({"status": "weird", "value": "1"}, "status_unknown"),
    ],
)
def test_insufficient_data_is_an_explicit_refusal(overrides, code):
    metric_id = "cod_refusal_rate" if code == "unavailable" else "net_sales"
    wrapped = ee.build_evidence_envelope(envelope(metric_id, **overrides), ctx())
    env = wrapped["evidence_envelope"]
    assert env["refusal"]["reason_code"] == code
    assert env["refusal"]["value_stated"] is False
    assert wrapped["value"] is None and env["result"]["value"] is None
    assert env["findings"] == env["recommendations"] == env["action_proposals"] == []
    assert env["limitations"]  # the refusal says why, in Arabic
    assert ee.validate_evidence_envelope(env) == []


def test_refusal_supports_no_statements():
    wrapped = ee.build_evidence_envelope(envelope(status="insufficient_data", value=None), ctx())
    env = wrapped["evidence_envelope"]
    ref = env["evidence"][0]["ref"]
    with pytest.raises(ValueError):
        ee.make_finding(env, statement="المبيعات نزلت", evidence_refs=[ref])


# --- no profit without cost --------------------------------------------------


@pytest.mark.parametrize("coverage", [None, "0.0", "79.9"])
def test_profit_without_cost_coverage_is_refused(coverage):
    margin = envelope("gross_margin", value="40.0", n=20, coverage=coverage, gross_profit="180.00")
    wrapped = ee.build_evidence_envelope(margin, ctx())
    env = wrapped["evidence_envelope"]
    assert env["refusal"]["reason_code"] == "profit_without_cost"
    assert wrapped["value"] is None and wrapped["gross_profit"] is None
    assert ee.validate_evidence_envelope(env) == []


def test_profit_with_cost_coverage_at_the_gate_is_stated():
    margin = envelope("gross_margin", value="40.0", n=20, coverage="80.0")
    wrapped = ee.build_evidence_envelope(margin, ctx())
    assert wrapped["evidence_envelope"]["refusal"] is None
    assert wrapped["value"] == "40.0"


def test_uncosted_row_profit_is_stripped_even_when_headline_passes():
    ranked = envelope(
        "most_profitable",
        value="180.00",
        n=20,
        coverage="90.0",
        rows=[
            {"title": "قميص", "units": 10, "units_without_cost": 5, "gross_profit": "90.00"},
            {"title": "بنطلون", "units": 10, "units_without_cost": 0, "gross_profit": "180.00"},
        ],
    )
    wrapped = ee.build_evidence_envelope(ranked, ctx())
    assert wrapped["rows"][0]["gross_profit"] is None
    assert wrapped["rows"][1]["gross_profit"] == "180.00"
    assert wrapped["evidence_envelope"]["limitations"]


# --- period correctness -------------------------------------------------------


def test_period_mismatch_with_the_resolved_window_is_refused():
    other = envelope()
    other["period"] = {
        "since": (SINCE + timedelta(days=1)).isoformat(),
        "until": UNTIL.isoformat(),
    }
    wrapped = ee.build_evidence_envelope(other, ctx())
    assert wrapped["evidence_envelope"]["refusal"]["reason_code"] == "period_mismatch"
    assert wrapped["value"] is None


def test_naive_or_inverted_period_is_refused():
    naive = envelope()
    naive["period"] = {"since": "2026-12-01T00:00:00", "until": UNTIL.isoformat()}
    wrapped = ee.build_evidence_envelope(naive, ctx(expected_since=None, expected_until=None))
    assert wrapped["evidence_envelope"]["refusal"]["reason_code"] == "period_invalid"


def test_comparison_period_must_be_adjacent_and_equal_length():
    broken = envelope()
    broken["comparison_period"] = {
        "since": (SINCE - timedelta(days=30)).isoformat(),
        "until": (SINCE - timedelta(days=1)).isoformat(),
    }
    wrapped = ee.build_evidence_envelope(broken, ctx())
    assert wrapped["evidence_envelope"]["refusal"]["reason_code"] == "comparison_period_invalid"


def test_missing_freshness_is_refused_not_assumed():
    stale = envelope()
    stale["freshness"] = {"tier": "live", "as_of": None}
    wrapped = ee.build_evidence_envelope(stale, ctx(as_of=None))
    assert wrapped["evidence_envelope"]["refusal"]["reason_code"] == "freshness_unknown"


# --- tenant fail-closed --------------------------------------------------------


def test_context_requires_tenant_and_known_timezone():
    with pytest.raises(ValueError):
        ee.EvidenceContext(tenant_id="", timezone_name="Africa/Cairo")
    with pytest.raises(ValueError):
        ee.EvidenceContext(tenant_id=TENANT, timezone_name="")
    with pytest.raises(ValueError):
        ee.EvidenceContext(tenant_id=TENANT, timezone_name="Mars/Olympus")
    with pytest.raises(ValueError):
        ee.EvidenceContext(
            tenant_id=TENANT, timezone_name="Africa/Cairo", filters={"tenant_id": "x"}
        )


def test_envelope_naming_another_tenant_fails_closed():
    foreign = envelope(tenant_id=str(OTHER_TENANT))
    with pytest.raises(ValueError):
        ee.build_evidence_envelope(foreign, ctx())


def test_unknown_metric_fails_loudly():
    with pytest.raises(KeyError):
        ee.build_evidence_envelope(envelope("invented_metric"), ctx())


# --- finding vs recommendation vs action proposal ------------------------------


def test_statements_are_separated_and_must_cite_issued_evidence():
    wrapped = ee.build_evidence_envelope(envelope(), ctx())
    env = wrapped["evidence_envelope"]
    ref = env["evidence"][0]["ref"]
    finding = ee.make_finding(env, statement="صافي المبيعات ٤٥٠ في الفترة", evidence_refs=[ref])
    rec = ee.make_recommendation(env, text="راجع المرتجعات", based_on_evidence=[ref])
    proposal = ee.make_action_proposal(
        env,
        capability="inventory.reorder_draft",
        summary="جهز مسودة طلب شراء",
        based_on_evidence=[ref],
    )
    assert finding["kind"] == "finding" and "capability" not in finding
    assert rec["kind"] == "recommendation" and rec["executes"] is False
    assert proposal["kind"] == "action_proposal"
    assert proposal["executes"] is False and proposal["requires_approval"] is True
    assert proposal["status"] == "proposed_not_executed"

    attached = ee.attach_statements(
        wrapped, findings=[finding], recommendations=[rec], action_proposals=[proposal]
    )
    assert ee.validate_evidence_envelope(attached["evidence_envelope"]) == []

    with pytest.raises(ValueError):
        ee.make_finding(env, statement="x", evidence_refs=["ev_invented"])
    with pytest.raises(ValueError):
        ee.make_action_proposal(
            env, capability="x.y", summary="z", based_on_evidence=[ref], risk_level="L1"
        )
    # A hand-built executed action can never validate inside the envelope.
    bad = copy.deepcopy(attached)
    bad["evidence_envelope"]["action_proposals"][0]["executes"] = True
    assert ee.validate_evidence_envelope(bad["evidence_envelope"])


# --- flag behaviour -------------------------------------------------------------


def test_flag_parsing_and_default_off():
    assert ee.evidence_mode("off") is ee.EvidenceMode.OFF
    assert ee.evidence_mode(" shadow ") is ee.EvidenceMode.SHADOW
    assert ee.evidence_mode("on") is ee.EvidenceMode.ON
    with pytest.raises(ValueError):
        ee.evidence_mode("enabled")
    from app.core.config import Settings

    assert Settings.model_fields["ai_v2_analytics_evidence"].default == "off"


def test_flag_off_and_shadow_return_the_original_object():
    result = envelope()
    assert ee.maybe_wrap_result(result, None, mode=ee.EvidenceMode.OFF) is result
    assert ee.maybe_wrap_result(result, ctx(), mode=ee.EvidenceMode.SHADOW) is result
    assert "evidence_envelope" not in result
    wrapped = ee.maybe_wrap_result(result, ctx(), mode=ee.EvidenceMode.ON)
    assert wrapped is not result and "evidence_envelope" in wrapped
    with pytest.raises(ValueError):
        ee.maybe_wrap_result(result, None, mode=ee.EvidenceMode.ON)


def test_wrap_result_covers_dict_of_envelopes_and_skips_definitions():
    pair = {"best_sellers": envelope("best_sellers", value=10), "note": "x"}
    wrapped = ee.wrap_result(pair, ctx())
    assert "evidence_envelope" in wrapped["best_sellers"]
    assert wrapped["note"] == "x"
    definitions = {"registry_version": registry.REGISTRY_VERSION, "metrics": []}
    assert ee.wrap_result(definitions, ctx()) == definitions


# --- dispatch wiring -------------------------------------------------------------


async def _fake_get_metric(session, tenant_id, metric_id, **kwargs):
    assert tenant_id == TENANT
    return envelope(metric_id)


@pytest.mark.asyncio
async def test_dispatch_flag_off_is_byte_identical(monkeypatch):
    monkeypatch.setattr(metric_tools.metric_service, "get_metric", _fake_get_metric)
    monkeypatch.setattr(ee, "evidence_mode", lambda raw=None: ee.EvidenceMode.OFF)
    result = await metric_tools.dispatch(
        None,
        TENANT,
        "get_metric",
        {"metric_id": "net_sales", "days": 7},
        since=SINCE,
        until=UNTIL,
    )
    assert "evidence_envelope" not in result
    assert result["value"] == "450.00"
    assert result["period"]["label_ar"] and result["comparison_period"]["label_ar"]


@pytest.mark.asyncio
async def test_dispatch_flag_on_attaches_envelope_with_shop_timezone(monkeypatch):
    monkeypatch.setattr(metric_tools.metric_service, "get_metric", _fake_get_metric)
    monkeypatch.setattr(ee, "evidence_mode", lambda raw=None: ee.EvidenceMode.ON)
    result = await metric_tools.dispatch(
        None,
        TENANT,
        "get_metric",
        {"metric_id": "net_sales", "days": 7},
        since=SINCE,
        until=UNTIL,
        timezone_name="Africa/Cairo",
        currency="EGP",
        data_as_of=AS_OF,
    )
    env = result["evidence_envelope"]
    assert ee.validate_evidence_envelope(env) == []
    assert env["tenant_id"] == str(TENANT)
    assert env["timezone"] == "Africa/Cairo"
    assert env["filters"]["view"] == "get_metric"
    assert env["result"]["value"] == "450.00"


@pytest.mark.asyncio
async def test_dispatch_flag_on_without_timezone_fails_closed(monkeypatch):
    monkeypatch.setattr(metric_tools.metric_service, "get_metric", _fake_get_metric)
    monkeypatch.setattr(ee, "evidence_mode", lambda raw=None: ee.EvidenceMode.ON)
    with pytest.raises(ValueError):
        await metric_tools.dispatch(
            None,
            TENANT,
            "get_metric",
            {"metric_id": "net_sales", "days": 7},
            since=SINCE,
            until=UNTIL,
        )


@pytest.mark.asyncio
async def test_dispatch_still_refuses_model_supplied_tenant(monkeypatch):
    monkeypatch.setattr(ee, "evidence_mode", lambda raw=None: ee.EvidenceMode.ON)
    with pytest.raises(ValueError):
        await metric_tools.dispatch(
            None, TENANT, "get_metric", {"metric_id": "net_sales", "tenant_id": "x"}
        )
