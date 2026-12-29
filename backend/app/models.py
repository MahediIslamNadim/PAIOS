"""Pydantic request/response models aligned with PAIOS 17-API-Architecture.md."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


class ApiEnvelope(BaseModel):
    """Standard PAIOS API response envelope."""

    success: bool = True
    data: Any = None
    meta: dict[str, Any] | None = None
    error: dict[str, Any] | None = None


class SubjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    icon: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    category: str | None = Field(default=None, max_length=50)
    priority: int = Field(default=3, ge=1, le=5)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned


class SubjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    icon: str | None = Field(default=None, max_length=50)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    category: str | None = Field(default=None, max_length=50)
    status: Literal["active", "paused", "completed", "archived"] | None = None
    priority: int | None = Field(default=None, ge=1, le=5)

    @field_validator("name")
    @classmethod
    def strip_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name must not be blank")
        return cleaned


class NoteCreate(BaseModel):
    subject_id: str | None = None
    note_type: str = Field(default="general", min_length=1, max_length=30)
    title: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1, max_length=100_000)
    tags: list[str] = Field(default_factory=list, max_length=25)
    importance: int = Field(default=3, ge=1, le=5)
    source_url: str | None = Field(default=None, max_length=2048)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("title must not be blank")
        return cleaned

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        return [tag.strip() for tag in value if tag.strip()]


class NoteUpdate(BaseModel):
    subject_id: str | None = None
    note_type: str | None = Field(default=None, min_length=1, max_length=30)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    content: str | None = Field(default=None, min_length=1, max_length=100_000)
    tags: list[str] | None = Field(default=None, max_length=25)
    importance: int | None = Field(default=None, ge=1, le=5)
    is_archived: bool | None = None
    is_favorite: bool | None = None
    source_url: str | None = Field(default=None, max_length=2048)

    @field_validator("title")
    @classmethod
    def strip_optional_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("title must not be blank")
        return cleaned


class StudySessionCreate(BaseModel):
    subject_id: str = Field(..., min_length=1)
    session_type: Literal["focused", "review", "practice", "reading"] = "focused"
    start_time: str | None = None
    end_time: str | None = None
    duration_seconds: int = Field(..., ge=1, le=86_400)
    effective_duration_seconds: int | None = Field(default=None, ge=0, le=86_400)
    focus_score: int | None = Field(default=None, ge=0, le=100)
    energy_level: int | None = Field(default=None, ge=1, le=5)
    note_count: int = Field(default=0, ge=0, le=1000)
    tags: list[str] = Field(default_factory=list, max_length=25)
    status: Literal["completed", "interrupted", "in_progress"] = "completed"

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        return [tag.strip() for tag in value if tag.strip()]
