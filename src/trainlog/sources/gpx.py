"""Розбір файлу GPX — формату експорту більшості фітнес-трекерів."""

import hashlib
from datetime import UTC

import gpxpy
from gpxpy.gpx import GPXException

from trainlog.errors import ParseError
from trainlog.services.ports import RawWorkout


def parse_gpx(content: bytes) -> RawWorkout:
    """Одне тренування з треку: початок, тривалість і дистанція за точками.

    Тип активності береться з <type> першого треку як є; зводити синоніми
    (running → run) — справа конвеєра, а не розбору формату.
    """
    try:
        gpx = gpxpy.parse(content.decode("utf-8"))
    except (GPXException, UnicodeDecodeError, ValueError) as exc:
        raise ParseError(f"invalid GPX: {exc}") from exc

    times = [
        point.time
        for track in gpx.tracks
        for segment in track.segments
        for point in segment.points
        if point.time is not None
    ]
    if len(times) < 2:
        raise ParseError("track has fewer than 2 timestamped points")

    # Час у GPX за специфікацією — UTC; зону явно додаємо, якщо файл її не вказав.
    started, finished = (t if t.tzinfo else t.replace(tzinfo=UTC) for t in (times[0], times[-1]))
    activity = (gpx.tracks[0].type or "") if gpx.tracks else ""
    return RawWorkout(
        activity=activity,
        started_at=started.astimezone(UTC),
        duration_s=round((finished - started).total_seconds()),
        distance_m=round(float(gpx.length_2d()), 1),
        source_hash=hashlib.sha256(content).hexdigest(),
    )
