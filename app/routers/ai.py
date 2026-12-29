"""Local AI endpoints backed by Ollama and persisted to the database."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Record
from app.schemas import AskRequest, AskResponse, RecordListResponse, RecordResponse
from app.services.ollama import (
    OllamaClient,
    OllamaConnectionError,
    OllamaError,
    OllamaModelNotFoundError,
    OllamaTimeoutError,
    get_ollama_client,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["ai"])


def _derive_title(question: str, explicit_title: str | None) -> str:
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:200]
    single_line = " ".join(question.split())
    if len(single_line) <= 80:
        return single_line
    return f"{single_line[:77]}..."


@router.post(
    "/ask",
    response_model=AskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ask the local Llama model and save Q&A to the database",
)
async def ask_ai(
    payload: AskRequest,
    db: Session = Depends(get_db),
    ollama: OllamaClient = Depends(get_ollama_client),
) -> AskResponse:
    """Forward a question to local Ollama, persist the answer as a 'qa' record, and return it."""
    question = payload.question.strip()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Question must not be blank.",
        )

    try:
        result = await ollama.ask(
            question,
            model=payload.model,
            system_prompt=payload.system_prompt,
        )
    except OllamaConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except OllamaModelNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except OllamaTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        ) from exc
    except OllamaError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    record = Record(
        record_type="qa",
        title=_derive_title(question, payload.title),
        question=question,
        content=result.answer,
        model_name=result.model,
        is_completed=True,
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    logger.info(
        "Saved AI Q&A record id=%s model=%s latency_ms=%s",
        record.id,
        result.model,
        result.latency_ms,
    )

    return AskResponse(
        answer=result.answer,
        model=result.model,
        latency_ms=result.latency_ms,
        record=RecordResponse.model_validate(record),
    )


@router.get(
    "/history",
    response_model=RecordListResponse,
    summary="List saved AI Q&A history",
)
def ai_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> RecordListResponse:
    """Return previously saved 'qa' records ordered newest first."""
    condition = Record.record_type == "qa"
    total = db.scalar(select(func.count(Record.id)).where(condition)) or 0
    items = list(
        db.scalars(
            select(Record)
            .where(condition)
            .order_by(Record.created_at.desc(), Record.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return RecordListResponse(items=items, total=total, limit=limit, offset=offset)
