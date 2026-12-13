"""Pydantic request and response models."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

VALID_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
ERROR_LEVELS = ("ERROR", "CRITICAL")


class LogIn(BaseModel):
    """One validated log record."""

    model_config = ConfigDict(str_strip_whitespace=True)

    timestamp: datetime
    service: str = Field(min_length=1, max_length=100)
    level: str
    message: str = Field(min_length=1, max_length=5000)

    @field_validator("level")
    @classmethod
    def normalize_level(cls, value: str) -> str:
        level = value.upper()
        level = {"WARN": "WARNING", "FATAL": "CRITICAL"}.get(level, level)
        if level not in VALID_LEVELS:
            raise ValueError(f"level must be one of {', '.join(VALID_LEVELS)}")
        return level


class LogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    service: str
    level: str
    message: str
    created_at: datetime


class LogPage(BaseModel):
    items: list[LogOut]
    total: int
    page: int
    page_size: int
    pages: int
    services: list[str]


class UploadResult(BaseModel):
    filename: str
    accepted: int
    rejected: int
    errors: list[str]


class LevelCounts(BaseModel):
    DEBUG: int = 0
    INFO: int = 0
    WARNING: int = 0
    ERROR: int = 0
    CRITICAL: int = 0


class ServiceStats(BaseModel):
    service: str
    total: int
    errors: int
    error_rate: float


class Summary(BaseModel):
    total_logs: int
    by_level: LevelCounts
    error_count: int
    error_rate: float
    service_distribution: list[ServiceStats]
    monitored_services: int
    active_alerts: int
    anomalies_detected: int
    health: str
    health_reason: str
    latest_log_at: datetime | None


class TrendPoint(BaseModel):
    timestamp: datetime
    total_logs: int
    error_count: int
    error_rate: float
    is_anomaly: bool
    severity: str | None


class ServiceTrendPoint(BaseModel):
    timestamp: datetime
    service: str
    error_count: int


class Trends(BaseModel):
    bucket_minutes: int
    points: list[TrendPoint]
    by_service: list[ServiceTrendPoint]


class IntervalResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    timestamp: datetime
    service: str
    total_logs: int
    error_count: int
    error_rate: float
    baseline: float | None
    anomaly_score: float | None
    severity: str | None
    is_anomaly: bool


class DetectRequest(BaseModel):
    hard_threshold: int | None = Field(default=None, ge=1)
    min_intervals: int | None = Field(default=None, ge=2, le=500)
    window: int | None = Field(default=None, ge=2, le=1000)
    min_error_count: int | None = Field(default=None, ge=1)


class DetectResponse(BaseModel):
    intervals_evaluated: int
    anomaly_count: int
    alerts_created: int
    alerts_escalated: int
    settings: dict[str, int]
    anomalies: list[IntervalResult]


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp: datetime
    service: str
    severity: str
    title: str
    description: str
    error_count: int
    status: str
    source: str
    payload: dict


class TestWebhookRequest(BaseModel):
    service: str = Field(default="payment-service", min_length=1, max_length=100)
    severity: str = Field(default="WARNING", pattern="^(WARNING|CRITICAL)$")
    error_count: int = Field(default=0, ge=0)
    message: str = Field(default="Test webhook triggered manually", min_length=1, max_length=500)
