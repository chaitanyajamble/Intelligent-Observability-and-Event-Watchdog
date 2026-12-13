"""Deterministic statistical spike detection (rolling Z-score). Not a machine-learning model."""
import os
from dataclasses import dataclass

import pandas as pd

from backend.schemas import ERROR_LEVELS

# A silence longer than this starts a new segment: zero-filling stops and the baseline resets.
MAX_GAP_MINUTES = 60
COLUMNS = [
    "timestamp", "service", "total_logs", "error_count", "error_rate",
    "baseline", "anomaly_score", "severity", "is_anomaly",
]


@dataclass(frozen=True)
class DetectorConfig:
    hard_threshold: int = 20     # this many errors in one minute is CRITICAL regardless of history
    min_intervals: int = 5       # prior minutes needed before the Z-score is used
    window: int = 30             # rolling baseline length in minutes
    min_error_count: int = 5     # smaller counts never raise a statistical alert (noise guard)
    warning_z: float = 2.0
    critical_z: float = 3.0

    @classmethod
    def from_env(cls, **overrides) -> "DetectorConfig":
        values = {
            "hard_threshold": int(os.getenv("HARD_ERROR_THRESHOLD", cls.hard_threshold)),
            "min_intervals": int(os.getenv("MIN_BASELINE_INTERVALS", cls.min_intervals)),
            "window": int(os.getenv("BASELINE_WINDOW", cls.window)),
            "min_error_count": int(os.getenv("MIN_ANOMALY_ERROR_COUNT", cls.min_error_count)),
        }
        values.update({k: v for k, v in overrides.items() if v is not None})
        values["window"] = max(values["window"], values["min_intervals"])
        return cls(**values)


def build_minute_grid(minutes: pd.Series) -> pd.DataFrame:
    """Every minute between observed minutes, split into segments at long gaps."""
    observed = minutes.drop_duplicates().sort_values().reset_index(drop=True)
    segment = (observed.diff() > pd.Timedelta(minutes=MAX_GAP_MINUTES)).cumsum()
    parts = []
    for seg_id, values in observed.groupby(segment):
        full = pd.date_range(values.iloc[0], values.iloc[-1], freq="min")
        parts.append(pd.DataFrame({"timestamp": full, "segment": seg_id}))
    return pd.concat(parts, ignore_index=True)


def _classify(count: int, z: float | None, config: DetectorConfig) -> str | None:
    if count >= config.hard_threshold:
        return "CRITICAL"
    if z is None or count < config.min_error_count:
        return None
    if z > config.critical_z:
        return "CRITICAL"
    if z > config.warning_z:
        return "WARNING"
    return None


def detect(logs: pd.DataFrame, config: DetectorConfig) -> pd.DataFrame:
    """logs needs columns timestamp, service, level. Returns one row per service per minute."""
    if logs.empty:
        return pd.DataFrame(columns=COLUMNS)

    data = logs.assign(
        minute=pd.to_datetime(logs["timestamp"]).dt.floor("min"),
        is_error=logs["level"].isin(ERROR_LEVELS).astype(int),
    )
    counts = data.groupby(["service", "minute"]).agg(
        total_logs=("is_error", "size"), error_count=("is_error", "sum")
    )
    grid = build_minute_grid(data["minute"])

    rows = []
    for service, service_counts in counts.groupby(level="service"):
        by_minute = service_counts.droplevel("service")
        first_seen = by_minute.index.min()
        timeline = grid[grid["timestamp"] >= first_seen].join(by_minute, on="timestamp")
        timeline[["total_logs", "error_count"]] = (
            timeline[["total_logs", "error_count"]].fillna(0).astype(int)
        )
        for _, segment in timeline.groupby("segment"):
            # shift(1) keeps the current minute out of its own baseline.
            history = segment["error_count"].shift(1).rolling(config.window, min_periods=config.min_intervals)
            means, stds = history.mean(), history.std()
            for ts, total, errors, mean, std in zip(
                segment["timestamp"], segment["total_logs"], segment["error_count"], means, stds
            ):
                z = None
                if pd.notna(mean):
                    # A perfectly flat history has std 0; use 1.0 so a jump still scores.
                    spread = std if std > 1e-9 else 1.0
                    z = round(float((errors - mean) / spread), 4)
                severity = _classify(int(errors), z, config)
                rows.append(
                    {
                        "timestamp": ts.to_pydatetime(),
                        "service": service,
                        "total_logs": int(total),
                        "error_count": int(errors),
                        "error_rate": round(float(errors / total), 4) if total else 0.0,
                        "baseline": round(float(mean), 4) if pd.notna(mean) else None,
                        "anomaly_score": z,
                        "severity": severity,
                        "is_anomaly": severity is not None,
                    }
                )
    result = pd.DataFrame(rows, columns=COLUMNS).astype(object)
    result = result.where(result.notna(), None)
    return result.sort_values(["timestamp", "service"]).reset_index(drop=True)
