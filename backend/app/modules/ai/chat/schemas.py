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

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.ai.chat.trace import client_trace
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
    # The shop-local inclusive dates the fact measured, and the shop date it
    # was measured on — the badge names the actual period («امبارح · 8
    # ديسمبر»), never a day guessed from the window length. Null on a
    # snapshot card and on blocks stored before these fields existed.
    period_start: str | None = None
    period_end: str | None = None
    period_reference_date: str | None = None


class ChartPoint(BaseModel):
    label: str
    # Strings, like every money figure on the wire; the renderer parses
    # for geometry only. share is the point's pct of the whole, when the
    # read measured one.
    value: str
    share: str | None = None


class ChartBlock(BaseModel):
    """The canonical chart block the frontend renders (ChartCard spec).

    Flat by contract with the frontend worker: chart_type picks the
    geometry, headline/n/coverage/basis_label/warnings ride beside the
    points so the card never has to guess what basis a number is on.
    """

    type: Literal["chart"]
    chart_type: Literal["line", "bar", "size-strip", "donut"]
    title: str
    subtitle: str
    headline: str | None = None
    # The headline's own unit/label: it may differ from the points' unit
    # (a % change headline over money bars), so it never borrows ``unit``.
    headline_unit: Literal["currency", "percent", "count", "weeks", "ratio"] | None = None
    headline_label_ar: str = ""
    # ``unit`` describes the POINTS, always; unit_label_ar names a count
    # (قطعة) or weeks (أسبوع) in the owner's words.
    unit: Literal["currency", "percent", "count", "weeks"]
    unit_label_ar: str | None = None
    points: list[ChartPoint]
    n: int = 0
    coverage: str | None = None
    basis_label: str = ""
    warnings: list[str] = []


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


class CitationItem(BaseModel):
    #: The tool/evidence source the fact came from (server-derived).
    tool: str
    label: str


class CitationsBlock(BaseModel):
    """Sources this answer rests on, built from the run's tool calls."""

    type: Literal["citations"]
    items: list[CitationItem]


class ClarifyingChip(BaseModel):
    label: str = Field(max_length=120)
    # The exact text a tap sends as the owner's next message.
    value: str = Field(max_length=200)


class ClarifyingChipsBlock(BaseModel):
    """Server-built disambiguation chips (Batch N): when a lookup matched
    several records, the owner taps which one they meant instead of
    retyping. Built from tool results only, never model-authored."""

    type: Literal["clarifying_chips"]
    question: str = Field(max_length=200)
    chips: list[ClarifyingChip] = Field(max_length=4)


Blocks = Annotated[
    TextBlock
    | KpiBlock
    | ChartBlock
    | FindingsBlock
    | NoticeBlock
    | RefsBlock
    | CitationsBlock
    | ClarifyingChipsBlock,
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
    # measured timing for this answer (chat/trace.py). The stored row also carries the model's
    # thinking, but it is stripped before serialisation (see the validator below, issue #143).
    trace: list[dict] | None = None
    # "live_voice" when this line was spoken in a call, null when it was typed. The voice turn
    # row is what knows, so a reader can mark spoken lines without parsing the conversation.
    modality: str | None = None
    # Memories the post-turn extraction saved for this answer (B6): [{id, content}].
    # Persisted on the row, so the "Memory updated" notice shows on list
    # reads too, not only on the response of the turn that saved them.
    memory_updated: list[dict] = Field(default_factory=list)
    # Who wrote a user turn (null on assistant rows / pre-attribution rows).
    # author_name is resolved by the list route; a thread the owner reads
    # but did not write must say whose words these are.
    author_user_id: uuid.UUID | None = None
    author_name: str | None = None
    # Stored rows are validated by construction (the numbers gate ran
    # before commit). Streamed delta frames carry validated=False; this
    # flag is the same affordance on the final message.
    validated: bool = True
    created_at: datetime

    @field_validator("memory_updated", mode="before")
    @classmethod
    def _memory_updated_list(cls, value):
        # The column is nullable (rows predating the notice); the wire
        # contract is always a list. Never mutate the ORM row on read.
        return value if isinstance(value, list) else []

    @model_validator(mode="after")
    def _strip_reasoning_from_trace(self):
        """The wire never carries raw model thinking (issue #143).

        Every route that returns a message (list, send, retry, replay, stream) builds it through
        this model, so stripping here covers them all. The stored row keeps its reasoning for
        the owner's timing report; only the serialised payload loses it.
        """
        self.trace = client_trace(self.trace)
        return self


class MessageSendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=64)
    #: Where the owner is standing in the app ("/inventory", …). A
    #: ranking hint for system-knowledge retrieval, never an authority;
    #: validated to a plain in-app path so it cannot smuggle a URL.
    current_path: str | None = Field(default=None, max_length=200, pattern=r"^/[A-Za-z0-9/_-]*$")
    #: One photo the owner uploaded for the assistant (the same upload the
    #: voice visual deck uses). Resolved server-side, tenant-scoped, into
    #: the turn's visual context — chat and voice see the same picture.
    photo_id: uuid.UUID | None = None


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
