# Intelligent Observability & Event Watchdog

Local, API-first MVP that ingests application logs, detects error spikes with a rolling
Z-score, raises **simulated** webhook alerts and shows system health on a dashboard.
No cloud accounts, paid APIs or external AI services. The detector is a statistical rule,
not a trained machine-learning model.

## Architecture

```
Streamlit dashboard (frontend/dashboard.py, :8501)
        │ HTTP/REST only
FastAPI (backend/, :8000)
  routers/   logs · analytics · alerts
  services/  log_parser · anomaly_detector · alert_engine
        │ SQLAlchemy
SQLite (watchdog.db, created automatically, survives restarts)
```

## Quick start (needs Python 3.11 or newer)

Extract the zip first. Then:

- **Windows:** double-click `start.bat`.
- **macOS / Linux:** `bash start.sh`

The first run creates `.venv` and installs dependencies (internet needed, a few minutes).
Later runs start directly. If port 8000 is busy, the next free port is used.
Keep the terminal window open while using the app.

## Manual start (optional)

Run from this folder. Quote the folder name in `cd`, because it contains `&`.

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --reload --port 8000    # terminal 1
streamlit run frontend/dashboard.py              # terminal 2
```

## Troubleshooting

| Message | Meaning |
|---|---|
| Python was not found | Install Python 3.11+ and tick "Add python.exe to PATH" |
| Project files are missing | Run from the extracted folder, not from inside the zip |
| Setup failed | Dependency install failed; check the internet connection and the lines above it |
| Cannot reach the backend | Keep the launcher window open; do not start the dashboard on its own |

Dashboard: http://localhost:8501 · Swagger docs: http://localhost:8000/docs

Optional settings: copy `.env.example` to `.env`.

## Demo

1. Open **Log Explorer → Load data → Load spike demo**. This erases stored data, uploads
   `sample_data/spike_logs.csv` and runs detection.
2. **Overview** shows health `CRITICAL` with one anomaly and one alert.
3. **Error Trends** shows the `payment-service` spike (35 errors in one minute), shaded red.
4. **Anomaly Detection** lists the interval. Running it again creates no duplicate alert.
5. **Alerts Center** shows the alert and its JSON payload. Try the test webhook.
6. **Load normal demo** gives health `HEALTHY` with no anomalies.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Service info |
| GET | `/health` | API and database check |
| POST | `/api/logs/upload` | Upload `.csv` or `.json` (10 MB maximum) |
| GET | `/api/logs` | `service`, `severity`, `search`, `start`, `end`, `page`, `page_size` |
| GET | `/api/analytics/summary` | Totals, levels, error rate, services, health |
| GET | `/api/analytics/trends` | `service`, `bucket_minutes` |
| POST | `/api/analytics/detect` | Run detection; optional threshold overrides |
| GET | `/api/analytics/anomalies` | Read the last detection results |
| GET | `/api/alerts` | Alert history (`severity`, `service`, `limit`) |
| POST | `/api/alerts/test-webhook` | Record a simulated test alert |
| POST | `/api/demo/reset` | Erase logs, metrics and alerts |

### Upload format

Required fields: `timestamp` (ISO 8601; no time zone means UTC), `service`, `level`, `message`.
Levels: DEBUG, INFO, WARNING, ERROR, CRITICAL (`WARN` and `FATAL` are converted).
JSON is an array of records or `{"logs": [...]}`. Bad rows are rejected and counted; good rows
are stored. Uploading the same file twice stores it twice.

## Database schema

| Table | Columns |
|---|---|
| `logs` | id, timestamp, service, level, message, created_at |
| `alerts` | id, timestamp, service, severity, title, description, error_count, status, source, payload, dedupe_key (unique) |
| `metrics` | id, timestamp, service, total_logs, error_count, error_rate, baseline, anomaly_score, severity, is_anomaly |

All times are UTC. `metrics` has one row per service per minute and is rebuilt on each
detection run.

## Anomaly methodology

1. Count ERROR + CRITICAL events per service per minute; silent minutes count as zero.
2. Baseline = mean and sample standard deviation of up to 30 **previous** minutes.
3. `z = (current − mean) / std`. At least 5 previous minutes are required.
4. `z > 2` → WARNING, `z > 3` → CRITICAL.
5. 20 or more errors in a minute → CRITICAL, with or without history.

Safeguards:
- A statistical alert needs at least 5 errors in the minute, so quiet services don't raise noise.
- If the history is perfectly flat (std = 0), std is taken as 1.
- A silence longer than 60 minutes resets the baseline.
- One alert per service per minute. A WARNING that later becomes CRITICAL is upgraded in place.

## Definitions

- **Active alerts:** all alerts raised by detection (test webhooks excluded). There is no
  acknowledge or resolve workflow in this MVP.
- **Health:** judged on the last 15 minutes of ingested log data, not the wall clock.
- **Delivery status** `SIMULATED_DELIVERED`: the payload was written to the backend console.
  Nothing is sent anywhere.

## Limits

No authentication, so run it on your own machine only. Detection recalculates over all
stored logs, which suits demo-sized data.

## Tests

```bash
pytest
```

Tests use a temporary database and leave `watchdog.db` alone.
