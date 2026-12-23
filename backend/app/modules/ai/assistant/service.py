"""The single door a turn walks through, text or spoken.

Everything that makes a turn a turn — which thread, which agent and version,
which history, which answer row — is decided here once. The execution itself is
the existing agent runtime (``run_chat_turn`` -> ``run_sales_analysis`` ->
``AgentRunner``): voice does not get a second brain, a second set of sales tools
or a second conversation, only a second way of arriving.
"""

from __future__ import annotations

import logging

from app.core.errors import ValidationError
from app.modules.ai.assistant.contracts import (
    LIVE_VOICE,
    MODALITIES,
    AssistantTurnInput,
    AssistantTurnResult,
    VisualMatchCandidate,
    VisualPhotoMatch,
)

logger = logging.getLogger(__name__)


class UnsupportedModality(ValidationError):
    """The carrier is not one this runtime answers."""

    code = "unsupported_modality"
    default_message = "unknown turn modality"


class ThreadMismatch(ValidationError):
    """The turn names a conversation other than the one it was loaded with."""

    code = "thread_mismatch"
    default_message = "the turn names a different conversation than the one loaded"


class AssistantTurnService:
    """One turn, one conversation, one runtime — for every modality."""

    @staticmethod
    async def match_visual_photo(session, tenant_id, *, image_url: str) -> VisualPhotoMatch:
        """Match an owner-screen photo against the catalog (design §4).

        Reuses the existing vision pipeline (embedding retrieval + rerank
        + decision + verify) — the same machinery the customer agent
        uses — but the RESULT goes only to the owner-facing main agent:
        reusing retrieval does not merge the trust domains, and no
        owner facts flow back into any customer-agent surface. The
        pipeline is tenant-scoped and returns identity only; price and
        stock are re-read from the database by the caller.

        Routed through this service (the voice module's existing
        ``voice -> ai`` edge) so voice gains no new cross-module import
        into the customer agent's internals.
        """
        from app.modules.ai.agents.customer.vision.pipeline import run_vision_match

        result = await run_vision_match(session, tenant_id, image_url=image_url)
        candidates = tuple(
            VisualMatchCandidate(
                product_id=str(candidate.get("product_id") or ""),
                title=str(candidate.get("title") or ""),
            )
            for candidate in (result.candidates or [])[:3]
            if candidate.get("product_id")
        )
        return VisualPhotoMatch(
            confidence=str(getattr(result.confidence, "value", result.confidence) or "low"),
            candidates=candidates,
        )

    @staticmethod
    async def build_prefetch_snapshot(session, tenant_id, *, actor_permissions=None, user_id=None):
        """Bounded measured shop state for a turn about to happen.

        Routed through this service (the voice module's existing
        ``voice -> ai`` edge) so voice gains no new cross-module import.
        """
        from app.modules.ai.agents.sales_intelligence.snapshot import build_snapshot

        return await build_snapshot(
            session, tenant_id, actor_permissions=actor_permissions, user_id=user_id
        )

    async def run(
        self, session, ctx, thread, turn: AssistantTurnInput, *, on_delta=None, on_tool_result=None
    ) -> AssistantTurnResult:
        """Answer one turn on ``thread`` and say which conversation answered.

        The thread is the authority: it already carries the agent the shop chose
        and the message sequence the history is built from. A turn that names a
        different thread than the one it was loaded with is refused rather than
        quietly answered on the wrong conversation.
        """
        if turn.modality not in MODALITIES:
            raise UnsupportedModality(f"unknown turn modality {turn.modality!r}")
        if turn.thread_id != thread.id or thread.tenant_id != turn.tenant_id:
            # get_thread already scopes to the tenant; this is the belt to that
            # brace, because a voice session can be resumed by another request.
            raise ThreadMismatch()

        # Imported here: chat.turns owns the execution and imports this package
        # through the router, so a module-level import would be a cycle.
        from app.modules.ai.chat.turns import run_chat_turn

        message = await run_chat_turn(
            session,
            ctx,
            thread,
            on_delta=on_delta,
            on_tool_result=on_tool_result,
            visual_context=turn.visual_context,
            visual_image_urls=turn.visual_image_urls,
            visual_numbers=turn.visual_numbers,
            current_path=turn.current_path,
            prefetched_context=turn.prefetched_context,
            prefetched_numbers=turn.prefetched_numbers,
            spoken=turn.modality == LIVE_VOICE,
            voice_session_id=turn.voice_session_id,
        )
        logger.info(
            "assistant.turn modality=%s thread=%s message=%s voice_session=%s",
            turn.modality,
            thread.id,
            message.id,
            turn.voice_session_id,
        )
        return AssistantTurnResult(
            thread_id=thread.id,
            agent_id=getattr(thread, "agent_id", None),
            assistant_message_id=message.id,
            content=message.content or "",
            status=message.status,
            modality=turn.modality,
            message=message,
        )


__all__ = [
    "AssistantTurnService",
    "VisualMatchCandidate",
    "VisualPhotoMatch",
    "AssistantTurnInput",
    "AssistantTurnResult",
    "ThreadMismatch",
    "UnsupportedModality",
]
