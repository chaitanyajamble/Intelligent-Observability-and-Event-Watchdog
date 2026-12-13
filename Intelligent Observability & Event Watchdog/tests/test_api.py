import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

# Point the app at a throwaway database BEFORE importing it.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
for _name in ("HARD_ERROR_THRESHOLD", "MIN_BASELINE_INTERVALS", "BASELINE_WINDOW",
              "MIN_ANOMALY_ERROR_COUNT"):
    os.environ[_name] = {"HARD_ERROR_THRESHOLD": "20", "MIN_BASELINE_INTERVALS": "5",
                         "BASELINE_WINDOW": "30", "MIN_ANOMALY_ERROR_COUNT": "5"}[_name]

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services.anomaly_detector import DetectorConfig, detect

SAMPLES = Path(__file__).resolve().parent.parent / "sample_data"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        test_client.post("/api/demo/reset")
        yield test_client


def upload(client, name, content):
    return client.post("/api/logs/upload", files={"file": (name, content)})


def load_sample(client, name):
    return upload(client, name, (SAMPLES / name).read_bytes())


def frame(counts):
    """One service; counts[i] ERROR events in minute i, plus one INFO so the minute exists."""
    start = datetime(2026, 1, 1)
    rows = []
    for minute, errors in enumerate(counts):
        ts = start + timedelta(minutes=minute)
        rows.append((ts, "svc", "INFO"))
        rows += [(ts, "svc", "ERROR")] * errors
    return pd.DataFrame(rows, columns=["timestamp", "service", "level"])


def test_health(client):
    assert client.get("/health").json() == {"status": "ok", "database": "ok"}
    assert client.get("/").status_code == 200


def test_valid_csv_and_json_ingestion(client):
    response = load_sample(client, "normal_logs.csv")
    assert response.status_code == 201
    assert response.json()["rejected"] == 0
    response = upload(client, "a.json",
                      b'[{"timestamp":"2026-01-01T10:00:00+05:30","service":"s","level":"warn","message":"m"}]')
    assert response.json()["accepted"] == 1
    item = client.get("/api/logs", params={"service": "s"}).json()["items"][0]
    assert item["level"] == "WARNING"
    assert item["timestamp"] == "2026-01-01T04:30:00"  # converted to UTC


def test_invalid_ingestion(client):
    assert upload(client, "a.txt", b"x").status_code == 415
    assert upload(client, "a.csv", b"foo,bar\n1,2\n").status_code == 400
    assert upload(client, "a.json", b"{not json").status_code == 400
    assert upload(client, "a.csv", b"").status_code == 400
    mixed = (b"timestamp,service,level,message\nnope,s,INFO,m\n2026-01-01T00:00:00,s,LOUD,m\n"
             b"2026-01-01T00:00:00,s,INFO\n2026-01-01T00:00:00,s,INFO,ok\n")
    body = upload(client, "a.csv", mixed).json()
    assert (body["accepted"], body["rejected"]) == (1, 3)


def test_log_filters_and_pagination(client):
    load_sample(client, "spike_logs.csv")
    body = client.get("/api/logs", params={"severity": "error", "service": "payment-service",
                                           "page_size": 5}).json()
    assert len(body["items"]) == 5 and body["pages"] > 1
    assert {i["level"] for i in body["items"]} == {"ERROR"}
    assert client.get("/api/logs", params={"start": "2027-01-01T00:00:00"}).json()["total"] == 0
    assert client.get("/api/logs", params={"search": "_"}).json()["total"] == 0  # not a wildcard


def test_analytics_summary_and_trends(client):
    load_sample(client, "spike_logs.csv")
    body = client.get("/api/analytics/summary").json()
    assert body["total_logs"] == sum(body["by_level"].values()) > 0
    assert body["error_count"] == body["by_level"]["ERROR"] + body["by_level"]["CRITICAL"]
    assert body["monitored_services"] == 4
    assert body["health"] == "NOT ANALYZED"
    points = client.get("/api/analytics/trends").json()["points"]
    assert len(points) == 20
    assert sum(p["total_logs"] for p in points) == body["total_logs"]


def test_anomaly_detection(client):
    load_sample(client, "spike_logs.csv")
    body = client.post("/api/analytics/detect").json()
    assert body["anomaly_count"] == 1
    hit = body["anomalies"][0]
    assert (hit["service"], hit["error_count"], hit["severity"]) == ("payment-service", 35, "CRITICAL")
    assert hit["anomaly_score"] > 3
    assert client.get("/api/analytics/summary").json()["health"] == "CRITICAL"


def test_normal_data_has_no_anomalies(client):
    load_sample(client, "normal_logs.csv")
    assert client.post("/api/analytics/detect").json()["anomaly_count"] == 0
    assert client.get("/api/analytics/summary").json()["health"] == "HEALTHY"


def test_detector_rules():
    config = DetectorConfig()
    # The current minute is excluded: history [1,3,1,3,1] has mean 1.8 and sample std 1.0954.
    result = detect(frame([1, 3, 1, 3, 1, 5]), config).iloc[-1]
    assert result["baseline"] == 1.8
    assert result["anomaly_score"] == pytest.approx((5 - 1.8) / 1.0954451, abs=1e-3)
    assert result["severity"] == "WARNING"
    # Too little history: no Z-score.
    early = detect(frame([1, 1, 1, 10]), config).iloc[-1]
    assert early["anomaly_score"] is None and not early["is_anomaly"]
    # Hard threshold works without history.
    assert detect(frame([25]), config).iloc[0]["severity"] == "CRITICAL"
    # Flat history (std 0) is handled.
    flat = detect(frame([1, 1, 1, 1, 1, 8]), config).iloc[-1]
    assert flat["anomaly_score"] == 7.0 and flat["severity"] == "CRITICAL"
    assert detect(frame([]) , config).empty


def test_alert_generation_and_duplicate_prevention(client):
    load_sample(client, "spike_logs.csv")
    assert client.post("/api/analytics/detect").json()["alerts_created"] == 1
    assert client.post("/api/analytics/detect").json()["alerts_created"] == 0
    alerts = client.get("/api/alerts").json()
    assert len(alerts) == 1
    assert alerts[0]["status"] == "SIMULATED_DELIVERED"
    assert alerts[0]["payload"]["event"] == "ANOMALY_DETECTED"
    assert alerts[0]["payload"]["delivery_mode"] == "SIMULATED"


def test_test_webhook_and_reset(client):
    response = client.post("/api/alerts/test-webhook", json={"severity": "CRITICAL"})
    assert response.status_code == 201 and response.json()["source"] == "test"
    assert client.post("/api/alerts/test-webhook", json={"severity": "BAD"}).status_code == 422
    client.post("/api/demo/reset")
    assert client.get("/api/alerts").json() == []
