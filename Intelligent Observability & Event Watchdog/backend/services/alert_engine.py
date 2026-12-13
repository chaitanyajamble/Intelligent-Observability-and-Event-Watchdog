"""Create alerts and SIMULATE webhook delivery. Nothing ever leaves this machine."""
import json
import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Alert

logger = logging.getLogger("watchdog.webhook")

DELIVERED = "SIMULATED_DELIVERED"
FAILED = "SIMULATED_FAILED"
SEVERITY_RANK = {"WARNING": 1, "CRITICAL": 2}


def build_payload(severity: str, service: str, error_count: int, message: str,
                  timestamp: datetime, event: str = "ANOMALY_DETECTED") -> dict:
    return {
        "event": event,
        "severity": severity,
        "service": service,
        "error_count": error_count,
        "message": message,
        "interval_start": timestamp.isoformat(),
        "delivery_mode": "SIMULATED",
    }


def simulate_delivery(payload: dict) -> str:
    """Stand-in for an HTTP POST: serialise the payload and write it to the server log."""
    try:
        body = json.dumps(payload)
    except (TypeError, ValueError):
        logger.exception("[SIMULATED WEBHOOK] payload could not be serialised")
        return FAILED
    logger.warning("[SIMULATED WEBHOOK - not sent externally] %s", body)
    return DELIVERED


def _describe(result: dict) -> str:
    z = result["anomaly_score"]
    baseline = result["baseline"]
    stats = (f"baseline {baseline:.2f} errors/min, Z-score {z:.2f}"
             if z is not None else "not enough history for a Z-score; hard threshold reached")
    return f"{result['error_count']} ERROR/CRITICAL events in one minute ({stats})."


def raise_alerts(db: Session, results: list[dict]) -> tuple[int, int]:
    """Create one alert per anomalous (service, minute). Returns (created, escalated)."""
    anomalies = [r for r in results if r["is_anomaly"]]
    if not anomalies:
        return 0, 0
    existing = {
        a.dedupe_key: a for a in db.scalars(select(Alert).where(Alert.dedupe_key.is_not(None)))
    }
    created = escalated = 0
    for result in anomalies:
        key = f"{result['service']}|{result['timestamp'].isoformat()}"
        alert = existing.get(key)
        if alert and SEVERITY_RANK[result["severity"]] <= SEVERITY_RANK[alert.severity]:
            continue
        payload = build_payload(result["severity"], result["service"], result["error_count"],
                                "Unusual error spike detected", result["timestamp"])
        fields = dict(
            severity=result["severity"],
            title=f"{result['severity']}: error spike in {result['service']}",
            description=_describe(result),
            error_count=result["error_count"],
            status=simulate_delivery(payload),
            payload=json.dumps(payload),
        )
        if alert:
            for name, value in fields.items():
                setattr(alert, name, value)
            escalated += 1
        else:
            alert = Alert(timestamp=result["timestamp"], service=result["service"],
                          source="anomaly", dedupe_key=key, **fields)
            db.add(alert)
            existing[key] = alert
            created += 1
    return created, escalated


def create_test_alert(db: Session, service: str, severity: str, error_count: int,
                      message: str, timestamp: datetime) -> Alert:
    payload = build_payload(severity, service, error_count, message, timestamp, event="TEST_WEBHOOK")
    alert = Alert(
        timestamp=timestamp, service=service, severity=severity,
        title=f"TEST webhook for {service}", description=message, error_count=error_count,
        status=simulate_delivery(payload), source="test", payload=json.dumps(payload),
    )
    db.add(alert)
    return alert
