"""Розбір CSV-експорту: кілька тренувань у файлі, по одному в рядку.

Формат (перший рядок — заголовок):
    activity,started_at,duration,distance_km
    swimming,2026-12-01T07:00:00+02:00,0:45:00,1.5
"""

import csv
import hashlib
import io
from datetime import datetime

from trainlog.errors import ParseError
from trainlog.services.ports import RawWorkout

COLUMNS = ("activity", "started_at", "duration", "distance_km")


def parse_csv(content: bytes) -> tuple[list[RawWorkout], list[str]]:
    """Записи файлу й помилки окремих рядків.

    Битий рядок не зупиняє розбір файлу: він потрапляє в помилки з номером
    рядка в кінці. ParseError — лише коли непридатний увесь файл.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ParseError(f"CSV is not UTF-8: {exc}") from exc

    reader = csv.DictReader(io.StringIO(text))
    missing = [name for name in COLUMNS if name not in (reader.fieldnames or [])]
    if missing:
        raise ParseError(f"CSV header lacks columns: {', '.join(missing)}")

    records: list[RawWorkout] = []
    errors: list[str] = []
    for line, row in enumerate(reader, start=2):
        try:
            records.append(_record(row))
        except ValueError as exc:
            errors.append(f"{exc} (line {line})")
    return records, errors


def _record(row: dict[str, str]) -> RawWorkout:
    started_at = datetime.fromisoformat(row["started_at"].strip())
    if started_at.tzinfo is None:
        raise ValueError("started_at has no timezone offset")
    duration_s = parse_duration(row["duration"])
    distance_m = round(float(row["distance_km"].strip().replace(",", ".")) * 1000, 1)
    activity = row["activity"].strip()
    # Відбиток самого запису, а не файлу: у файлі багато тренувань.
    fingerprint = f"{activity.lower()}|{started_at.isoformat()}|{duration_s}|{distance_m}"
    return RawWorkout(
        activity=activity,
        started_at=started_at,
        duration_s=duration_s,
        distance_m=distance_m,
        source_hash=hashlib.sha256(fingerprint.encode()).hexdigest(),
    )


def parse_duration(raw: str) -> int:
    """«1:05:30», «45:00» або кількість секунд «2730» → секунди."""
    value = raw.strip()
    if value.isdigit():
        return int(value)
    parts = value.split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        raise ValueError(f"invalid duration: {raw!r}")
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds
