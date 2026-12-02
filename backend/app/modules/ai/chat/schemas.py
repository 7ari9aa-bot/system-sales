"""Wire contracts for the merchant SI chat — spec §SI-chat.

The render-block vocabulary is CLOSED: the renderer rejects unknown types, and
blocks are always server-built from a validated AnalysisResult — never
model-authored JSON. Money values ride as strings (§47/ADR-001); the frontend
formats for display only.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.ai.chat.trace_view import client_trace
from app.modules.analytics.contracts import Finding


class ThreadContextIn(BaseModel):
    period: str | None = None
    filters: dict[str, str] = Field(default_factory=dict)


class ThreadCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    context: ThreadContextIn | None = None


class ThreadUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    status: Literal["active", "archived"] | None = None


class ThreadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    status: str
    context: dict
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime | None


class TextBlock(BaseModel):
    type: Literal["text"]
    body: str


class KpiBlock(BaseModel):
    type: Literal["kpi"]
    metric: str
    label: str
    value: str
    unit: str
    window: str


class FindingsBlock(BaseModel):
    type: Literal["findings"]
    items: list[Finding]


class NoticeBlock(BaseModel):
    type: Literal["notice"]
    severity: Literal["info", "warning"]
    message: str


class RefsBlock(BaseModel):
    type: Literal["refs"]
    analysis_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None


Blocks = Annotated[
    TextBlock | KpiBlock | FindingsBlock | NoticeBlock | RefsBlock,
    Field(discriminator="type"),
]


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    thread_id: uuid.UUID
    sequence_no: int
    role: str
    status: str
    content: str
    structured_content: list[Blocks] | None
    run_id: uuid.UUID | None
    analysis_id: uuid.UUID | None
    error_code: str | None
    # what the assistant has really started on this answer, while it is still `generating`
    progress: list[str] | None = None
    # measured timing, and the SAFE execution steps of this answer (chat/trace.py): what ran,
    # from which source, when, and whether it finished. The model's own thinking is stored on the
    # row but never serialised here — see chat/trace_view.py.
    trace: list[dict] | None = None
    # "live_voice" when this line was spoken in a call, null when it was typed. The voice turn
    # row is what knows, so a reader can mark spoken lines without parsing the conversation.
    modality: str | None = None
    created_at: datetime

    @model_validator(mode="after")
    def _trace_without_reasoning(self) -> MessageOut:
        """Strip the thinking HERE, not only where it was written.

        The row keeps the model's reasoning for the owner's own timing report, so a payload that
        still carries a ``reasoning`` field (an older row, a provider's new field name, a tool
        that echoed a message dict) must lose it on the way out. Doing it in the contract means
        every route that returns a message — list, send, retry, replay — is covered at once.
        """
        self.trace = client_trace(self.trace, started_at=self.created_at)
        return self


class MessageSendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=64)


class SalesChatTimingCause(BaseModel):
    code: str
    text: str
    answers: int


class SalesChatSlowAnswer(BaseModel):
    question: str
    total_ms: int
    model_ms: int
    rounds: int
    reasons: list[str]


class SalesChatTimingOut(BaseModel):
    """Where the assistant's time went over a window, measured per answer (chat/trace.py)."""

    days: int
    answers: int
    untraced: int
    median_total_ms: int
    avg_total_ms: int
    avg_model_ms: int
    avg_tools_ms: int
    avg_other_ms: int
    avg_rounds: float
    causes: list[SalesChatTimingCause]
    slowest: list[SalesChatSlowAnswer]
