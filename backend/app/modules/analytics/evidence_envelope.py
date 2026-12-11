"""Evidence envelope wiring for governed analytics (FIHRIST v2 Phase 4D).

The metric service already computes honestly (registry definitions, min-n,
cost-coverage gate, ``insufficient_data``/``unavailable`` statuses) and
``metric_tools.dispatch`` labels both periods. What a measured number did
NOT carry on the assistant path was one complete, checkable envelope:
metric_id + definition + period + timezone + freshness ``as_of`` + the
filters actually applied + result + evidence references + limitations,
with finding / recommendation / action-proposal kept as three different
kinds of statement. This module attaches exactly that, deterministically,
in the backend. It computes no metric and invents no wording: findings,
recommendations and action proposals arrive from the orchestrator/model
through the typed constructors below and must cite evidence refs this
envelope issued; a refusal envelope carries none of the three.

Flag ``AI_V2_ANALYTICS_EVIDENCE`` / ``Settings.ai_v2_analytics_evidence``,
default ``off``:

* ``off`` — zero behaviour change: the dispatch result object is returned
  untouched (identity), the context is not even validated.
* ``shadow`` — envelopes are built and validated, problems are logged,
  the original result is still returned untouched.
* ``on`` — a copy of the result with ``evidence_envelope`` attached to
  every metric envelope. Tenant mismatch / missing tenant / missing
  timezone fail closed (raise, ship nothing) rather than guess.

Read-only L1: this layer never executes anything. An action proposal is
a proposal (``executes: False``, approval required) for the orchestrator
to turn into a task through the capability gateway — analytics itself
has no write path here, on chat or voice (one system, same envelope).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.analytics import registry

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
ACCESS = "read_only"
RISK_LEVEL = "L1"

#: Metrics that claim profit. Without cost evidence at/above the same gate
#: the metric service uses (80% of units costed), the envelope refuses the
#: profit figure instead of letting it ride as a finding.
PROFIT_METRICS = frozenset({"gross_margin", "most_profitable"})
COST_COVERAGE_GATE_PCT = Decimal("80")

#: Keys a model/caller may never smuggle into filters: scope is injected
#: server-side (tenant, workspace, branch), never accepted as a filter.
_SERVER_SCOPE_KEYS = frozenset({"tenant_id", "tenant", "workspace_id", "branch_id"})

_FUTURE_SKEW = timedelta(minutes=5)


class EvidenceMode(Enum):
    OFF = "off"
    SHADOW = "shadow"
    ON = "on"


def evidence_mode(raw: str | None = None) -> EvidenceMode:
    """The flag, from settings unless ``raw`` is given (tests).

    An unrecognised value raises instead of silently meaning ``off``: a
    typo must never leave the operator believing evidence is attached.
    """
    if raw is None:
        from app.core.config import get_settings

        raw = get_settings().ai_v2_analytics_evidence
    try:
        return EvidenceMode(str(raw).strip().lower())
    except ValueError:
        raise ValueError(f"AI_V2_ANALYTICS_EVIDENCE={raw!r} is not one of off|shadow|on") from None


@dataclass(frozen=True)
class EvidenceContext:
    """Server-injected scope for one measured result. Never model-supplied.

    ``tenant_id`` and ``timezone_name`` are required and validated here so
    every later step can fail closed instead of guessing a tenant or
    silently labelling a shop window as UTC. ``filters`` echoes the
    filters the server actually applied (view, group_by, product, limit).
    ``as_of`` is the data freshness instant; absent, the envelope's own
    freshness stamp is used and named as such. ``expected_since/until``
    pin the window the caller resolved; a measured period that disagrees
    is refused, not relabelled.
    """

    tenant_id: uuid.UUID | str
    timezone_name: str
    filters: dict = field(default_factory=dict)
    as_of: datetime | None = None
    branch_id: uuid.UUID | str | None = None
    currency: str | None = None
    expected_since: datetime | None = None
    expected_until: datetime | None = None

    def __post_init__(self) -> None:
        tenant = str(self.tenant_id or "").strip()
        if not tenant:
            raise ValueError("evidence context requires a server-injected tenant_id")
        object.__setattr__(self, "tenant_id", tenant)
        zone = str(self.timezone_name or "").strip()
        if not zone:
            raise ValueError(
                "evidence context requires the shop timezone_name; "
                "a period without its timezone is not evidence"
            )
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone_name: {zone!r}") from exc
        object.__setattr__(self, "timezone_name", zone)
        leaked = _SERVER_SCOPE_KEYS & set(self.filters or {})
        if leaked:
            raise ValueError(
                f"server scope keys are not filters and must not be supplied: {sorted(leaked)}"
            )
        for name in ("as_of", "expected_since", "expected_until"):
            moment = getattr(self, name)
            if moment is not None and moment.tzinfo is None:
                raise ValueError(f"evidence context {name} must be timezone-aware")


def _parse_moment(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else None
    if isinstance(raw, str) and raw:
        try:
            moment = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return moment if moment.tzinfo is not None else None
    return None


def _decimal(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None


def _evidence_ref(payload: dict) -> str:
    """Content-addressed, tenant-bound evidence reference.

    The same measurement for another tenant, period, filter set or
    registry version is a different ref, so a finding can never cite
    evidence measured for someone else or some other window.
    """
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return "ev_" + hashlib.sha256(canonical.encode()).hexdigest()[:24]


def _refusal(reason_code: str, reason_ar: str) -> dict:
    return {
        "refused": True,
        "reason_code": reason_code,
        "reason_ar": reason_ar,
        "value_stated": False,
    }


def build_evidence_envelope(metric_envelope: dict, context: EvidenceContext) -> dict:
    """Attach the complete evidence envelope to ONE metric envelope.

    Returns a deep copy; the input is never mutated. A metric envelope
    that already names a different tenant raises (fail closed — that is
    a scope bug or injection, not data to ship). Everything else that
    cannot be stated honestly becomes a refusal envelope: complete in
    shape, ``value`` stripped, no findings/recommendations/proposals.
    """
    if not isinstance(metric_envelope, dict) or "metric_id" not in metric_envelope:
        raise ValueError("build_evidence_envelope needs one metric envelope dict")
    named_tenant = metric_envelope.get("tenant_id")
    if named_tenant is not None and str(named_tenant) != context.tenant_id:
        raise ValueError("metric envelope tenant does not match the server-injected tenant")

    out = copy.deepcopy(metric_envelope)
    metric_id = str(out["metric_id"])
    spec = registry.get_spec(metric_id)  # unknown metric fails loudly
    limitations: list[str] = list(out.get("warnings") or [])
    refusal: dict | None = None

    period_in = out.get("period") if isinstance(out.get("period"), dict) else {}
    since = _parse_moment(period_in.get("since"))
    until = _parse_moment(period_in.get("until"))
    if since is None or until is None or since >= until:
        refusal = _refusal(
            "period_invalid",
            "الفترة اللي اتقاس عليها الرقم مش سليمة، فمش هنقول رقم من غير فترة صح.",
        )
    elif context.expected_since is not None and since != context.expected_since:
        refusal = _refusal(
            "period_mismatch",
            "الفترة اللي اتقاست غير الفترة المطلوبة، فالرقم مش هيتقال على إنه بتاعها.",
        )
    elif context.expected_until is not None and until != context.expected_until:
        refusal = _refusal(
            "period_mismatch",
            "الفترة اللي اتقاست غير الفترة المطلوبة، فالرقم مش هيتقال على إنه بتاعها.",
        )

    comparison = out.get("comparison_period")
    if refusal is None and isinstance(comparison, dict) and comparison.get("until"):
        comp_until = _parse_moment(comparison.get("until"))
        comp_since = _parse_moment(comparison.get("since"))
        if comp_until is None or comp_since is None or comp_until != since:
            refusal = _refusal(
                "comparison_period_invalid",
                "فترة المقارنة مش لاصقة في الفترة الحالية، فالمقارنة مش هتتقال.",
            )
        elif (until - since) != (comp_until - comp_since):
            refusal = _refusal(
                "comparison_period_invalid",
                "فترة المقارنة مش بنفس طول الفترة الحالية، فالمقارنة مش هتتقال.",
            )

    status = str(out.get("status") or "")
    rows = out.get("rows") if isinstance(out.get("rows"), list) else []
    if refusal is None and status not in ("ok", "insufficient_data", "unavailable"):
        refusal = _refusal(
            "status_unknown",
            "حالة القياس مش معروفة، فمش هنقول رقم مش متأكدين من حالته.",
        )
    if refusal is None and status == "insufficient_data":
        refusal = _refusal(
            "insufficient_data",
            "البيانات اللي عندنا مش كفاية عشان الرقم ده يطلع بصدق، فمش هنخترع رقم.",
        )
    if refusal is None and status == "unavailable":
        refusal = _refusal(
            "unavailable",
            spec.unavailable_reason_ar or "المقياس ده مش متاح لسه، ومش هنحسبه من رقم تاني.",
        )
    if refusal is None and status == "ok" and out.get("value") is None and not rows:
        refusal = _refusal(
            "insufficient_data",
            "مفيش قيمة مقاسة ولا صفوف ورا الرقم ده، فمش هنقول رقم فاضي.",
        )

    # No profit without cost evidence — re-checked here even though the
    # metric service gates it, because the envelope is the last boundary
    # before a number becomes a claim.
    coverage = _decimal(out.get("coverage"))
    if refusal is None and metric_id in PROFIT_METRICS:
        if coverage is None or coverage < COST_COVERAGE_GATE_PCT:
            refusal = _refusal(
                "profit_without_cost",
                "تكلفة البضاعة مش مسجلة بما يكفي، فمش هنقول ربح أو هامش من غير تكلفة موثوقة.",
            )
    if metric_id in PROFIT_METRICS:
        for row in rows:
            if not isinstance(row, dict):
                continue
            units = _decimal(row.get("units"))
            uncosted = _decimal(row.get("units_without_cost"))
            if units and uncosted is not None and uncosted * 100 > units * 20:
                if row.get("gross_profit") is not None or row.get("margin_pct") is not None:
                    row["gross_profit"] = None
                    row["margin_pct"] = None
                    limitations.append(
                        "صف من الصفوف تكلفته مش مسجلة بما يكفي، فربحه اتشال من النتيجة."
                    )

    freshness_in = out.get("freshness") if isinstance(out.get("freshness"), dict) else {}
    as_of = context.as_of or _parse_moment(freshness_in.get("as_of"))
    as_of_source = "server_data_as_of" if context.as_of else "envelope_freshness_stamp"
    if refusal is None and as_of is None:
        refusal = _refusal(
            "freshness_unknown",
            "مش عارفين البيانات دي لحد إمتى، فمش هنقول رقم من غير تاريخ حداثة.",
        )
    if as_of is not None and as_of > datetime.now(UTC) + _FUTURE_SKEW:
        limitations.append("تاريخ حداثة البيانات في المستقبل، فراجع توقيت المحل.")

    if refusal is not None:
        out["status"] = "insufficient_data" if refusal["reason_code"] != "unavailable" else status
        out["value"] = None
        if "gross_profit" in out:
            out["gross_profit"] = None
        limitations.append(refusal["reason_ar"])

    filters = dict(context.filters or {})
    for key in ("group_by", "product_id"):
        if out.get(key) is not None and key not in filters:
            filters[key] = out[key]

    zone = ZoneInfo(context.timezone_name)
    period = {
        "since": since.isoformat() if since else period_in.get("since"),
        "until": until.isoformat() if until else period_in.get("until"),
        "timezone": context.timezone_name,
        "since_local": since.astimezone(zone).isoformat() if since else None,
        "until_local": until.astimezone(zone).isoformat() if until else None,
        "label_ar": period_in.get("label_ar"),
        "comparison_period": copy.deepcopy(comparison) if isinstance(comparison, dict) else None,
    }
    result = {
        "status": out.get("status"),
        "value": out.get("value"),
        "unit": spec.unit,
        "n": out.get("n"),
        "coverage": out.get("coverage"),
        "rows_count": len(rows),
    }
    ref = _evidence_ref(
        {
            "tenant_id": context.tenant_id,
            "branch_id": str(context.branch_id) if context.branch_id else None,
            "metric_id": metric_id,
            "registry_version": registry.REGISTRY_VERSION,
            "period": {"since": period["since"], "until": period["until"]},
            "timezone": context.timezone_name,
            "filters": filters,
            "result": result,
            "as_of": as_of.isoformat() if as_of else None,
        }
    )
    evidence = [
        {
            "ref": ref,
            "kind": "metric_fact",
            "metric_id": metric_id,
            "source": "metric_service",
            "value": result["value"],
            "n": result["n"],
            "coverage": result["coverage"],
            "period": {"since": period["since"], "until": period["until"]},
            "timezone": context.timezone_name,
            "filters": filters,
        }
    ]
    envelope = {
        "schema_version": SCHEMA_VERSION,
        "kind": "analytics_evidence",
        "access": ACCESS,
        "risk_level": RISK_LEVEL,
        "tenant_id": context.tenant_id,
        "branch_id": str(context.branch_id) if context.branch_id else None,
        "currency": context.currency or out.get("currency"),
        "metric_id": metric_id,
        "registry_version": registry.REGISTRY_VERSION,
        "definition": {
            "name_ar": spec.name_ar,
            "definition_ar": spec.definition_ar,
            "definition_en": registry.DEFINITION_EN.get(metric_id, ""),
            "basis_ar": registry.BASIS_AR.get(metric_id, ""),
            "formula": spec.formula,
            "unit": spec.unit,
            "min_n": spec.min_n,
            "dimensions": list(spec.dimensions),
            "available": spec.available,
        },
        "period": period,
        "timezone": context.timezone_name,
        "freshness": {
            "tier": spec.freshness,
            "as_of": as_of.isoformat() if as_of else None,
            "as_of_source": as_of_source if as_of else None,
        },
        "filters": filters,
        "result": result,
        "evidence": evidence,
        "limitations": limitations,
        "findings": [],
        "recommendations": [],
        "action_proposals": [],
        "refusal": refusal,
    }
    problems = validate_evidence_envelope(envelope)
    if problems:
        raise ValueError(f"evidence envelope incomplete: {problems}")
    out["evidence_envelope"] = envelope
    return out


def validate_evidence_envelope(envelope: dict) -> list[str]:
    """Completeness + honesty check. Empty list means the envelope may ship."""
    problems: list[str] = []
    if not isinstance(envelope, dict):
        return ["envelope is not a dict"]
    for key in (
        "schema_version",
        "kind",
        "access",
        "risk_level",
        "tenant_id",
        "metric_id",
        "registry_version",
        "definition",
        "period",
        "timezone",
        "freshness",
        "filters",
        "result",
        "evidence",
        "limitations",
        "findings",
        "recommendations",
        "action_proposals",
        "refusal",
    ):
        if key not in envelope:
            problems.append(f"missing {key}")
    if problems:
        return problems
    if envelope["access"] != ACCESS or envelope["risk_level"] != RISK_LEVEL:
        problems.append("analytics evidence must stay read_only L1")
    if not str(envelope["tenant_id"] or "").strip():
        problems.append("tenant_id missing (fail closed)")
    definition = envelope["definition"] or {}
    if not definition.get("definition_ar") or not definition.get("formula"):
        problems.append("definition incomplete")
    period = envelope["period"] or {}
    since, until = _parse_moment(period.get("since")), _parse_moment(period.get("until"))
    if envelope["refusal"] is None and (since is None or until is None or since >= until):
        problems.append("period invalid on a stated result")
    if period.get("timezone") != envelope["timezone"]:
        problems.append("period timezone disagrees with envelope timezone")
    try:
        ZoneInfo(str(envelope["timezone"]))
    except Exception:
        problems.append("timezone is not a known IANA zone")
    freshness = envelope["freshness"] or {}
    if not freshness.get("tier"):
        problems.append("freshness tier missing")
    if envelope["refusal"] is None and _parse_moment(freshness.get("as_of")) is None:
        problems.append("freshness as_of missing on a stated result")
    if not isinstance(envelope["filters"], dict):
        problems.append("filters must be a dict echoing what was applied")
    elif _SERVER_SCOPE_KEYS & set(envelope["filters"]):
        problems.append("server scope keys leaked into filters")
    evidence = envelope["evidence"] or []
    refs = {entry.get("ref") for entry in evidence if isinstance(entry, dict)}
    if not evidence or None in refs:
        problems.append("evidence refs missing")
    result = envelope["result"] or {}
    if envelope["refusal"] is not None:
        if result.get("value") is not None:
            problems.append("refusal envelope still states a value")
        if envelope["findings"] or envelope["recommendations"] or envelope["action_proposals"]:
            problems.append("refusal envelope carries findings/recommendations/proposals")
    if envelope["metric_id"] in PROFIT_METRICS and result.get("value") is not None:
        coverage = _decimal(result.get("coverage"))
        if coverage is None or coverage < COST_COVERAGE_GATE_PCT:
            problems.append("profit stated without cost coverage at the gate")
    problems.extend(_separation_problems(envelope, refs))
    return problems


def _separation_problems(envelope: dict, refs: set) -> list[str]:
    """Finding != recommendation != action proposal, enforced by shape."""
    problems: list[str] = []
    for finding in envelope.get("findings") or []:
        if finding.get("kind") != "finding" or not str(finding.get("statement") or "").strip():
            problems.append("finding without kind/statement")
        if not finding.get("evidence_refs") or not set(finding["evidence_refs"]) <= refs:
            problems.append("finding cites evidence this envelope did not issue")
        if "capability" in finding or finding.get("executes"):
            problems.append("finding carries an action")
    for rec in envelope.get("recommendations") or []:
        if rec.get("kind") != "recommendation" or not str(rec.get("text") or "").strip():
            problems.append("recommendation without kind/text")
        if not rec.get("based_on_evidence") or not set(rec["based_on_evidence"]) <= refs:
            problems.append("recommendation cites evidence this envelope did not issue")
        if rec.get("executes") is not False or "capability" in rec:
            problems.append("recommendation must never execute or name a capability")
    for proposal in envelope.get("action_proposals") or []:
        if proposal.get("kind") != "action_proposal":
            problems.append("action proposal without kind")
        if not proposal.get("capability"):
            problems.append("action proposal without a capability name")
        if proposal.get("executes") is not False:
            problems.append("action proposal must not execute from analytics")
        if proposal.get("status") != "proposed_not_executed":
            problems.append("action proposal status must stay proposed_not_executed")
        if proposal.get("requires_approval") is not True:
            problems.append("action proposal must require approval")
        if not proposal.get("based_on_evidence") or not set(proposal["based_on_evidence"]) <= refs:
            problems.append("action proposal cites evidence this envelope did not issue")
    return problems


def _refs_of(envelope: dict) -> set:
    return {
        entry["ref"]
        for entry in (envelope.get("evidence") or [])
        if isinstance(entry, dict) and entry.get("ref")
    }


def _check_citations(envelope: dict, refs: list[str]) -> None:
    if envelope.get("refusal") is not None:
        raise ValueError("a refusal envelope supports no finding/recommendation/proposal")
    if not refs or not set(refs) <= _refs_of(envelope):
        raise ValueError("citations must name evidence refs this envelope issued")


def make_finding(envelope: dict, *, statement: str, evidence_refs: list[str]) -> dict:
    """A claim about what the data shows. No action, no recommendation."""
    _check_citations(envelope, evidence_refs)
    if not str(statement or "").strip():
        raise ValueError("finding statement is required")
    return {"kind": "finding", "statement": statement, "evidence_refs": list(evidence_refs)}


def make_recommendation(envelope: dict, *, text: str, based_on_evidence: list[str]) -> dict:
    """A suggestion to review. Never an action, never executed here."""
    _check_citations(envelope, based_on_evidence)
    if not str(text or "").strip():
        raise ValueError("recommendation text is required")
    return {
        "kind": "recommendation",
        "text": text,
        "based_on_evidence": list(based_on_evidence),
        "executes": False,
    }


def make_action_proposal(
    envelope: dict,
    *,
    capability: str,
    summary: str,
    based_on_evidence: list[str],
    risk_level: str = "L3",
) -> dict:
    """A proposed next step for the orchestrator/gateway. Analytics does
    not execute it, on any channel; approval is always required."""
    _check_citations(envelope, based_on_evidence)
    if not str(capability or "").strip() or not str(summary or "").strip():
        raise ValueError("action proposal needs a capability and a summary")
    if risk_level == RISK_LEVEL:
        raise ValueError("an action proposal is not an L1 read")
    return {
        "kind": "action_proposal",
        "capability": capability,
        "summary": summary,
        "based_on_evidence": list(based_on_evidence),
        "risk_level": risk_level,
        "requires_approval": True,
        "executes": False,
        "status": "proposed_not_executed",
    }


def attach_statements(
    metric_envelope: dict,
    *,
    findings: list[dict] | None = None,
    recommendations: list[dict] | None = None,
    action_proposals: list[dict] | None = None,
) -> dict:
    """Attach typed statements to a wrapped envelope, re-validating the
    separation. Returns a copy; refusal envelopes reject all three."""
    out = copy.deepcopy(metric_envelope)
    envelope = out.get("evidence_envelope")
    if not isinstance(envelope, dict):
        raise ValueError("attach_statements needs a wrapped metric envelope")
    envelope["findings"] = list(findings or [])
    envelope["recommendations"] = list(recommendations or [])
    envelope["action_proposals"] = list(action_proposals or [])
    problems = validate_evidence_envelope(envelope)
    if problems:
        raise ValueError(f"statements break the evidence envelope: {problems}")
    return out


def _is_metric_envelope(node: Any) -> bool:
    return isinstance(node, dict) and "metric_id" in node and isinstance(node.get("period"), dict)


def wrap_result(result: Any, context: EvidenceContext) -> Any:
    """Wrap every metric envelope inside a dispatch result (single
    envelope, or a dict of envelopes like top_products/channel_funnel).
    Non-metric results (list_metrics definitions) pass through copied."""
    if _is_metric_envelope(result):
        return build_evidence_envelope(result, context)
    if isinstance(result, dict):
        return {
            key: build_evidence_envelope(value, context) if _is_metric_envelope(value) else value
            for key, value in result.items()
        }
    return result


def maybe_wrap_result(
    result: Any,
    context: EvidenceContext | None,
    *,
    mode: EvidenceMode | None = None,
) -> Any:
    """Flag gate. Off/shadow return the ORIGINAL object untouched; on
    requires a context (fail closed) and returns the wrapped copy."""
    resolved = mode if mode is not None else evidence_mode()
    if resolved is EvidenceMode.OFF:
        return result
    if context is None:
        raise ValueError(
            "AI_V2_ANALYTICS_EVIDENCE is on/shadow but no server evidence "
            "context (tenant + shop timezone) was supplied — failing closed"
        )
    if resolved is EvidenceMode.SHADOW:
        try:
            wrap_result(result, context)
        except Exception as exc:  # shadow must never break the read
            logger.warning("analytics evidence shadow validation failed: %s", exc)
        return result
    return wrap_result(result, context)
