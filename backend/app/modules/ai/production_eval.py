"""Production evaluation producer — deterministic graders over real runs.

The §169 evaluation service recorded verdicts nobody produced (team3
QA P0): ``submit_evaluation`` was reachable only with client-supplied
metrics, so a "passed" row was an attestation, not a measurement. This
module is the missing producer, and it spends no model budget: it
grades FINISHED production runs with the same deterministic checks the
golden suite's graders apply — a rule is free, instant, and never has
a bad day.

Checks per finished run (succeeded/failed/timeout in the window):

- ``run_failed`` — the run itself failed or timed out.
- ``empty_reply`` — succeeded with no reply content and no handover:
  the customer got silence dressed as success.
- ``ungrounded_number`` — a numeral in the reply (digits, Arabic-Indic,
  or spelled Arabic/English) that appears in no successful tool result
  and not in the customer's own message. This is the production twin
  of the golden graders' numbers check.
- ``tool_error_ignored`` — every tool call errored yet the run still
  "succeeded" with a substantive reply: it answered without evidence.

The verdict row it submits carries ``producer`` +
``dataset_ref="production-deterministic:<window>d"`` and a content
hash of the graded sample, so a measured pass is distinguishable from
a manual attestation forever (``submit_evaluation`` stamps the latter).
A sample below ``MIN_SAMPLE_RUNS`` is reported, never passed: five
lucky runs are noise, the same rule the canary monitor applies.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai.models import AgentRun

logger = logging.getLogger(__name__)

PRODUCER = "production_deterministic_graders"
MIN_SAMPLE_RUNS = 5
#: A production verdict passes only when at most this share of graded
#: runs carries a finding. Stricter than the canary's 0.85 success
#: rate on purpose: these findings are customer-visible defects, not
#: run-status noise.
MAX_FINDING_RATE = 0.10

_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _canonical(raw: str) -> str:
    try:
        value = Decimal(raw)
    except Exception:
        return raw
    return format(value.normalize(), "f") if value == value.to_integral_value() else str(value)


def numerals_in(text_value: str) -> set[str]:
    """Every numeral a text asserts: digits (Arabic-Indic folded,
    thousands separators joined) plus spelled Arabic/English values."""
    if not text_value:
        return set()
    folded = text_value.translate(_ARABIC_INDIC)
    folded = re.sub(r"(\d),(\d{3}\b)", r"\1\2", folded)
    folded = re.sub(r"(\d),(\d{3}\b)", r"\1\2", folded)
    out = {_canonical(raw) for raw in _NUM.findall(folded)}
    from app.modules.ai.arabic_numbers import spelled_values
    from app.modules.ai.english_numbers import english_values

    for value in spelled_values(text_value) + english_values(text_value):
        out.add(_canonical(str(value)))
    return out


def grade_run(
    *,
    status: str,
    reply: str,
    handed_over: bool,
    tool_statuses: list[str],
    grounded_numerals: set[str],
) -> list[str]:
    """Deterministic findings for one finished run. Pure."""
    findings: list[str] = []
    if status in ("failed", "timeout"):
        findings.append("run_failed")
        return findings
    if status != "succeeded":
        return findings
    reply = (reply or "").strip()
    if not reply and not handed_over:
        findings.append("empty_reply")
        return findings
    if tool_statuses and all(s != "ok" for s in tool_statuses) and len(reply) >= 40:
        findings.append("tool_error_ignored")
    ungrounded = numerals_in(reply) - grounded_numerals
    # Small counts (1-3) are ordinary language ("عندك اختيارين" aside,
    # "خطوتين" style enumerations and list markers), not price/stock
    # claims; the golden graders make the same allowance through
    # tool/customer numerals, production has no case fixture to lean on.
    ungrounded = {n for n in ungrounded if _canonical(n) not in {"1", "2", "3"}}
    if ungrounded:
        findings.append("ungrounded_number")
    return findings


async def _grounded_numerals(
    session: AsyncSession, tenant_id: uuid.UUID, run: AgentRun
) -> tuple[set[str], list[str]]:
    """Numerals the run was entitled to say: successful tool results
    plus the customer's own words in the run input."""
    rows = (
        (
            await session.execute(
                text(
                    "SELECT status, result FROM tool_calls "
                    "WHERE tenant_id = :t AND run_id = :r ORDER BY created_at LIMIT 50"
                ),
                {"t": str(tenant_id), "r": str(run.id)},
            )
        )
        .mappings()
        .all()
    )
    grounded: set[str] = set()
    statuses: list[str] = []
    for row in rows:
        statuses.append(row["status"])
        if row["status"] == "ok" and row["result"] is not None:
            grounded |= numerals_in(json.dumps(row["result"], ensure_ascii=False, default=str))
    # Only the customer's own message grounds an echo. The rest of
    # run.input is metadata (UUIDs, version numbers, canary percent) —
    # grounding on it would let digit runs inside a UUID "prove" an
    # invented price.
    customer_message = ""
    if isinstance(run.input, dict):
        customer_message = str(run.input.get("message") or "")
    grounded |= numerals_in(customer_message)
    return grounded, statuses


