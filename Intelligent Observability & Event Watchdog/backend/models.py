"""SQLAlchemy models. All timestamps are stored as naive UTC."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Log(Base):
    __tablename__ = "logs"
    __table_args__ = (Index("ix_logs_service_timestamp", "service", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    service: Mapped[str] = mapped_column(String(100), index=True)
    level: Mapped[str] = mapped_column(String(10), index=True)
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    service: Mapped[str] = mapped_column(String(100), index=True)
    severity: Mapped[str] = mapped_column(String(10), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    error_count: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30))
    source: Mapped[str] = mapped_column(String(10), default="anomaly")  # anomaly | test
    payload: Mapped[str] = mapped_column(Text, default="{}")
    # "service|interval" for anomaly alerts (prevents duplicates), NULL for test alerts.
    dedupe_key: Mapped[str | None] = mapped_column(String(150), unique=True, nullable=True)


class Metric(Base):
    """One row per service per one-minute interval, written by the detector."""

    __tablename__ = "metrics"
    __table_args__ = (UniqueConstraint("service", "timestamp", name="uq_metric_service_time"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, index=True)
    service: Mapped[str] = mapped_column(String(100), index=True)
    total_logs: Mapped[int] = mapped_column(Integer)
    error_count: Mapped[int] = mapped_column(Integer)
    error_rate: Mapped[float] = mapped_column(Float)
    baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    anomaly_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    severity: Mapped[str | None] = mapped_column(String(10), nullable=True)
    is_anomaly: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
