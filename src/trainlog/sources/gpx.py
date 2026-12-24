"""Потоковий розбір файлу GPX — формату експорту більшості фітнес-трекерів.

Чому не gpxpy. Профілювання імпорту (docs/performance.md) показало, що 95 %
часу йде на побудову повної обʼєктної моделі gpxpy: кожна з сотень тисяч
точок отримує висоту, розширення, кілька полів часу, хоча нам потрібні лише
координати й час. Тут XML читається подіями парсера expat без створення
обʼєктів для елементів, з кожної точки беруться три значення, а дистанція
рахується на ходу — у памʼяті не лишається жодної точки.

Безпека. Файли завантажують користувачі, тому документ з DTD, оголошеннями
сутностей чи зовнішніми посиланнями відхиляється одразу (так само діє
defusedxml): атаки «billion laughs» і XXE не мають шансу розгорнутися.
"""

import hashlib
import math
from datetime import UTC, datetime
from xml.parsers import expat

from trainlog.errors import ParseError
from trainlog.services.ports import RawWorkout

EARTH_RADIUS_M = 6_378_137.0
METERS_PER_DEGREE = 2 * math.pi * EARTH_RADIUS_M / 360
# Ближче за це (у градусах) точки рахуються спрощеною плоскою формулою —
# так само робить gpxpy, тож дистанції збігаються з поширеними інструментами.
FLAT_LIMIT_DEG = 0.2


def segment_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Відстань між сусідніми точками треку, м (поправка — за широтою першої точки)."""
    if abs(lat1 - lat2) > FLAT_LIMIT_DEG or abs(lon1 - lon2) > FLAT_LIMIT_DEG:
        return _haversine(lat1, lon1, lat2, lon2)
    dx = lat1 - lat2
    dy = (lon1 - lon2) * math.cos(math.radians(lat1))
    return math.sqrt(dx * dx + dy * dy) * METERS_PER_DEGREE


def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lat, d_lon = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def _parse_time(raw: str) -> datetime:
    moment = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    # Час у GPX за специфікацією — UTC; зону явно додаємо, якщо файл її не вказав.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class _ForbiddenError(Exception):
    """Документ містить конструкцію, яку небезпечно розгортати."""


class _TrackReader:
    """Обробники подій expat: накопичує лише те, що потрібно для тренування."""

    def __init__(self) -> None:
        self.activity: str | None = None
        self.first_time: str | None = None
        self.last_time: str | None = None
        self.timed_points = 0
        self.distance = 0.0
        self._previous: tuple[float, float] | None = None
        self._point: tuple[float, float] | None = None
        self._in_track = 0
        self._text: list[str] | None = None  # текст збираємо лише всередині <time>/<type>

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        name = tag.rsplit("}", 1)[-1]
        if name == "trkpt":
            self._point = (float(attrs["lat"]), float(attrs["lon"]))
        elif self._wants_text(name):
            self._text = []
        elif name == "trkseg":
            self._previous = None  # між сегментами треку відстань не рахується
        elif name == "trk":
            self._in_track += 1

    def _wants_text(self, name: str) -> bool:
        """Текст потрібен лише для часу точки й першого типу активності треку."""
        point_time = name == "time" and self._point is not None
        track_type = name == "type" and self._in_track > 0 and self.activity is None
        return point_time or track_type

    def end(self, tag: str) -> None:
        name = tag.rsplit("}", 1)[-1]
        if name == "trkpt" and self._point is not None:
            if self._previous is not None:
                # Як у gpxpy: поправка на широту береться за поточною точкою.
                self.distance += segment_distance(*self._point, *self._previous)
            self._previous, self._point = self._point, None
        elif name == "time" and self._text is not None:
            # Час лише запамʼятовуємо як текст: розбирати дати потрібно тільки
            # для першої й останньої точки, а це найдорожча операція на точку.
            value = "".join(self._text)
            if value.strip():
                self.first_time = self.first_time or value
                self.last_time = value
                self.timed_points += 1
            self._text = None
        elif name == "type" and self._text is not None:
            self.activity = "".join(self._text).strip()
            self._text = None
        elif name == "trk":
            self._in_track -= 1

    def characters(self, data: str) -> None:
        if self._text is not None:
            self._text.append(data)


def _forbid(*_args: object) -> None:
    raise _ForbiddenError("DTD, entities and external references are not allowed")


def parse_gpx(content: bytes) -> RawWorkout:
    """Одне тренування з треку: початок, тривалість і дистанція за точками.

    Тип активності береться з <type> першого треку як є; зводити синоніми
    (running → run) — справа конвеєра, а не розбору формату.
    """
    reader = _TrackReader()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.StartElementHandler = reader.start
    parser.EndElementHandler = reader.end
    parser.CharacterDataHandler = reader.characters
    parser.StartDoctypeDeclHandler = _forbid
    parser.EntityDeclHandler = _forbid
    parser.UnparsedEntityDeclHandler = _forbid
    parser.ExternalEntityRefHandler = _forbid  # type: ignore[assignment]
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:
        parser.Parse(content, True)
        if reader.timed_points < 2 or reader.first_time is None or reader.last_time is None:
            raise ParseError("track has fewer than 2 timestamped points")
        started, finished = _parse_time(reader.first_time), _parse_time(reader.last_time)
    except (expat.ExpatError, _ForbiddenError, KeyError, ValueError) as exc:
        raise ParseError(f"invalid GPX: {exc}") from exc
    return RawWorkout(
        activity=reader.activity or "",
        started_at=started.astimezone(UTC),
        duration_s=round((finished - started).total_seconds()),
        distance_m=round(reader.distance, 1),
        source_hash=hashlib.sha256(content).hexdigest(),
    )