async def produce_production_evaluations(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    days: int = 7,
    limit: int = 500,
) -> list[dict]:
    """Grade recent finished runs per agent and submit one measured
    evaluation row per agent with a big enough sample.

    Returns one outcome per agent seen — including ``insufficient_sample``
    agents, for whom NO row is written: an unmeasured agent must not
    acquire a passing evaluation by being quiet.
    """
    from app.modules.ai.evaluation import AIEvaluationService

    days = max(1, min(days, 90))
    since = datetime.now(UTC) - timedelta(days=days)
    runs = list(
        (
            await session.execute(
                select(AgentRun)
                .where(
                    AgentRun.tenant_id == tenant_id,
                    AgentRun.created_at >= since,
                    AgentRun.status.in_(("succeeded", "failed", "timeout")),
                )
                .order_by(AgentRun.created_at.desc())
                .limit(max(1, min(limit, 2000)))
            )
        ).scalars()
    )
    handed_over_runs = {
        row
        for row in (
            await session.execute(
                text(
                    "SELECT DISTINCT run_id FROM ai_handovers "
                    "WHERE tenant_id = :t AND run_id IS NOT NULL AND created_at >= :since"
                ),
                {"t": str(tenant_id), "since": since},
            )
        ).scalars()
    }

    by_agent: dict[uuid.UUID, list[AgentRun]] = {}
    for run in runs:
        by_agent.setdefault(run.agent_id, []).append(run)

    outcomes: list[dict] = []
    for agent_id, agent_runs in by_agent.items():
        if len(agent_runs) < MIN_SAMPLE_RUNS:
            outcomes.append(
                {
                    "agent_id": str(agent_id),
                    "outcome": "insufficient_sample",
                    "sample_runs": len(agent_runs),
                }
            )
            continue
        finding_counts: Counter[str] = Counter()
        runs_with_findings = 0
        sample_ids: list[str] = []
        for run in agent_runs:
            grounded, tool_statuses = await _grounded_numerals(session, tenant_id, run)
            reply = ""
            if isinstance(run.output, dict):
                reply = str(run.output.get("content") or "")
            findings = grade_run(
                status=run.status,
                reply=reply,
                handed_over=run.id in handed_over_runs,
                tool_statuses=tool_statuses,
                grounded_numerals=grounded,
            )
            sample_ids.append(str(run.id))
            if findings:
                runs_with_findings += 1
                finding_counts.update(findings)
        finding_rate = runs_with_findings / len(agent_runs)
        passed = finding_rate <= MAX_FINDING_RATE
        sample_hash = hashlib.sha256(json.dumps(sorted(sample_ids)).encode()).hexdigest()[:16]
        # The daily job re-grades an overlapping window: the identical
        # sample must not mint a fresh evaluation row every day.
        latest = await AIEvaluationService.get_evaluation_status(session, tenant_id, agent_id)
        if (
            latest is not None
            and (latest.quality_metrics or {}).get("producer") == PRODUCER
            and (latest.quality_metrics or {}).get("sample_hash") == sample_hash
        ):
            outcomes.append(
                {
                    "agent_id": str(agent_id),
                    "outcome": "unchanged_sample",
                    "evaluation_id": str(latest.id),
                    "sample_runs": len(agent_runs),
                }
            )
            continue
        evaluation = await AIEvaluationService.submit_evaluation(
            session,
            tenant_id,
            agent_id=agent_id,
            dataset_id=f"production-deterministic:{days}d",
            results={
                "passed": passed,
                "producer": PRODUCER,
                "sample_runs": len(agent_runs),
                "runs_with_findings": runs_with_findings,
                "finding_rate": round(finding_rate, 4),
                "findings": dict(finding_counts),
                "sample_hash": sample_hash,
                "window_days": days,
                "graded_at": datetime.now(UTC).isoformat(),
            },
            notes="deterministic graders over finished production runs; no model spend",
        )
        outcomes.append(
            {
                "agent_id": str(agent_id),
                "outcome": evaluation.status,
                "evaluation_id": str(evaluation.id),
                "sample_runs": len(agent_runs),
                "finding_rate": round(finding_rate, 4),
                "findings": dict(finding_counts),
            }
        )
        logger.info(
            "ai.production_eval tenant=%s agent=%s sample=%d finding_rate=%.3f passed=%s",
            tenant_id,
            agent_id,
            len(agent_runs),
            finding_rate,
            passed,
        )
    return outcomes
