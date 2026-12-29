"""Pydantic v2 request and response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RecordType = Literal["note", "task", "qa"]


class RecordBase(BaseModel):
    """Shared fields across record creation and representation."""

    record_type: RecordType = Field(
        default="note", description="Type of record: 'note', 'task', or 'qa'."
    )
    title: str = Field(..., min_length=1, max_length=200, description="Short record title.")
    content: str = Field(
        ..., min_length=1, description="Note body, task details, or AI answer."
    )
    question: str | None = Field(
        default=None, description="Original question prompt (used for 'qa' records)."
    )
    model_name: str | None = Field(
        default=None,
        max_length=100,
        description="Local LLM model name (used for 'qa' records).",
    )
    is_completed: bool = Field(
        default=False, description="Completion flag (primarily for 'task' records)."
    )


class RecordCreate(RecordBase):
    """Payload for creating a new record via POST /records."""


class RecordUpdate(BaseModel):
    """Payload for updating an existing record via PUT /records/{record_id}."""

    record_type: RecordType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1)
    question: str | None = None
    model_name: str | None = Field(default=None, max_length=100)
    is_completed: bool | None = None

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "RecordUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update.")
        return self


class RecordResponse(RecordBase):
    """Serialized record returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class RecordListResponse(BaseModel):
    """Paginated list of records."""

    items: list[RecordResponse]
    total: int
    limit: int
    offset: int


class AskRequest(BaseModel):
    """Payload for POST /ai/ask."""

    question: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="Question to send to the local Llama model via Ollama.",
    )
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Optional custom title for the saved Q&A record.",
    )
    model: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Optional Ollama model override (defaults to OLLAMA_MODEL).",
    )
    system_prompt: str | None = Field(
        default=None,
        max_length=2000,
        description="Optional system prompt override for this request.",
    )


class AskResponse(BaseModel):
    """Response returned by POST /ai/ask after persisting the Q&A record."""

    answer: str
    model: str
    latency_ms: int
    record: RecordResponse


class OllamaHealth(BaseModel):
    """Health snapshot for the local Ollama server."""

    status: Literal["ok", "unreachable", "model_missing"]
    base_url: str
    configured_model: str
    available_models: list[str] = Field(default_factory=list)
    detail: str | None = None


class HealthResponse(BaseModel):
    """Aggregate health response for GET /health."""

    status: Literal["ok", "degraded"]
    database: Literal["ok", "error"]
    ollama: OllamaHealth
