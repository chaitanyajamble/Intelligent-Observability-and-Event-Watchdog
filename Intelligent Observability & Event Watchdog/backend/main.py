"""FastAPI application entry point."""
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from backend.database import get_db, init_db
from backend.models import Alert, Log, Metric
from backend.routers import alerts, analytics, logs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("watchdog")

TITLE = "Intelligent Observability & Event Watchdog"
VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=TITLE,
    version=VERSION,
    description="Log ingestion, rolling Z-score spike detection and SIMULATED webhook alerts.",
    lifespan=lifespan,
)
app.include_router(logs.router)
app.include_router(analytics.router)
app.include_router(alerts.router)


@app.exception_handler(Exception)
async def unhandled_error(_: Request, exc: Exception):
    logger.exception("Unhandled error", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/", tags=["system"])
def root():
    return {"name": TITLE, "version": VERSION, "docs": "/docs", "health": "/health"}


@app.get("/health", tags=["system"])
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Database health check failed")
        return JSONResponse(status_code=503, content={"status": "unhealthy", "database": "unavailable"})
    return {"status": "ok", "database": "ok"}


@app.post("/api/demo/reset", tags=["demo"])
def reset_demo(db: Session = Depends(get_db)):
    """Delete all logs, metrics and alerts."""
    deleted = {
        name: db.execute(delete(model)).rowcount
        for name, model in (("logs", Log), ("metrics", Metric), ("alerts", Alert))
    }
    db.commit()
    return {"status": "reset", "deleted": deleted}
