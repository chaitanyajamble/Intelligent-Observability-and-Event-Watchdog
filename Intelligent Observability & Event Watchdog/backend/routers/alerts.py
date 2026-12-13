"""Alert history and the simulated test webhook."""
import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Alert, utcnow
from backend.schemas import AlertOut, TestWebhookRequest
from backend.services import alert_engine

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


def _to_out(alert: Alert) -> AlertOut:
    data = {name: getattr(alert, name) for name in AlertOut.model_fields if name != "payload"}
    return AlertOut(**data, payload=json.loads(alert.payload or "{}"))


@router.get("", response_model=list[AlertOut])
def list_alerts(
    severity: str | None = None,
    service: str | None = None,
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
):
    query = select(Alert)
    if severity:
        query = query.where(Alert.severity == severity.upper())
    if service:
        query = query.where(Alert.service == service)
    rows = db.scalars(query.order_by(Alert.id.desc()).limit(limit)).all()
    return [_to_out(row) for row in rows]


@router.post("/test-webhook", response_model=AlertOut, status_code=201)
def test_webhook(request: TestWebhookRequest | None = None, db: Session = Depends(get_db)):
    request = request or TestWebhookRequest()
    alert = alert_engine.create_test_alert(db, timestamp=utcnow(), **request.model_dump())
    db.commit()
    return _to_out(alert)
