"""Schemas for the public sales-lead intake."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

Topic = Literal["workflow", "context", "governance"]


class PublicLeadIn(BaseModel):
    """One contact-sales submission. Everything is capped: a public form is
    an open write endpoint, so the body stays small and the topic is an enum
    the form offers — no free-form routing values."""

    email: EmailStr = Field(max_length=320)
    topic: Topic
    message: str | None = Field(default=None, max_length=2000)
    country_code: str | None = Field(default=None, max_length=2)


class PublicLeadOut(BaseModel):
    id: uuid.UUID
    status: str
