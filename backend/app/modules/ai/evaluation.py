"""§169: AI evaluation service — offline evaluation of agent/prompt versions
before rollout. Records evaluation runs, reports status, gates canary
rollout behind explicit human approval, and automates rollback when
canary metrics degrade.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.modules.ai.models import AIEvaluation

logger = logging.getLogger(__name__)

# §169: canary traffic percentages. A newly approved evaluation starts at 5%
# and ramps up over 4 steps. If canary metrics degrade, the rollback
# function drops traffic to 0% immediately.
CANARY_RAMP_STEPS = [5, 25, 50, 100]
CANARY_ROLLOUT_WINDOW_HOURS = 24  # max time to complete the ramp
CANARY_METRIC_THRESHOLD = 0.85  # min success_rate before ramp continues
#: The live-canary success rate is written ONLY by the canary monitor (see
#: :meth:`AIEvaluationService.measure_canary`). It is a measurement of real
#: deployment traffic, not a setting: a client that could PATCH it could ramp
#: an unmeasured version to full traffic by writing 1.0, which is exactly the
#: failure the metric gate exists to prevent.
CANARY_METRIC_KEY = "canary_success_rate"
#: A measured rate from fewer finished runs than this is noise, not a signal —
#: one lucky run must not ramp a canary, and one unlucky run must not roll it back.
CANARY_MIN_SAMPLE_RUNS = 5
#: How far back the monitor looks for candidate-version runs.
CANARY_MEASURE_WINDOW_DAYS = 7
#: The only evaluation statuses a client may write via PATCH. Anything else is
#: a typo or a smuggled state — the rollout label is NOT writable here at all
#: (see :meth:`AIEvaluationService.update_evaluation_status`): it is the
#: traffic input the runtime reads, so only approve/ramp/rollback may set it.
EVALUATION_STATUSES = frozenset(
    {"pending", "running", "passed", "failed", "approved", "rolled_back"}
)
#: How far below the stable baseline a candidate may fall before the
#: monitor calls it a regression (absolute success-rate points). The
#: absolute threshold alone would ramp a candidate at 0.86 over a
#: stable version running at 0.99.
CANARY_REGRESSION_MARGIN = 0.05


def canary_auto_rollback_enabled() -> bool:
    """The monitor's automation gate (default off, Batch N).

    Off: the monitor measures and reports, moving no traffic. On: it
    ramps healthy canaries and auto-rolls-back degraded/regressed
    ones. Human approve/rollback are unaffected either way.
    """
    from app.core.config import get_settings

    return bool(get_settings().ai_canary_auto_rollback)


class AIEvaluationService:
    """Service for the §169 evaluation pipeline: submit, status, approve,
    ramp canary traffic, monitor, and rollback."""

    @staticmethod
    async def submit_evaluation(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        agent_id: uuid.UUID | None = None,
        agent_version_id: uuid.UUID | None = None,
        dataset_id: str | None = None,
        results: dict | None = None,
        *,
        prompt_version: int = 1,
        status: str | None = None,
        notes: str | None = None,
    ) -> AIEvaluation:
        """Record an evaluation run for an agent/prompt version."""
        if agent_version_id is not None:
            from app.modules.ai.models import AgentVersion

            version = (
                await session.execute(
                    select(AgentVersion).where(
                        AgentVersion.tenant_id == tenant_id,
                        AgentVersion.id == agent_version_id,
                    )
                )
            ).scalar_one_or_none()
            if version is None:
                raise NotFoundError(f"agent version {agent_version_id} not found")
            if agent_id is None:
                # agent_id is NOT NULL in the schema; the version row is the
                # relationship that supplies it. An id mismatch would mean the
                # caller handed us a version belonging to a different agent.
                agent_id = version.agent_id
            elif agent_id != version.agent_id:
                raise ValidationError(f"agent {agent_id} does not own version {agent_version_id}")
        elif agent_id is None:
            raise ValidationError("agent_id is required for evaluation")
        metrics = results or {}
        if CANARY_METRIC_KEY in metrics:
            # The live-canary rate is a monitor measurement, never a submitted result: an
            # offline evaluation that smuggles it in would arm a ramp nobody measured.
            raise ValidationError(
                f"{CANARY_METRIC_KEY} is written by the canary monitor only, "
                "not by evaluation submissions"
            )
        # A verdict nobody produced is an attestation, not a measurement
        # (team3 QA P0 / team2 MED-5): stamp who produced these metrics
        # so a hand-submitted "passed" can never be mistaken for the
        # deterministic production producer's row (ai.production_eval
        # stamps its own producer + sample hash).
        metrics = dict(metrics)
        metrics.setdefault("producer", "manual_attestation")
        eval_status = status or ("passed" if metrics.get("passed") else "failed")
        evaluation = AIEvaluation(
            tenant_id=tenant_id,
            agent_id=agent_id,
            agent_version_id=agent_version_id,
            prompt_version=prompt_version,
            dataset_ref=dataset_id,
            status=eval_status,
            quality_metrics=metrics,
            rollout_status="none",
            notes=notes,
        )
        session.add(evaluation)
        await session.flush()
        return evaluation

    @staticmethod
    async def list_evaluations(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        agent_id: uuid.UUID | None = None,
        limit: int = 50,
    ) -> list[AIEvaluation]:
        """List evaluations for a tenant, optionally filtered by agent."""
        stmt = (
            select(AIEvaluation)
            .where(AIEvaluation.tenant_id == tenant_id)
            .order_by(AIEvaluation.created_at.desc())
            .limit(min(limit, 200))
        )
        if agent_id is not None:
            stmt = stmt.where(AIEvaluation.agent_id == agent_id)
        rows = (await session.execute(stmt)).scalars().all()
        return list(rows)

    @staticmethod
    async def update_evaluation_status(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        evaluation_id: uuid.UUID,
        *,
        status: str,
        quality_metrics: dict | None = None,
        rollout_status: str | None = None,
        notes: str | None = None,
    ) -> AIEvaluation:
        """Update an evaluation's status after the evaluation run completes.

        ``status`` is allowlisted and ``rollout_status`` is NOT writable here:
        the rollout label is the traffic input the runtime reads
        (``get_canary_traffic_percent`` falls back to it), so only
        ``approve_rollout`` / ``ramp_canary`` / ``rollback_canary`` may set it.
        A client that could write ``canary_100`` — or ``canary_abc``, which the
        traffic resolver used to parse with an unguarded ``int()`` — could
        promote an unmeasured version or crash the split. Refused outright,
        never silently dropped: a silent drop would read as success.
        """
        evaluation = (
            await session.execute(
                select(AIEvaluation).where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.id == evaluation_id,
                )
            )
        ).scalar_one_or_none()
        if evaluation is None:
            raise NotFoundError(f"evaluation {evaluation_id} not found")
        if status not in EVALUATION_STATUSES:
            raise ValidationError(
                f"unknown evaluation status {status!r} "
                f"(allowed: {', '.join(sorted(EVALUATION_STATUSES))})"
            )
        if rollout_status is not None:
            raise ValidationError(
                "rollout_status is written by approve/ramp/rollback only, "
                "not by PATCH — use the approve endpoint to start a canary"
            )
        evaluation.status = status
        if quality_metrics is not None:
            if CANARY_METRIC_KEY in quality_metrics:
                # M3: the canary success rate is a monitor measurement of real traffic. The
                # PATCH endpoint is settings:write, and a client that could write 1.0 here
                # could ramp an unmeasured canary to full traffic — so the key is refused
                # outright instead of silently dropped: a silent drop would read as success.
                raise ValidationError(
                    f"{CANARY_METRIC_KEY} is written by the canary monitor only "
                    "(POST /evaluations/{id}/canary-measure), not by PATCH"
                )
            evaluation.quality_metrics = quality_metrics
        if notes is not None:
            evaluation.notes = notes
        await session.flush()
        return evaluation

    @staticmethod
    async def get_evaluation_status(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        agent_version_id: uuid.UUID,
    ) -> AIEvaluation | None:
        """Return the latest evaluation for an agent version, or None.

        The route parameter is named agent_version_id but callers have always
        been able to hand it either the agent id (legacy contract) or a real
        agent_version_id, so match either column. Submitted-by-version rows
        carry agent_version_id while the agent_id column holds the parent
        agent — matching only agent_id used to make a version-only submission
        impossible to retrieve or approve.
        """
        evaluation = (
            await session.execute(
                select(AIEvaluation)
                .where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.agent_id == agent_version_id,
                )
                .order_by(AIEvaluation.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if evaluation is not None:
            return evaluation
        return (
            await session.execute(
                select(AIEvaluation)
                .where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.agent_version_id == agent_version_id,
                )
                .order_by(AIEvaluation.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def approve_rollout(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        agent_version_id: uuid.UUID,
    ) -> AIEvaluation:
        """Mark the latest evaluation as approved for canary rollout.

        §169: gating — only passed evaluations can be approved. The
        canary starts at 5% traffic; the ramp worker increases it
        over CANARY_RAMP_STEPS.
        """
        evaluation = await AIEvaluationService.get_evaluation_status(
            session, tenant_id, agent_version_id
        )
        if evaluation is None:
            raise NotFoundError(f"no evaluation found for agent {agent_version_id}")
        if evaluation.status not in ("passed", "approved"):
            raise ValidationError(
                f"cannot approve evaluation with status '{evaluation.status}' "
                f"— only passed evaluations can be approved for rollout"
            )
        # M4: one canary at a time per agent. Approving a second version while another is
        # still canarying would put two candidates on the same traffic split: the deployment
        # row holds ONE candidate_version_id, so the second approval would silently steal
        # the first canary's traffic (and its rollback would strand the second).
        other_canary = (
            await session.execute(
                select(AIEvaluation).where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.agent_id == evaluation.agent_id,
                    AIEvaluation.id != evaluation.id,
                    AIEvaluation.rollout_status.like("canary_%"),
                )
            )
        ).scalar_one_or_none()
        if other_canary is not None:
            raise ConflictError(
                f"agent {evaluation.agent_id} already has a version canarying "
                f"(evaluation {other_canary.id}, {other_canary.rollout_status}) — "
                "finish or roll back that canary before approving another version"
            )
        evaluation.status = "approved"
        evaluation.rollout_status = f"canary_{CANARY_RAMP_STEPS[0]}"

        # §169: approval must flip the ACTUAL rollout state, not just stamp a
        # status column. The runtime reads Deployment.stable_version_id and
        # Deployment.candidate_version_id to pick the version it executes
        # (AgentRuntime._resolve_agent_version) — without this upsert the
        # approval event was theater: canary_percent went live, but every
        # run still resolved agent fields from the mutable agent row.
        if evaluation.agent_version_id is not None:
            from app.modules.ai.models import AgentVersion, Deployment

            version = (
                await session.execute(
                    select(AgentVersion).where(
                        AgentVersion.tenant_id == tenant_id,
                        AgentVersion.id == evaluation.agent_version_id,
                    )
                )
            ).scalar_one_or_none()
            if version is not None:
                deployment = (
                    await session.execute(
                        select(Deployment).where(
                            Deployment.tenant_id == tenant_id,
                            Deployment.agent_id == version.agent_id,
                        )
                    )
                ).scalar_one_or_none()
                if (
                    deployment is not None
                    and deployment.stable_version_id == evaluation.agent_version_id
                ):
                    # The version publish already activated as stable (first publish auto-
                    # activates when no deployment exists), so it is serving 100% of traffic
                    # already. Stamping "canary_5" here would lie: no traffic split exists to
                    # ramp, and the runtime's canary bucket would never pick this version as a
                    # candidate. Say what is true — it is fully live — and change nothing.
                    evaluation.status = "approved"
                    evaluation.rollout_status = "rolled_out"
                    await session.flush()
                    logger.info(
                        "ai.canary_already_stable eval=%s version=%s — approved as rolled out",
                        evaluation.id,
                        version.version,
                    )
                    return evaluation
                if deployment is None:
                    deployment = Deployment(
                        tenant_id=tenant_id,
                        agent_id=version.agent_id,
                        stable_version_id=None,
                        candidate_version_id=evaluation.agent_version_id,
                        canary_percent=CANARY_RAMP_STEPS[0],
                        status="active",
                    )
                    previous = (
                        await session.execute(
                            select(AgentVersion)
                            .where(
                                AgentVersion.tenant_id == tenant_id,
                                AgentVersion.agent_id == version.agent_id,
                                AgentVersion.id != evaluation.agent_version_id,
                                AgentVersion.status == "published",
                            )
                            .order_by(
                                AgentVersion.published_at.desc().nullslast(),
                                AgentVersion.version.desc(),
                            )
                            .limit(1)
                        )
                    ).scalar_one_or_none()
                    if previous is not None:
                        deployment.stable_version_id = previous.id
                    session.add(deployment)
                else:
                    # First approval puts the version on the canary track; the
                    # ramp worker moves traffic (§169 ramp_canary). If this is
                    # already the candidate, keep the deployed split - the
                    # notification event below reflects approval once.
                    if deployment.stable_version_id != evaluation.agent_version_id:
                        deployment.candidate_version_id = evaluation.agent_version_id
                        deployment.canary_percent = CANARY_RAMP_STEPS[0]
                        deployment.status = "active"
        await session.flush()

        # §169: emit an event so the canary traffic router picks this up
        from app.core.events.writer import add_outbox_event

        await add_outbox_event(
            session,
            aggregate_type="ai_evaluation",
            aggregate_id=evaluation.id,
            event_type="ai.canary_started",
            tenant_id=tenant_id,
            payload={
                "agent_id": str(agent_version_id),
                "evaluation_id": str(evaluation.id),
                "traffic_percent": CANARY_RAMP_STEPS[0],
            },
            # Literal: AIEvaluation has no version column (no VersionMixin on
            # the model), so there is no aggregate version source to read.
            aggregate_version=1,
        )
        return evaluation

    @staticmethod
    async def measure_canary(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        evaluation_id: uuid.UUID,
    ) -> AIEvaluation:
        """The canary monitor's write (H1): measure the candidate version's real success rate.

        The rate comes from finished ``agent_runs`` for the candidate version in the last
        ``CANARY_MEASURE_WINDOW_DAYS`` days — ``succeeded`` over finished (succeeded +
        failed + timeout). Running, cancelled and WAITING_APPROVAL runs are not outcomes
        yet and are excluded. Below ``CANARY_MIN_SAMPLE_RUNS`` finished runs the monitor
        refuses to write: a rate from one lucky run is noise, and writing it would arm a
        ramp nobody actually measured. This is the ONLY writer of
        ``canary_success_rate`` — the PATCH and submit paths refuse the key (M3) — and
        it never restores a default: no measurement means no write, and ``ramp_canary``
        keeps refusing until one exists.
        """
        evaluation = (
            await session.execute(
                select(AIEvaluation).where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.id == evaluation_id,
                )
            )
        ).scalar_one_or_none()
        if evaluation is None:
            raise NotFoundError(f"evaluation {evaluation_id} not found")
        if evaluation.agent_version_id is None:
            raise ConflictError(
                f"evaluation {evaluation_id} names no agent version — nothing to measure"
            )
        # The rate is a canary measurement: measuring a rolled-out, rolled-back
        # or never-approved evaluation would write a rate nothing consumes and
        # confuse "measured" with "live". The monitor only sweeps canarying
        # evaluations (run_canary_monitor), and this manual endpoint matches it.
        if not (evaluation.rollout_status or "").startswith("canary_"):
            raise ConflictError(
                f"evaluation {evaluation_id} is not in canary rollout "
                f"(rollout_status={evaluation.rollout_status!r}) — nothing to measure"
            )
        from app.modules.ai.models import AgentRun

        window_start = datetime.now(UTC) - timedelta(days=CANARY_MEASURE_WINDOW_DAYS)
        counts = dict(
            (
                await session.execute(
                    select(AgentRun.status, func.count())
                    .where(
                        AgentRun.tenant_id == tenant_id,
                        AgentRun.agent_version_id == evaluation.agent_version_id,
                        AgentRun.created_at >= window_start,
                        AgentRun.status.in_(("succeeded", "failed", "timeout")),
                    )
                    .group_by(AgentRun.status)
                )
            ).all()
        )
        finished = sum(counts.values())
        if finished < CANARY_MIN_SAMPLE_RUNS:
            raise ConflictError(
                f"evaluation {evaluation_id} has only {finished} finished canary runs "
                f"in {CANARY_MEASURE_WINDOW_DAYS} days "
                f"(need {CANARY_MIN_SAMPLE_RUNS}) — not measured yet"
            )
        success_rate = counts.get("succeeded", 0) / finished
        metrics = dict(evaluation.quality_metrics or {})
        metrics[CANARY_METRIC_KEY] = success_rate
        metrics["canary_sample_runs"] = finished
        metrics["canary_measured_at"] = datetime.now(UTC).isoformat()
        # Shadow comparison (Batch N): the stable version's rate over
        # the same window, measured the same way, so ramp/rollback can
        # judge regression against what traffic gets today — not only
        # against the absolute threshold. Below the sample floor the
        # baseline is recorded as absent, never as a noisy number.
        from app.modules.ai.models import Deployment

        deployment = (
            await session.execute(
                select(Deployment).where(
                    Deployment.tenant_id == tenant_id,
                    Deployment.agent_id == evaluation.agent_id,
                )
            )
        ).scalar_one_or_none()
        stable_id = deployment.stable_version_id if deployment else None
        if stable_id is not None and stable_id != evaluation.agent_version_id:
            stable_counts = dict(
                (
                    await session.execute(
                        select(AgentRun.status, func.count())
                        .where(
                            AgentRun.tenant_id == tenant_id,
                            AgentRun.agent_version_id == stable_id,
                            AgentRun.created_at >= window_start,
                            AgentRun.status.in_(("succeeded", "failed", "timeout")),
                        )
                        .group_by(AgentRun.status)
                    )
                ).all()
            )
            stable_finished = sum(stable_counts.values())
            if stable_finished >= CANARY_MIN_SAMPLE_RUNS:
                metrics["canary_stable_success_rate"] = (
                    stable_counts.get("succeeded", 0) / stable_finished
                )
                metrics["canary_stable_sample_runs"] = stable_finished
            else:
                metrics.pop("canary_stable_success_rate", None)
                metrics.pop("canary_stable_sample_runs", None)
        evaluation.quality_metrics = metrics
        await session.flush()
        logger.info(
            "ai.canary_measured eval=%s version=%s rate=%.3f sample=%d",
            evaluation_id,
            evaluation.agent_version_id,
            success_rate,
            finished,
        )
        return evaluation

    @staticmethod
    async def run_canary_monitor(
        session: AsyncSession,
        tenant_id: uuid.UUID,
    ) -> list[dict]:
        """One monitor pass over every canarying evaluation of this tenant (H1).

        Measure, then ramp (or roll back on a degraded rate) — the periodic job's entry
        point. A canary with too few runs to measure is left exactly where it is and
        reported as ``unmeasured``: the monitor never invents a rate to unstick it.
        A canary whose rate WAS measured but whose ramp was refused (unknown step,
        unreadable label) is reported as ``measure_ok_ramp_refused`` with the
        measured rate, so it is never confused with one that was never measured.
        Returns one outcome per canary seen, so the caller (a scheduler, or the
        manual endpoint) can log what moved and what did not.
        """
        canaries = list(
            (
                await session.execute(
                    select(AIEvaluation).where(
                        AIEvaluation.tenant_id == tenant_id,
                        AIEvaluation.rollout_status.like("canary_%"),
                    )
                )
            ).scalars()
        )
        outcomes: list[dict] = []
        for evaluation in canaries:
            measured = None
            try:
                measured = await AIEvaluationService.measure_canary(
                    session, tenant_id, evaluation.id
                )
                if not canary_auto_rollback_enabled():
                    # Default off (Batch N): measure and report what the
                    # automation WOULD do; move no traffic. A human can
                    # still ramp/roll back explicitly.
                    metrics = measured.quality_metrics or {}
                    rate = metrics.get(CANARY_METRIC_KEY)
                    stable = metrics.get("canary_stable_success_rate")
                    would = "ramp"
                    if rate is not None and (
                        rate < CANARY_METRIC_THRESHOLD
                        or (stable is not None and rate < stable - CANARY_REGRESSION_MARGIN)
                    ):
                        would = "rollback"
                    outcomes.append(
                        {
                            "evaluation_id": str(evaluation.id),
                            "outcome": "measured_auto_off",
                            "would": would,
                            "success_rate": rate,
                            "stable_success_rate": stable,
                        }
                    )
                    continue
                ramped = await AIEvaluationService.ramp_canary(session, tenant_id, evaluation.id)
                outcomes.append(
                    {
                        "evaluation_id": str(evaluation.id),
                        "outcome": ramped.rollout_status,
                        "success_rate": (measured.quality_metrics or {}).get(CANARY_METRIC_KEY),
                    }
                )
            except ConflictError as exc:
                outcome: dict = {
                    "evaluation_id": str(evaluation.id),
                    "outcome": "unmeasured",
                    "error": str(exc),
                }
                if measured is not None:
                    # The rate WAS just written by measure_canary; only the
                    # ramp refused it (unknown step, unreadable label) — say
                    # so instead of "unmeasured", which claims no rate exists.
                    outcome["outcome"] = "measure_ok_ramp_refused"
                    outcome["success_rate"] = (measured.quality_metrics or {}).get(
                        CANARY_METRIC_KEY
                    )
                outcomes.append(outcome)
                logger.info("ai.canary_monitor_skipped eval=%s reason=%s", evaluation.id, exc)
        return outcomes

    @staticmethod
    async def ramp_canary(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        evaluation_id: uuid.UUID,
    ) -> AIEvaluation:
        """§169: ramp canary traffic to the next step.

        Called by the canary monitor worker. Checks canary metrics first;
        if success_rate < CANARY_METRIC_THRESHOLD, rolls back instead.
        """
        evaluation = (
            await session.execute(
                select(AIEvaluation).where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.id == evaluation_id,
                )
            )
        ).scalar_one_or_none()
        if evaluation is None:
            raise NotFoundError(f"evaluation {evaluation_id} not found")

        if evaluation.rollout_status is None or not evaluation.rollout_status.startswith("canary_"):
            raise ConflictError(
                f"evaluation {evaluation_id} is not in canary rollout "
                f"(status={evaluation.rollout_status})"
            )

        # §169: check canary metrics before ramping. A missing metric is NOT a healthy canary:
        # the old default of 1.0 read "no measurement" as "perfect" and ramped an unevaluated
        # version to full traffic — the exact failure a metric gate exists to prevent (Flagger /
        # Argo Rollouts both refuse to advance a step whose analysis has no metric result).
        # Refuse to ramp until the canary monitor has actually written a success rate.
        metrics = evaluation.quality_metrics or {}
        raw_rate = metrics.get("canary_success_rate")
        if raw_rate is None:
            raise ConflictError(
                f"evaluation {evaluation_id} has no canary_success_rate metric — "
                "cannot ramp a canary nobody measured"
            )
        try:
            success_rate = float(raw_rate)
        except (TypeError, ValueError) as err:
            raise ConflictError(
                f"evaluation {evaluation_id} has an unreadable canary_success_rate "
                f"({raw_rate!r}) — cannot ramp a canary nobody measured"
            ) from err
        # M6: a NaN, an infinity, or a rate outside [0, 1] is not a measurement — it is a
        # corrupt metric, and ramping on it would promote (or roll back) on nonsense.
        if math.isnan(success_rate) or math.isinf(success_rate) or not 0.0 <= success_rate <= 1.0:
            raise ConflictError(
                f"evaluation {evaluation_id} has an out-of-range canary_success_rate "
                f"({raw_rate!r}) — cannot ramp on a corrupt metric"
            )
        if success_rate < CANARY_METRIC_THRESHOLD:
            logger.warning(
                "ai.canary_metric_degraded eval=%s success_rate=%.2f threshold=%.2f — rolling back",
                evaluation_id,
                success_rate,
                CANARY_METRIC_THRESHOLD,
            )
            return await AIEvaluationService.rollback_canary(
                session, tenant_id, evaluation_id, reason="metric_degradation"
            )
        # Regression against the stable baseline (Batch N): above the
        # absolute threshold is not healthy if stable runs far better.
        raw_stable = metrics.get("canary_stable_success_rate")
        try:
            stable_rate = float(raw_stable) if raw_stable is not None else None
        except (TypeError, ValueError):
            stable_rate = None
        if (
            stable_rate is not None
            and 0.0 <= stable_rate <= 1.0
            and success_rate < stable_rate - CANARY_REGRESSION_MARGIN
        ):
            logger.warning(
                "ai.canary_regressed eval=%s rate=%.2f stable=%.2f — rolling back",
                evaluation_id,
                success_rate,
                stable_rate,
            )
            return await AIEvaluationService.rollback_canary(
                session, tenant_id, evaluation_id, reason="stable_regression"
            )

        # Determine current step and ramp to next. The parse is guarded the
        # same way get_canary_traffic_percent defends its own: a row written
        # before the PATCH guard — e.g. ``canary_abc`` — must read as a
        # ConflictError the monitor records as skipped, never as a ValueError
        # that aborts the whole tenant pass (and burns the job's retries).
        try:
            current_pct = int(evaluation.rollout_status.split("_")[1])
        except (IndexError, ValueError) as err:
            raise ConflictError(
                f"evaluation {evaluation_id} has an unreadable canary rollout label "
                f"({evaluation.rollout_status!r}) — cannot ramp"
            ) from err
        try:
            current_idx = CANARY_RAMP_STEPS.index(current_pct)
        except ValueError as err:
            raise ConflictError(f"unknown canary percentage: {current_pct}") from err

        if current_idx >= len(CANARY_RAMP_STEPS) - 1:
            # Already at 100% — promote to fully rolled out.
            evaluation.rollout_status = "rolled_out"
            if evaluation.agent_version_id is not None:
                from app.modules.ai.models import AgentVersion, Deployment

                version = (
                    await session.execute(
                        select(AgentVersion).where(
                            AgentVersion.tenant_id == tenant_id,
                            AgentVersion.id == evaluation.agent_version_id,
                        )
                    )
                ).scalar_one_or_none()
                if version is not None:
                    deployment = (
                        await session.execute(
                            select(Deployment).where(
                                Deployment.tenant_id == tenant_id,
                                Deployment.agent_id == version.agent_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if deployment is not None:
                        deployment.stable_version_id = evaluation.agent_version_id
                        deployment.candidate_version_id = None
                        deployment.canary_percent = 0
                        deployment.status = "fully_rollout"
            await session.flush()
            return evaluation

        next_pct = CANARY_RAMP_STEPS[current_idx + 1]
        evaluation.rollout_status = f"canary_{next_pct}"

        # §169: the ramp must move the DEPLOYMENT traffic, not just a status
        # string. get_canary_traffic_percent in the runtime reads the rollout
        # status today, but the deployment row is what _resolve_agent_version
        # consults when picking stable vs candidate — keep both in step.
        if evaluation.agent_version_id is not None:
            from app.modules.ai.models import AgentVersion, Deployment

            version = (
                await session.execute(
                    select(AgentVersion).where(
                        AgentVersion.tenant_id == tenant_id,
                        AgentVersion.id == evaluation.agent_version_id,
                    )
                )
            ).scalar_one_or_none()
            if version is not None:
                deployment = (
                    await session.execute(
                        select(Deployment).where(
                            Deployment.tenant_id == tenant_id,
                            Deployment.agent_id == version.agent_id,
                        )
                    )
                ).scalar_one_or_none()
                if deployment is not None:
                    deployment.candidate_version_id = evaluation.agent_version_id
                    deployment.canary_percent = next_pct
                    deployment.status = "active"
                    if next_pct >= 100:
                        # Full rollout: promote the candidate to stable.
                        deployment.stable_version_id = evaluation.agent_version_id
                        deployment.candidate_version_id = None
                        deployment.canary_percent = 0
                        deployment.status = "fully_rollout"
        await session.flush()

        logger.info(
            "ai.canary_ramped eval=%s from=%d%% to=%d%%",
            evaluation_id,
            current_pct,
            next_pct,
        )
        return evaluation

    @staticmethod
    async def rollback_canary(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        evaluation_id: uuid.UUID,
        *,
        reason: str = "manual",
    ) -> AIEvaluation:
        """§169: immediately drop canary traffic to 0% and mark as rolled back.

        The agent version is reverted to the previous known-good version.
        The canary traffic router stops sending traffic to this version.
        """
        evaluation = (
            await session.execute(
                select(AIEvaluation).where(
                    AIEvaluation.tenant_id == tenant_id,
                    AIEvaluation.id == evaluation_id,
                )
            )
        ).scalar_one_or_none()
        if evaluation is None:
            raise NotFoundError(f"evaluation {evaluation_id} not found")

        evaluation.rollout_status = "rolled_back"

        if evaluation.agent_version_id is not None:
            from app.modules.ai.models import AgentVersion, Deployment

            version = (
                await session.execute(
                    select(AgentVersion).where(
                        AgentVersion.tenant_id == tenant_id,
                        AgentVersion.id == evaluation.agent_version_id,
                    )
                )
            ).scalar_one_or_none()
            if version is not None:
                deployment = (
                    await session.execute(
                        select(Deployment).where(
                            Deployment.tenant_id == tenant_id,
                            Deployment.agent_id == version.agent_id,
                        )
                    )
                ).scalar_one_or_none()
                if deployment is not None:
                    deployment.candidate_version_id = None
                    deployment.canary_percent = 0
                    deployment.status = "rolled_back"
        await session.flush()

        # §169: emit rollback event so the traffic router drops this version
        from app.core.events.writer import add_outbox_event

        await add_outbox_event(
            session,
            aggregate_type="ai_evaluation",
            aggregate_id=evaluation.id,
            event_type="ai.canary_rolled_back",
            tenant_id=tenant_id,
            payload={
                "agent_id": str(evaluation.agent_id),
                "evaluation_id": str(evaluation_id),
                "reason": reason,
            },
            # Literal: AIEvaluation has no version column (no VersionMixin on
            # the model), so there is no aggregate version source to read.
            aggregate_version=1,
        )

        logger.info(
            "ai.canary_rolled_back eval=%s reason=%s",
            evaluation_id,
            reason,
        )
        return evaluation

    @staticmethod
    async def get_canary_traffic_percent(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        agent_id: uuid.UUID,
    ) -> int:
        """§169: return the current canary traffic percentage for an agent.

        The AI runtime calls this to decide whether to use the canary
        version or the stable version for a given run. The deployment row is the
        source of truth for the actual split in-flight, while the evaluation's
        rollout_status remains the durable audit trail.
        """
        from app.modules.ai.models import Deployment

        deployment = (
            await session.execute(
                select(Deployment).where(
                    Deployment.tenant_id == tenant_id,
                    Deployment.agent_id == agent_id,
                )
            )
        ).scalar_one_or_none()
        if deployment is not None:
            if deployment.status == "fully_rollout":
                return 100
            if deployment.canary_percent > 0:
                return int(deployment.canary_percent)
            if deployment.candidate_version_id is None and deployment.stable_version_id is not None:
                return 0

        evaluation = await AIEvaluationService.get_evaluation_status(session, tenant_id, agent_id)
        if evaluation is None or evaluation.rollout_status is None:
            return 0
        if evaluation.rollout_status.startswith("canary_"):
            # Defense in depth: rollout_status is no longer client-writable
            # (update_evaluation_status refuses it), but a row written before
            # that guard — e.g. ``canary_abc`` — must not crash the split.
            # An unreadable label reads as 0% (no canary traffic), never as a
            # ramp.
            try:
                return int(evaluation.rollout_status.split("_")[1])
            except (IndexError, ValueError):
                logger.warning(
                    "ai.canary_label_unreadable eval=%s rollout_status=%r — treating as 0%%",
                    evaluation.id,
                    evaluation.rollout_status,
                )
                return 0
        if evaluation.rollout_status == "rolled_out":
            return 100
        return 0  # rolled_back or none


def _evaluation_out(ev: AIEvaluation) -> dict:
    return {
        "id": str(ev.id),
        "agent_id": str(ev.agent_id),
        "status": ev.status,
        "rollout_status": ev.rollout_status,
        "quality_metrics": ev.quality_metrics,
        "dataset_ref": ev.dataset_ref,
        "created_at": ev.created_at.isoformat() if ev.created_at else None,
    }
