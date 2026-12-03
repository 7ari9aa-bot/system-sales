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

from pydantic import BaseModel, ConfigDict, Field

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
    # measured timing and the model's thinking for this answer (chat/trace.py)
    trace: list[dict] | None = None
    # "live_voice" when this line was spoken in a call, null when it was typed. The voice turn
    # row is what knows, so a reader can mark spoken lines without parsing the conversation.
    modality: str | None = None
    created_at: datetime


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


class SalesChatStreamError(BaseModel):
    """The ``error`` frame of a streamed turn: why it failed, in the merchant's words."""

    code: str
    status: int
    message: str
    detail: str | None = None


class SalesChatStreamFrame(BaseModel):
    """The ``data:`` payload of one server-sent frame of the streamed sales turn.

    The SSE ``event:`` line names which payload a frame carries, so exactly one of the
    three is set:

    * ``delta`` — ``text`` is a fragment of the answer as the model writes it;
    * ``done`` — ``message`` is the STORED message and always the authority, so a client
      replaces what it was showing instead of keeping a number the server refused;
    * ``error`` — ``error`` says why the turn failed; nothing was stored.
    """

    text: str | None = None
    message: MessageOut | None = None
    error: SalesChatStreamError | None = None
