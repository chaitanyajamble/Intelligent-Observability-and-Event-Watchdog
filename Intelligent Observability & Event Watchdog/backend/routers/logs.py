"""Log ingestion and retrieval."""
import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Log
from backend.schemas import LogPage, UploadResult
from backend.services.log_parser import InvalidFile, UnsupportedFileType, parse_logs

router = APIRouter(prefix="/api/logs", tags=["logs"])
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@router.post("/upload", response_model=UploadResult, status_code=201)
def upload_logs(response: Response, file: UploadFile = File(...), db: Session = Depends(get_db)):
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    try:
        parsed = parse_logs(file.filename or "", content)
    except UnsupportedFileType as exc:
        raise HTTPException(415, str(exc)) from exc
    except InvalidFile as exc:
        raise HTTPException(400, str(exc)) from exc

    if parsed.records:
        db.execute(insert(Log), [record.model_dump() for record in parsed.records])
        db.commit()
    else:
        response.status_code = 200  # file was readable but nothing was stored
    return UploadResult(
        filename=file.filename or "",
        accepted=len(parsed.records),
        rejected=parsed.rejected,
        errors=parsed.errors,
    )


def _naive_utc(value: datetime | None) -> datetime | None:
    if value and value.tzinfo:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


@router.get("", response_model=LogPage)
def list_logs(
    service: str | None = None,
    severity: str | None = Query(None, description="DEBUG, INFO, WARNING, ERROR or CRITICAL"),
    search: str | None = Query(None, description="Case-insensitive message search"),
    start: datetime | None = None,
    end: datetime | None = None,
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    start, end = _naive_utc(start), _naive_utc(end)
    if start and end and start > end:
        raise HTTPException(422, "start must not be after end")

    filters = []
    if service:
        filters.append(Log.service == service)
    if severity:
        filters.append(Log.level == severity.upper())
    if search:
        filters.append(Log.message.icontains(search, autoescape=True))
    if start:
        filters.append(Log.timestamp >= start)
    if end:
        filters.append(Log.timestamp <= end)

    total = db.scalar(select(func.count(Log.id)).where(*filters))
    items = db.scalars(
        select(Log)
        .where(*filters)
        .order_by(Log.timestamp.desc(), Log.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    services = db.scalars(select(Log.service).distinct().order_by(Log.service)).all()
    return LogPage(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, math.ceil(total / page_size)),
        services=list(services),
    )
