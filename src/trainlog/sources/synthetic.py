"""Генератор синтетичних експортів трекера для seed-даних.

Справжні треки людей у репозиторій не кладемо: це персональні дані з
геолокацією. Генератор створює правдоподібні GPX і CSV детерміновано
(той самий seed — ті самі файли) і навмисно додає кілька битих записів,
щоб показати облік відхилених.
"""

import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# Синоніми, як їх пишуть різні трекери: конвеєр має звести їх до одного виду.
GPX_TYPES = {"run": "running", "ride": "cycling", "walk": "walking", "hike": "hiking"}
SPEED_MPS = {"run": (2.6, 3.4), "ride": (5.5, 8.0), "walk": (1.2, 1.6), "hike": (1.0, 1.4)}
DURATION_MIN = {"run": (25, 60), "ride": (45, 120), "walk": (30, 70), "hike": (60, 150)}
WEIGHTS = {"run": 5, "ride": 2, "walk": 2, "hike": 1}

ODESA = (46.4825, 30.7233)
POINT_EVERY_S = 10
PERIOD_START = datetime(2026, 10, 15, tzinfo=UTC)
PERIOD_DAYS = 68  # до 21 грудня 2026
KYIV = ZoneInfo("Europe/Kyiv")


@dataclass(frozen=True, slots=True)
class GeneratedSet:
    files: int
    workouts: int
    broken: int


def write_exports(
    root: Path, athletes: list[str], per_athlete: int = 60, seed: int = 42
) -> GeneratedSet:
    """Створює <root>/<email>/*.gpx|*.csv для кожного спортсмена."""
    rng = random.Random(seed)  # noqa: S311 — синтетичні дані, не криптографія
    files = workouts = broken = 0
    for email in athletes:
        folder = root / email
        folder.mkdir(parents=True, exist_ok=True)
        starts = _workout_starts(rng, per_athlete)
        gpx_count = round(per_athlete * 0.8)
        for n, start in enumerate(starts[:gpx_count], start=1):
            kind = rng.choices(list(WEIGHTS), weights=list(WEIGHTS.values()))[0]
            (folder / f"{start:%Y%m%d-%H%M}-{kind}.gpx").write_text(_gpx(rng, kind, start, n))
            files += 1
            workouts += 1
        swims = starts[gpx_count:]
        (folder / "swims.csv").write_text(_swims_csv(rng, swims, duplicate_of=starts[0]))
        files += 1
        workouts += len(swims) + 1
        broken += _write_broken(folder)
        files += 2
    unknown = root / "unknown@trainlog.dev"
    unknown.mkdir(parents=True, exist_ok=True)
    (unknown / "orphan.gpx").write_text(_gpx(rng, "run", PERIOD_START, 0))
    return GeneratedSet(files=files + 1, workouts=workouts, broken=broken + 1)


def _workout_starts(rng: random.Random, count: int) -> list[datetime]:
    """Різні моменти початку, вранці або ввечері."""
    starts: set[datetime] = set()
    while len(starts) < count:
        day = PERIOD_START + timedelta(days=rng.randrange(PERIOD_DAYS))
        hour = rng.choice([5, 6, 7, 16, 17, 18])
        starts.add(day.replace(hour=hour, minute=rng.randrange(0, 60, 5)))
    return sorted(starts)


def _gpx(rng: random.Random, kind: str, start: datetime, n: int) -> str:
    speed = rng.uniform(*SPEED_MPS[kind])
    duration_s = rng.randint(*DURATION_MIN[kind]) * 60
    lat, lon = ODESA[0] + rng.uniform(-0.05, 0.05), ODESA[1] + rng.uniform(-0.05, 0.05)
    heading = rng.uniform(0, 2 * math.pi)
    points = []
    for step in range(duration_s // POINT_EVERY_S + 1):
        moment = start + timedelta(seconds=step * POINT_EVERY_S)
        points.append(
            f'<trkpt lat="{lat:.6f}" lon="{lon:.6f}">'
            f"<time>{moment:%Y-%m-%dT%H:%M:%SZ}</time></trkpt>"
        )
        heading += rng.uniform(-0.3, 0.3)
        metres = speed * POINT_EVERY_S * rng.uniform(0.85, 1.15)
        lat += metres * math.cos(heading) / 111_320
        lon += metres * math.sin(heading) / (111_320 * math.cos(math.radians(lat)))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="trainlog-synthetic" xmlns="http://www.topografix.com/GPX/1/1">\n'
        f"<trk><name>Workout {n}</name><type>{GPX_TYPES[kind]}</type><trkseg>\n"
        + "\n".join(points)
        + "\n</trkseg></trk>\n</gpx>\n"
    )


def _swims_csv(rng: random.Random, starts: list[datetime], duplicate_of: datetime) -> str:
    lines = ["activity,started_at,duration,distance_km"]
    for start in starts:
        minutes = rng.randint(30, 60)
        km = round(minutes * rng.uniform(0.025, 0.035), 2)
        local = start.astimezone(KYIV)
        lines.append(f"swimming,{local.isoformat()},{minutes // 60}:{minutes % 60:02d}:00,{km}")
    # Те саме тренування, що й перший GPX (інший вид запису, той самий початок):
    # конвеєр має розпізнати дублікат за парою «спортсмен + час».
    lines.append(f"running,{duplicate_of.isoformat()},0:30:00,5.0")
    # Битий рядок: конвеєр має відхилити його й продовжити.
    lines.append("swimming,2026-12-01T07:00:00+02:00,довго,1.5")
    return "\n".join(lines) + "\n"


def _write_broken(folder: Path) -> int:
    """Два непридатні файли: обірваний GPX і GPX з невідомою активністю."""
    (folder / "zz-truncated.gpx").write_text('<?xml version="1.0"?><gpx><trk><trkseg><trkpt lat=')
    (folder / "zz-yoga.gpx").write_text(
        '<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">'
        "<trk><type>yoga</type><trkseg>"
        '<trkpt lat="46.48" lon="30.72"><time>2026-11-01T07:00:00Z</time></trkpt>'
        '<trkpt lat="46.48" lon="30.72"><time>2026-11-01T08:00:00Z</time></trkpt>'
        "</trkseg></trk></gpx>"
    )
    return 3  # обірваний файл, невідома активність, битий рядок CSV
