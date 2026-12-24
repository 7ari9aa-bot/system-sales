"""Spec §175 Phase 5 — Journey execution engine.

A Journey is a multi-step customer lifecycle automation: a customer
enters a journey, steps execute (DELAY → MESSAGE → CONDITION → AI_ACTION),
and the state machine advances. Delays use the durable scheduler (§154)
so a restart does not lose pending steps.

Design rules:
- Messages dispatch via ConversationService + outbox (never direct send),
  through the same marketing-consent door as campaigns
- A CONDITION step honours its expression (batch K): a segment-DSL object
  evaluated for the run's customer, or the literals "true"/"false".
  Anything else is refused at creation and fails the run — never the
  old silent always-true branch.
- Creation validates every step (batch K): unknown step types, bad
  branch indexes, and message templates that are missing / unapproved /
  non-marketing / variable-mismatched are refused at setup, the same
  governance the blast preview applies, instead of failing per customer.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, select, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.errors import NotFoundError, ValidationError
from app.core.events.writer import add_outbox_event
from app.core.ids import uuid7
from app.core.model_kit import TenantMixin, TimestampMixin, WorkspaceScopeMixin

logger = logging.getLogger(__name__)


class JourneyStepType(StrEnum):
    DELAY = "delay"
    MESSAGE = "message"
    CONDITION = "condition"
    AI_ACTION = "ai_action"
    WEBHOOK = "webhook"
    END = "end"


class JourneyRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_DELAY = "waiting_delay"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Journey(TenantMixin, TimestampMixin, WorkspaceScopeMixin, Base):
    """A reusable customer journey definition."""

    __tablename__ = "journeys"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    # Entry trigger: {event, filters} — e.g. {event: "customer.created"}
    trigger: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # Steps: [{step_index, step_type, config, next_step_index}]
    steps: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # allowed: draft | active | paused | archived
    status: Mapped[str] = mapped_column(String(15), server_default="draft")

    __table_args__ = (Index("ix_journeys_tenant_status", "tenant_id", "status"),)


class JourneyRun(TenantMixin, TimestampMixin, Base):
    """One customer's execution of a journey — the state machine instance."""

    __tablename__ = "journey_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    journey_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journeys.id", ondelete="CASCADE")
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id", ondelete="CASCADE")
    )
    current_step: Mapped[int] = mapped_column(Integer, server_default="0")
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Execution context: variables, results from previous steps
    context: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    last_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_journey_runs_tenant_status", "tenant_id", "status"),
        Index("ix_journey_runs_tenant_customer", "tenant_id", "customer_id"),
    )


