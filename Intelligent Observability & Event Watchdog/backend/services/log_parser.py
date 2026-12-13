"""Turn uploaded CSV/JSON bytes into validated log records."""
import csv
import io
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

from pydantic import ValidationError

from backend.schemas import LogIn

REQUIRED_FIELDS = ("timestamp", "service", "level", "message")
MAX_REPORTED_ERRORS = 20


class UnsupportedFileType(ValueError):
    pass


class InvalidFile(ValueError):
    pass


@dataclass
class ParseResult:
    records: list[LogIn] = field(default_factory=list)
    rejected: int = 0
    errors: list[str] = field(default_factory=list)

    def reject(self, row: int, reason: str) -> None:
        self.rejected += 1
        if len(self.errors) < MAX_REPORTED_ERRORS:
            self.errors.append(f"row {row}: {reason}")


def parse_timestamp(value: object) -> datetime:
    """Accept ISO 8601 (or YYYY/MM/DD HH:MM:SS); return naive UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp is missing or not a string")
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = datetime.strptime(text, "%Y/%m/%d %H:%M:%S")
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _csv_rows(text: str) -> list[dict]:
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        headers = [(h or "").strip().lower() for h in (reader.fieldnames or [])]
        missing = [f for f in REQUIRED_FIELDS if f not in headers]
        if missing:
            raise InvalidFile(f"CSV is missing required column(s): {', '.join(missing)}")
        reader.fieldnames = headers
        return list(reader)
    except csv.Error as exc:
        raise InvalidFile(f"Could not read CSV: {exc}") from exc


def _json_rows(text: str) -> list:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise InvalidFile(f"Invalid JSON: {exc}") from exc
    if isinstance(data, dict):
        data = data.get("logs")
    if not isinstance(data, list):
        raise InvalidFile('JSON must be an array of records, or an object with a "logs" array')
    return data


def parse_logs(filename: str, content: bytes) -> ParseResult:
    name = filename.lower()
    if not name.endswith((".csv", ".json")):
        raise UnsupportedFileType("Only .csv and .json files are supported")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidFile("File must be UTF-8 encoded") from exc
    if not text.strip():
        raise InvalidFile("File is empty")

    rows = _csv_rows(text) if name.endswith(".csv") else _json_rows(text)
    if not rows:
        raise InvalidFile("File contains no records")

    result = ParseResult()
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            result.reject(number, "record is not an object")
            continue
        if None in row:
            result.reject(number, "too many columns")
            continue
        clean = {str(k).strip().lower(): v for k, v in row.items()}
        missing = [f for f in REQUIRED_FIELDS if clean.get(f) is None or str(clean[f]).strip() == ""]
        if missing:
            result.reject(number, f"missing {', '.join(missing)}")
            continue
        try:
            result.records.append(
                LogIn(
                    timestamp=parse_timestamp(clean["timestamp"]),
                    service=clean["service"],
                    level=clean["level"],
                    message=clean["message"],
                )
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            result.reject(number, f"{first['loc'][0]}: {first['msg']}")
        except (ValueError, OverflowError):
            result.reject(number, f"unrecognised timestamp {str(clean['timestamp'])[:40]!r}")
    return result
