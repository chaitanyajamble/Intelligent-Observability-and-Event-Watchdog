"""Summary, trends and anomaly detection."""
import threading
from datetime import timedelta

import pandas as pd
from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, delete, func, insert, select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Alert, Log, Metric
from backend.schemas import (ERROR_LEVELS, DetectRequest, DetectResponse, IntervalResult,
                             LevelCounts, ServiceStats, Summary, Trends)
from backend.services import alert_engine
from backend.services.anomaly_detector import DetectorConfig, build_minute_grid, detect

router = APIRouter(prefix="/api/analytics", tags=["analytics"])
HEALTH_LOOKBACK = timedelta(minutes=15)
_detect_lock = threading.Lock()  # one detection run at a time, so dedupe checks cannot race
is_error = case((Log.level.in_(ERROR_LEVELS), 1), else_=0)


def _health(db: Session, total: int, latest) -> tuple[str, str]:
    """Judged over the last 15 minutes of ingested data, not wall-clock time."""
    if not total:
        return "NO DATA", "No logs have been ingested yet."
    analysed_logs = db.scalar(select(func.coalesce(func.sum(Metric.total_logs), 0)))
    if analysed_logs != total:
        return "NOT ANALYZED", "New logs are waiting for anomaly detection."
    severities = set(db.scalars(
        select(Metric.severity).where(Metric.is_anomaly, Metric.timestamp >= latest - HEALTH_LOOKBACK)
    ))
    if "CRITICAL" in severities:
        return "CRITICAL", "Critical spike in the last 15 minutes of log data."
    if "WARNING" in severities:
        return "DEGRADED", "Warning-level spike in the last 15 minutes of log data."
    return "HEALTHY", "No spikes in the last 15 minutes of log data."


@router.get("/summary", response_model=Summary)
def summary(db: Session = Depends(get_db)):
    by_level = dict(db.execute(select(Log.level, func.count()).group_by(Log.level)).all())
    total = sum(by_level.values())
    errors = sum(by_level.get(level, 0) for level in ERROR_LEVELS)
    latest = db.scalar(select(func.max(Log.timestamp)))
    services = [
        ServiceStats(service=name, total=count, errors=errs, error_rate=round(errs / count, 4))
        for name, count, errs in db.execute(
            select(Log.service, func.count(), func.sum(is_error)).group_by(Log.service).order_by(Log.service)
        ).all()
    ]
    health, reason = _health(db, total, latest)
    return Summary(
        total_logs=total,
        by_level=LevelCounts(**by_level),
        error_count=errors,
        error_rate=round(errors / total, 4) if total else 0.0,
        service_distribution=services,
        monitored_services=len(services),
        active_alerts=db.scalar(select(func.count(Alert.id)).where(Alert.source == "anomaly")),
        anomalies_detected=db.scalar(select(func.count(Metric.id)).where(Metric.is_anomaly)),
        health=health,
        health_reason=reason,
        latest_log_at=latest,
    )


def _load_logs(db: Session, service: str | None = None) -> pd.DataFrame:
    query = select(Log.timestamp, Log.service, Log.level)
    if service:
        query = query.where(Log.service == service)
    return pd.DataFrame(db.execute(query).all(), columns=["timestamp", "service", "level"])


@router.get("/trends", response_model=Trends)
def trends(
    service: str | None = None,
    bucket_minutes: int = Query(1, ge=1, le=1440),
    db: Session = Depends(get_db),
):
    logs = _load_logs(db, service)
    if logs.empty:
        return Trends(bucket_minutes=bucket_minutes, points=[], by_service=[])
    freq = f"{bucket_minutes}min"
    logs["timestamp"] = pd.to_datetime(logs["timestamp"])
    logs["is_error"] = logs["level"].isin(ERROR_LEVELS).astype(int)
    grid = build_minute_grid(logs["timestamp"].dt.floor("min"))["timestamp"].dt.floor(freq).drop_duplicates()
    logs["bucket"] = logs["timestamp"].dt.floor(freq)

    totals = logs.groupby("bucket").agg(total_logs=("is_error", "size"), error_count=("is_error", "sum"))
    totals = totals.reindex(grid, fill_value=0)

    query = select(Metric.timestamp, Metric.severity).where(Metric.is_anomaly)
    if service:
        query = query.where(Metric.service == service)
    flagged: dict = {}
    for ts, severity in db.execute(query).all():
        bucket = pd.Timestamp(ts).floor(freq)
        if flagged.get(bucket) != "CRITICAL":
            flagged[bucket] = severity

    points = [
        {
            "timestamp": bucket.to_pydatetime(),
            "total_logs": int(row.total_logs),
            "error_count": int(row.error_count),
            "error_rate": round(float(row.error_count / row.total_logs), 4) if row.total_logs else 0.0,
            "is_anomaly": bucket in flagged,
            "severity": flagged.get(bucket),
        }
        for bucket, row in totals.iterrows()
    ]
    per_service = logs.groupby(["bucket", "service"])["is_error"].sum().unstack(fill_value=0)
    per_service = per_service.reindex(grid, fill_value=0)
    by_service = [
        {"timestamp": bucket.to_pydatetime(), "service": name, "error_count": int(value)}
        for name in per_service.columns
        for bucket, value in per_service[name].items()
    ]
    return Trends(bucket_minutes=bucket_minutes, points=points, by_service=by_service)


@router.post("/detect", response_model=DetectResponse)
def run_detection(request: DetectRequest | None = None, db: Session = Depends(get_db)):
    overrides = request.model_dump() if request else {}
    config = DetectorConfig.from_env(**overrides)
    with _detect_lock:
        results = detect(_load_logs(db), config).to_dict("records")
        # Metrics are derived data: rebuild them from the logs on every run.
        db.execute(delete(Metric))
        if results:
            db.execute(insert(Metric), results)
        created, escalated = alert_engine.raise_alerts(db, results)
        db.commit()
    anomalies = [r for r in results if r["is_anomaly"]]
    return DetectResponse(
        intervals_evaluated=len(results),
        anomaly_count=len(anomalies),
        alerts_created=created,
        alerts_escalated=escalated,
        settings={
            "hard_threshold": config.hard_threshold,
            "min_intervals": config.min_intervals,
            "window": config.window,
            "min_error_count": config.min_error_count,
        },
        anomalies=anomalies,
    )


@router.get("/anomalies", response_model=list[IntervalResult])
def stored_anomalies(limit: int = Query(200, ge=1, le=2000), db: Session = Depends(get_db)):
    """Results of the most recent detection run (read-only, creates nothing)."""
    return db.scalars(
        select(Metric).where(Metric.is_anomaly)
        .order_by(Metric.timestamp.desc(), Metric.service).limit(limit)
    ).all()
