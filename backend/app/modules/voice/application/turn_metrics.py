"""Per-turn voice metrics: persisted, aggregated, and booked — not just logged.

Until Batch J every latency number a Pipecat call produced (VAD stop to
first audio, STT confidence, interruption, turn time) lived only in log
lines, and the STT/TTS minutes the carrier billed never reached the AI
budget ledger at all — the last flat-cost hole after the per-model pricing
work. This module is the small, pure core of closing both:

* :func:`summarize_turn_metrics` — p50/p95 over persisted
  ``voice_turns.latency_breakdown`` dicts (the column existed; nothing
  wrote it).
* :func:`carrier_cost` — STT/TTS minutes priced at the operator rates, in
  Decimal, for ``ai_usage``.
* :func:`persist_turn_metrics` — merge the carrier's post-turn numbers
  into the turn row the brain already wrote, keyed by the assistant
  message id, never raising into a live call.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal

logger = logging.getLogger(__name__)

#: Breakdown keys the summary aggregates, in display order.
_LATENCY_KEYS = (
    "vad_stop_to_first_audio_ms",
    "transcript_to_first_audio_ms",
    "speech_end_to_final_ms",
    "first_delta_ms",
    "turn_ms",
)


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile, or None for no values.

    Nearest-rank (not interpolated) on purpose: with a handful of calls a
    p95 that invents a value between two real turns is false precision.
    """
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, min(len(ordered), int(-(-pct * len(ordered) // 100))))
    return ordered[rank - 1]


def _numbers(rows: list[dict], key: str) -> list[float]:
    out = []
    for row in rows:
        value = row.get(key) if isinstance(row, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out.append(float(value))
    return out


def summarize_turn_metrics(rows: list[dict]) -> dict:
    """p50/p95 + interruption/confidence aggregates over breakdown dicts."""
    clean = [row for row in rows if isinstance(row, dict)]
    summary: dict = {"turns": len(clean), "latency_ms": {}}
    for key in _LATENCY_KEYS:
        values = _numbers(clean, key)
        if values:
            summary["latency_ms"][key] = {
                "count": len(values),
                "p50": percentile(values, 50),
                "p95": percentile(values, 95),
            }
    interrupted = sum(1 for row in clean if row.get("interrupted"))
    summary["interrupted_turns"] = interrupted
    summary["interruption_rate"] = (interrupted / len(clean)) if clean else None
    confidences = _numbers(clean, "stt_confidence")
    summary["stt_confidence"] = (
        {
            "count": len(confidences),
            "mean": round(sum(confidences) / len(confidences), 3),
            "p50": percentile(confidences, 50),
        }
        if confidences
        else None
    )
    summary["held_for_numbers_gate"] = int(sum(_numbers(clean, "held_for_numbers_gate")))
    return summary


def carrier_cost(
    *,
    stt_seconds: float,
    tts_seconds: float,
    stt_cost_per_minute: Decimal,
    tts_cost_per_minute: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """(total, stt_minutes, tts_minutes) priced in Decimal, never negative.

    Minutes are returned beside the cost so the booking log and the turn
    record can say what was bought, not only what it cost.
    """
    stt_minutes = Decimal(str(max(float(stt_seconds or 0), 0.0))) / Decimal(60)
    tts_minutes = Decimal(str(max(float(tts_seconds or 0), 0.0))) / Decimal(60)
    total = (
        stt_minutes * Decimal(str(stt_cost_per_minute))
        + tts_minutes * Decimal(str(tts_cost_per_minute))
    ).quantize(Decimal("0.00000001"))
    return total, stt_minutes, tts_minutes


async def persist_turn_metrics(
    *,
    tenant_id,
    assistant_message_id,
    metrics: dict,
    interruption_state: str | None = None,
) -> bool:
    """Merge carrier metrics into the turn row; True when a row was updated.

    The brain writes the turn row during the turn; the carrier only knows
    first-audio/turn time after it. The assistant message id is the join
    key both sides share. Best-effort by contract: metrics must never
    break a call, so every failure is logged and swallowed.
    """
    if assistant_message_id is None or not metrics:
        return False
    try:
        from sqlalchemy import select, update

        from app.core.db import bind_tenant, get_sessionmaker
        from app.modules.voice.domain.models import VoiceTurnRow

        tenant_uuid = uuid.UUID(str(tenant_id))
        async with get_sessionmaker()() as session:
            await bind_tenant(session, tenant_uuid)
            row = (
                await session.execute(
                    select(VoiceTurnRow).where(
                        VoiceTurnRow.tenant_id == tenant_uuid,
                        VoiceTurnRow.assistant_message_id == uuid.UUID(str(assistant_message_id)),
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return False
            merged = {**(row.latency_breakdown or {}), **metrics}
            values: dict = {"latency_breakdown": merged}
            if interruption_state:
                values["interruption_state"] = interruption_state[:32]
            await session.execute(
                update(VoiceTurnRow).where(VoiceTurnRow.id == row.id).values(**values)
            )
            await session.commit()
            return True
    except Exception:  # noqa: BLE001 - metrics never break a call
        logger.warning("voice.turn_metrics_persist_failed", exc_info=True)
        return False
