"""CRUD endpoints for managing notes, tasks, and saved AI Q&A records."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Record
from app.schemas import (
    RecordCreate,
    RecordListResponse,
    RecordResponse,
    RecordType,
    RecordUpdate,
)

router = APIRouter(prefix="/records", tags=["records"])


def _get_record_or_404(db: Session, record_id: int) -> Record:
    record = db.get(Record, record_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Record with id {record_id} not found.",
        )
    return record


@router.get("", response_model=RecordListResponse, summary="List records")
def list_records(
    record_type: RecordType | None = Query(
        default=None, description="Filter by 'note', 'task', or 'qa'."
    ),
    is_completed: bool | None = Query(
        default=None, description="Filter by completion status."
    ),
    q: str | None = Query(
        default=None,
        min_length=1,
        max_length=200,
        description="Case-insensitive search across title, content, and question.",
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> RecordListResponse:
    """Return a paginated list of records ordered newest first."""
    filters = []
    if record_type is not None:
        filters.append(Record.record_type == record_type)
    if is_completed is not None:
        filters.append(Record.is_completed == is_completed)
    if q is not None and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Record.title.ilike(pattern),
                Record.content.ilike(pattern),
                Record.question.ilike(pattern),
            )
        )

    count_stmt = select(func.count(Record.id)).where(*filters)
    total = db.scalar(count_stmt) or 0

    items_stmt = (
        select(Record)
        .where(*filters)
        .order_by(Record.created_at.desc(), Record.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(items_stmt).all())

    return RecordListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{record_id}", response_model=RecordResponse, summary="Get a record by ID")
def get_record(record_id: int, db: Session = Depends(get_db)) -> Record:
    """Fetch a single record by its primary key."""
    return _get_record_or_404(db, record_id)


@router.post(
    "",
    response_model=RecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a record",
)
def create_record(payload: RecordCreate, db: Session = Depends(get_db)) -> Record:
    """Persist a new note, task, or Q&A record."""
    record = Record(**payload.model_dump())
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@router.put(
    "/{record_id}",
    response_model=RecordResponse,
    summary="Update a record",
)
def update_record(
    record_id: int,
    payload: RecordUpdate,
    db: Session = Depends(get_db),
) -> Record:
    """Update one or more fields on an existing record."""
    record = _get_record_or_404(db, record_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(record, field, value)
    db.commit()
    db.refresh(record)
    return record


@router.delete(
    "/{record_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a record",
)
def delete_record(record_id: int, db: Session = Depends(get_db)) -> Response:
    """Delete a record by ID."""
    record = _get_record_or_404(db, record_id)
    db.delete(record)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