class JourneyExecutionService:
    """§175: Journey execution state machine.

    Each step type has a handler. Delays schedule a ScheduledJob; on
    completion the scheduler re-enters process_step.
    """

    @staticmethod
    async def create_journey(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        name: str,
        description: str | None = None,
        trigger: dict | None = None,
        steps: list | None = None,
        status: str = "draft",
    ) -> Journey:
        """Create a journey definition — the route that never existed
        (batch K): journeys could be started by id but never created
        through the API, so the table was only reachable by seed/SQL.
        Every step is validated before anything is stored."""
        if status not in ("draft", "active", "paused", "archived"):
            raise ValidationError(f"unknown journey status: {status!r}")
        if not isinstance(steps, list) or not steps:
            raise ValidationError("a journey needs at least one step")
        if len(steps) > 50:
            raise ValidationError("a journey may have at most 50 steps")
        if trigger is not None and not isinstance(trigger, dict):
            raise ValidationError("journey trigger must be an object")
        normalized = []
        for index, step in enumerate(steps):
            normalized.append(
                await JourneyExecutionService._validated_step(
                    session, tenant_id, step, index=index, total=len(steps)
                )
            )
        journey = Journey(
            tenant_id=tenant_id,
            name=name.strip(),
            description=description,
            trigger=trigger or {},
            steps=normalized,
            status=status,
        )
        session.add(journey)
        await session.flush()
        await add_outbox_event(
            session,
            event_type="journey.created",
            aggregate_type="journey",
            aggregate_id=journey.id,
            tenant_id=tenant_id,
            payload={"name": journey.name, "status": status, "steps": len(normalized)},
        )
        return journey

    @staticmethod
    async def _validated_step(session, tenant_id, step, *, index: int, total: int) -> dict:
        if not isinstance(step, dict):
            raise ValidationError(f"journey step {index} must be an object")
        step_type = str(step.get("type", step.get("step_type", ""))).strip().lower()
        config = step.get("config") or {}
        if not isinstance(config, dict):
            raise ValidationError(f"journey step {index} config must be an object")
        if step_type == JourneyStepType.DELAY.value:
            try:
                minutes = int(config.get("minutes", config.get("delay_minutes", 5)))
            except (TypeError, ValueError):
                raise ValidationError(
                    f"journey step {index}: delay minutes must be a number"
                ) from None
            if not 0 <= minutes <= 60 * 24 * 90:
                raise ValidationError(f"journey step {index}: delay minutes out of range")
            config = {**config, "minutes": minutes}
        elif step_type == JourneyStepType.MESSAGE.value:
            config = await JourneyExecutionService._validated_message_step(
                session, tenant_id, config, index=index
            )
        elif step_type == JourneyStepType.CONDITION.value:
            expression = config.get("expression", "true")
            JourneyExecutionService._validate_expression(expression, index=index)
            for label in ("true_step_index", "false_step_index"):
                target = config.get(label, index + 1)
                if not isinstance(target, int) or not 0 <= target <= total:
                    raise ValidationError(
                        f"journey step {index}: {label} must be 0..{total}, got {target!r}"
                    )
                config = {**config, label: target}
            config = {**config, "expression": expression}
        elif step_type == JourneyStepType.AI_ACTION.value:
            if config.get("action", "tag") != "tag":
                raise ValidationError(
                    f"journey step {index}: unsupported ai_action "
                    f"{config.get('action')!r} (only 'tag' is wired)"
                )
        elif step_type == JourneyStepType.END.value:
            pass
        elif step_type == JourneyStepType.WEBHOOK.value:
            raise ValidationError(
                f"journey step {index}: webhook steps are not wired; "
                "refusing to store a step that would silently do nothing"
            )
        else:
            raise ValidationError(f"journey step {index}: unknown step type {step_type!r}")
        return {"step_index": index, "type": step_type, "config": config}

    @staticmethod
    def _validate_expression(expression, *, index: int) -> None:
        if isinstance(expression, dict):
            from app.modules.marketing.audience import validate_expression

            validate_expression(expression)
            return
        if isinstance(expression, str) and expression.strip().lower() in ("true", "false"):
            return
        raise ValidationError(
            f"journey step {index}: condition expression must be a segment-DSL "
            "object or 'true'/'false'"
        )

    @staticmethod
    async def _validated_message_step(session, tenant_id, config: dict, *, index: int) -> dict:
        body = str(config.get("body") or "")
        template = str(config.get("template") or "").strip() or None
        if not body.strip() and not template:
            raise ValidationError(f"journey step {index}: message needs a body or a template")
        channel = str(config.get("channel") or "whatsapp").strip().lower()
        from app.modules.marketing.campaign import CAMPAIGN_CHANNELS, CampaignExecutionService

        if channel not in CAMPAIGN_CHANNELS:
            raise ValidationError(f"journey step {index}: unknown channel {channel!r}")
        variables = config.get("template_variables") or {}
        if not isinstance(variables, dict):
            raise ValidationError(f"journey step {index}: template_variables must be an object")
        clean = {str(k): str(v).strip() for k, v in variables.items()}
        if any(not v for v in clean.values()):
            raise ValidationError(f"journey step {index}: template variable values cannot be empty")
        config = {
            **config,
            "body": body,
            "template": template,
            "template_language": str(config.get("template_language") or "ar"),
            "template_variables": clean,
            "channel": channel,
        }
        if template:
            # Same governance as blast preview, at journey setup time.
            state = await CampaignExecutionService._template_state(
                session,
                tenant_id,
                {"template": template, "template_language": config["template_language"]},
            )
            if not state["exists"]:
                raise ValidationError(f"journey step {index}: template {template!r} does not exist")
            if not state["approved"]:
                raise ValidationError(
                    f"journey step {index}: template {template!r} is "
                    f"{state['status']}, not approved"
                )
            if state["category"] and str(state["category"]).upper() != "MARKETING":
                raise ValidationError(
                    f"journey step {index}: template {template!r} is "
                    f"{state['category']}, not a MARKETING template"
                )
            config["template_body_params"] = CampaignExecutionService._ordered_template_params(
                {"template": template, "template_variables": clean}, state
            )
        elif clean:
            raise ValidationError(f"journey step {index}: template_variables need a template")
        return config

    @staticmethod
    async def start_journey(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        *,
        journey_id: uuid.UUID,
        customer_id: uuid.UUID,
    ) -> JourneyRun:
        journey = (
            await session.execute(
                select(Journey).where(
                    Journey.tenant_id == tenant_id,
                    Journey.id == journey_id,
                )
            )
        ).scalar_one_or_none()
        if journey is None:
            raise NotFoundError("journey not found")
        if journey.status != "active":
            raise ValidationError(f"journey is {journey.status}, not active")

        run = JourneyRun(
            tenant_id=tenant_id,
            journey_id=journey_id,
            customer_id=customer_id,
            current_step=0,
            status=JourneyRunStatus.RUNNING.value,
            started_at=datetime.now(UTC),
        )
        session.add(run)
        await session.flush()

        await add_outbox_event(
            session,
            event_type="journey.run.started",
            aggregate_type="journey_run",
            aggregate_id=run.id,
            tenant_id=tenant_id,
            payload={"journey_id": str(journey_id), "customer_id": str(customer_id)},
        )
        return run

    @staticmethod
    async def process_step(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run_id: uuid.UUID,
    ) -> JourneyRun:
        run = (
            await session.execute(
                select(JourneyRun).where(
                    JourneyRun.tenant_id == tenant_id,
                    JourneyRun.id == run_id,
                )
            )
        ).scalar_one_or_none()
        if run is None:
            raise NotFoundError("journey run not found")
        if run.status not in (JourneyRunStatus.RUNNING.value, JourneyRunStatus.WAITING_DELAY.value):
            raise ValidationError(f"run is {run.status}, cannot process")

        journey = (
            await session.execute(select(Journey).where(Journey.id == run.journey_id))
        ).scalar_one()

        steps = journey.steps or []
        if run.current_step >= len(steps):
            return await JourneyExecutionService._complete(session, run)

        step = steps[run.current_step]
        step_type = step.get("type", step.get("step_type", ""))
        config = step.get("config", {})

        try:
            if step_type == JourneyStepType.DELAY.value:
                await JourneyExecutionService._handle_delay(session, tenant_id, run, config)
            elif step_type == JourneyStepType.MESSAGE.value:
                await JourneyExecutionService._handle_message(session, tenant_id, run, config)
                await JourneyExecutionService._advance(session, run)
            elif step_type == JourneyStepType.CONDITION.value:
                await JourneyExecutionService._handle_condition(session, tenant_id, run, config)
            elif step_type == JourneyStepType.AI_ACTION.value:
                await JourneyExecutionService._handle_ai_action(session, tenant_id, run, config)
                await JourneyExecutionService._advance(session, run)
            elif step_type == JourneyStepType.END.value:
                return await JourneyExecutionService._complete(session, run)
            else:
                # Never silently skip a step nobody wired (webhook rows
                # stored before creation validation existed land here).
                raise ValidationError(f"unknown journey step type: {step_type!r}")
        except Exception as exc:
            run.status = JourneyRunStatus.FAILED.value
            run.last_error = str(exc)
            await session.flush()
            raise

        return run

    @staticmethod
    async def resume_after_delay(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run_id: uuid.UUID,
    ) -> JourneyRun | None:
        """Continue a run whose DELAY step has elapsed — the scheduler's entry point.

        ``_handle_delay`` parks the run at WAITING_DELAY and deliberately does
        NOT advance ``current_step``: the step is what owns the scheduled row.
        So resuming is not simply re-entering ``process_step`` — that would hit
        the same DELAY step and schedule another delay, forever. The step is
        verified to still BE a delay before it is stepped over, so a journey
        edited mid-flight cannot have a real action (a message, an AI call)
        silently skipped by a resume.

        Returns None when the run is gone or no longer waiting: a journey
        cancelled during its delay must finish as a no-op rather than as a job
        that burns its retry budget on a run that will never resume.
        """
        run = (
            await session.execute(
                select(JourneyRun).where(
                    JourneyRun.tenant_id == tenant_id,
                    JourneyRun.id == run_id,
                )
            )
        ).scalar_one_or_none()
        if run is None or run.status != JourneyRunStatus.WAITING_DELAY.value:
            return None

        journey = (
            await session.execute(select(Journey).where(Journey.id == run.journey_id))
        ).scalar_one_or_none()
        steps = (journey.steps or []) if journey is not None else []
        step = steps[run.current_step] if run.current_step < len(steps) else {}
        step_type = step.get("type", step.get("step_type", ""))
        if step_type != JourneyStepType.DELAY.value:
            raise ValidationError(
                f"journey run {run.id} waits on step {run.current_step}, which is "
                f"{step_type or 'missing'} and not a delay — refusing to skip it"
            )

        run.current_step += 1
        run.status = JourneyRunStatus.RUNNING.value
        await session.flush()
        return await JourneyExecutionService.process_step(session, tenant_id, run.id)

    @staticmethod
    async def _handle_delay(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run: JourneyRun,
        config: dict,
    ) -> None:
        """Schedule a ScheduledJob to resume after the delay.

        ``job_type='journey.resume'`` is dispatched by
        ``app/workers/scheduler_worker.py``; that registration and this literal
        are kept in sync by
        ``tests/test_worker_deployment_declaration.py`` — this call site is the
        producer half of a pair that was broken here for the whole life of the
        feature (the row was created, claimed and failed with "no handler").
        """
        from app.modules.platform.models import ScheduledJob

        delay_minutes = int(config.get("minutes", config.get("delay_minutes", 5)))
        run_at = datetime.now(UTC) + timedelta(minutes=delay_minutes)
        run.status = JourneyRunStatus.WAITING_DELAY.value
        await session.flush()

        job = ScheduledJob(
            tenant_id=tenant_id,
            job_type="journey.resume",
            run_at=run_at,
            payload={"run_id": str(run.id)},
            # Keyed on the STEP, not just the run. `idempotency_key` is UNIQUE
            # (uq_scheduled_jobs_idem), so a journey with a second DELAY step
            # would insert a row under a key the first step's row still holds:
            # the flush raises at commit and rolls the whole claimed batch back
            # — the exact failure `_reschedule_recurring` documents. The step
            # index is stable for one delay, so a duplicate wake-up still
            # dedupes against the row that already carries it.
            idempotency_key=f"journey:resume:{run.id}:{run.current_step}",
        )
        session.add(job)
        await session.flush()

    @staticmethod
    async def _handle_message(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run: JourneyRun,
        config: dict,
    ) -> None:
        """Dispatch a message via ConversationService + outbox."""
        from app.modules.conversations.service import ConversationService

        template = config.get("template")
        body = config.get("body", "") or ""
        channel = config.get("channel", "whatsapp")
        params = list(config.get("template_body_params") or [])
        if "{customer_name}" in body or any("{customer_name}" in str(v) for v in params):
            name = (
                await session.execute(
                    text("SELECT name FROM customers WHERE tenant_id = :t AND id = :id"),
                    {"t": str(tenant_id), "id": str(run.customer_id)},
                )
            ).scalar_one_or_none() or ""
            body = body.replace("{customer_name}", name)
            params = [str(v).replace("{customer_name}", name) for v in params]
        template_vars = None
        if template:
            template_vars = {
                "language_code": config.get("template_language") or "ar",
                "body_params": params,
            }
        await ConversationService.send_outbound_from_automation(
            session,
            tenant_id=tenant_id,
            customer_id=run.customer_id,
            body=body,
            template_name=template,
            template_vars=template_vars,
            channel=channel,
            source="journey",
            correlation_id=f"journey:{run.id}",
        )

    @staticmethod
    async def _handle_condition(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run: JourneyRun,
        config: dict,
    ) -> None:
        """Evaluate the condition expression and branch (batch K).

        A dict expression is segment DSL (§82) compiled by the same
        compiler segments use, narrowed to the run's customer — so a
        journey condition can never disagree with the segment screen.
        "true"/"false" literals branch as written. Anything else fails
        the run instead of silently taking the true branch (the old
        behaviour for every expression)."""
        expression = config.get("expression", "true")
        true_step = config.get("true_step_index", run.current_step + 1)
        false_step = config.get("false_step_index", run.current_step + 1)
        if isinstance(expression, dict):
            from app.modules.marketing.audience import customer_matches_expression

            matched = await customer_matches_expression(
                session, tenant_id, run.customer_id, expression
            )
        elif isinstance(expression, str) and expression.strip().lower() in ("true", "false"):
            matched = expression.strip().lower() == "true"
        else:
            raise ValidationError(
                f"unsupported journey condition expression: {expression!r} "
                "(segment-DSL object or 'true'/'false')"
            )
        results = list((run.context or {}).get("condition_results") or [])
        results.append({"step": run.current_step, "matched": matched})
        run.context = {**(run.context or {}), "condition_results": results}
        run.current_step = true_step if matched else false_step
        await session.flush()

    @staticmethod
    async def _handle_ai_action(
        session: AsyncSession,
        tenant_id: uuid.UUID,
        run: JourneyRun,
        config: dict,
    ) -> None:
        """Trigger an AI action (e.g. tag customer, send AI message)."""
        action = config.get("action", "tag")
        if action == "tag":
            tag = config.get("tag", "journey")
            run.context = {**run.context, "ai_tag": tag}
            await session.flush()

    @staticmethod
    async def _advance(session: AsyncSession, run: JourneyRun) -> None:
        run.current_step += 1
        await session.flush()

    @staticmethod
    async def _complete(session: AsyncSession, run: JourneyRun) -> JourneyRun:
        run.status = JourneyRunStatus.COMPLETED.value
        run.completed_at = datetime.now(UTC)
        await session.flush()

        await add_outbox_event(
            session,
            event_type="journey.run.completed",
            aggregate_type="journey_run",
            aggregate_id=run.id,
            tenant_id=run.tenant_id,
            payload={"customer_id": str(run.customer_id)},
        )
        return run
