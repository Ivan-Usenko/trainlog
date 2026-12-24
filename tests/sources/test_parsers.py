"""Модульні тести розбору GPX і CSV та пошуку файлів."""

import hashlib
import pickle
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from trainlog.errors import ParseError
from trainlog.sources.csv_export import parse_csv, parse_duration
from trainlog.sources.files import discover, parse_file, parse_files
from trainlog.sources.gpx import parse_gpx


def gpx(points: list[tuple[float, float, str]], activity: str = "running") -> bytes:
    trkpts = "".join(
        f'<trkpt lat="{lat}" lon="{lon}"><time>{t}</time></trkpt>' for lat, lon, t in points
    )
    return (
        '<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">'
        f"<trk><type>{activity}</type><trkseg>{trkpts}</trkseg></trk></gpx>"
    ).encode()


# 0.009 градуса широти ≈ 1 км
TRACK = gpx(
    [
        (46.0, 30.0, "2026-12-01T07:00:00Z"),
        (46.009, 30.0, "2026-12-01T07:05:00Z"),
        (46.018, 30.0, "2026-12-01T07:10:00Z"),
    ]
)


# ──────────────────────────────────────────────────────────────── GPX


def test_gpx_gives_start_duration_distance() -> None:
    record = parse_gpx(TRACK)
    assert record.activity == "running"
    assert record.started_at == datetime(2026, 12, 1, 7, 0, tzinfo=UTC)
    assert record.duration_s == 600
    assert record.distance_m == pytest.approx(2000, rel=0.01)
    assert record.source_hash == hashlib.sha256(TRACK).hexdigest()


def test_gpx_without_timezone_is_utc() -> None:
    record = parse_gpx(
        gpx([(46.0, 30.0, "2026-12-01T07:00:00"), (46.001, 30.0, "2026-12-01T07:01:00")])
    )
    assert record.started_at.tzinfo is not None
    assert record.started_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "content",
    [
        b"<gpx><trk><trkseg><trkpt lat=",  # обірваний файл
        b"\xff\xfe not utf-8",
        gpx([(46.0, 30.0, "2026-12-01T07:00:00Z")]),  # одна точка
    ],
)
def test_bad_gpx_is_parse_error(content: bytes) -> None:
    with pytest.raises(ParseError):
        parse_gpx(content)


# ──────────────────────────────────────────────────────────────── CSV


def test_csv_rows_become_records() -> None:
    content = (
        b"activity,started_at,duration,distance_km\n"
        b"swimming,2026-12-01T07:00:00+02:00,0:45:00,1.5\n"
        b'Running,2026-12-02T18:00:00+02:00,1800,"5,2"\n'
    )
    records, errors = parse_csv(content)
    assert errors == []
    assert [r.activity for r in records] == ["swimming", "Running"]
    assert records[0].started_at.utcoffset() == timedelta(hours=2)
    assert (records[0].duration_s, records[0].distance_m) == (2700, 1500.0)
    assert records[1].distance_m == 5200.0  # кома як десятковий роздільник


def test_bad_row_does_not_stop_the_file() -> None:
    content = (
        "activity,started_at,duration,distance_km\n"
        "swimming,2026-12-01T07:00:00+02:00,довго,1.5\n"
        "swimming,2026-12-01T07:00:00,0:30:00,1.0\n"
        "swimming,2026-12-03T07:00:00+02:00,0:30:00,1.0\n"
    ).encode()
    records, errors = parse_csv(content)
    assert len(records) == 1
    assert errors == [
        "invalid duration: 'довго' (line 2)",
        "started_at has no timezone offset (line 3)",
    ]


def test_same_row_same_hash_other_row_other_hash() -> None:
    header = "activity,started_at,duration,distance_km\n"
    row = "swimming,2026-12-01T07:00:00+02:00,0:45:00,1.5\n"
    (first,), _ = parse_csv((header + row).encode())
    (again,), _ = parse_csv((header + row).encode())
    (other,), _ = parse_csv((header + row.replace("1.5", "1.6")).encode())
    assert first.source_hash == again.source_hash != other.source_hash


def test_csv_without_required_columns() -> None:
    with pytest.raises(ParseError, match="duration, distance_km"):
        parse_csv(b"activity,started_at\nrun,2026-12-01T07:00:00Z\n")


@pytest.mark.parametrize(
    ("raw", "seconds"), [("1:05:30", 3930), ("45:00", 2700), ("2730", 2730), (" 0:30:00 ", 1800)]
)
def test_duration_formats(raw: str, seconds: int) -> None:
    assert parse_duration(raw) == seconds


@pytest.mark.parametrize("raw", ["", "1:2:3:4", "a:b", "-5"])
def test_bad_duration(raw: str) -> None:
    with pytest.raises(ValueError, match="invalid duration"):
        parse_duration(raw)


# ─────────────────────────────────────────────────────── каталог файлів


@pytest.fixture
def exports(tmp_path: Path) -> Path:
    athlete = tmp_path / "a@x.dev"
    athlete.mkdir()
    (athlete / "b.gpx").write_bytes(TRACK)
    (athlete / "a.csv").write_text(
        "activity,started_at,duration,distance_km\nswim,2026-12-01T07:00:00Z,0:30:00,1\n"
    )
    (athlete / "notes.txt").write_text("не експорт")
    (athlete / "broken.gpx").write_text("<gpx")
    (tmp_path / "stray.gpx").write_bytes(TRACK)  # поза каталогом спортсмена
    return tmp_path


def test_discover_finds_supported_files_in_order(exports: Path) -> None:
    assert [p.name for p in discover(exports)] == ["a.csv", "b.gpx", "broken.gpx"]


def test_discover_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(ParseError, match="not found"):
        list(discover(tmp_path / "nope"))


def test_parse_file_never_raises(exports: Path) -> None:
    parsed = parse_file(exports / "a@x.dev" / "broken.gpx")
    assert parsed.owner == "a@x.dev"
    assert parsed.records == []
    assert parsed.errors[0].startswith("invalid GPX")


def test_parsed_file_survives_pickling(exports: Path) -> None:
    """Результат повертається з дочірнього процесу, тож мусить серіалізуватися."""
    parsed = parse_file(exports / "a@x.dev" / "b.gpx")
    assert pickle.loads(pickle.dumps(parsed)) == parsed  # noqa: S301 — власні дані


def test_parallel_parsing_keeps_order_and_results(exports: Path) -> None:
    paths = list(discover(exports)) * 5
    sequential = list(parse_files(paths, workers=1))
    parallel = list(parse_files(paths, workers=2, chunk_size=2))
    assert parallel == sequential


def test_csv_offsets_are_preserved() -> None:
    records, _ = parse_csv(
        b"activity,started_at,duration,distance_km\nswim,2026-12-01T07:00:00+05:30,30:00,1\n"
    )
    assert records[0].started_at.tzinfo == timezone(timedelta(hours=5, minutes=30))


# ─────────────────────────────────────────── власний розбір GPX проти gpxpy


def test_stream_parser_matches_gpxpy(tmp_path: Path) -> None:
    """Власний потоковий розбір дає ті самі числа, що й бібліотека gpxpy."""
    import gpxpy

    from trainlog.sources.synthetic import write_exports

    write_exports(tmp_path, ["a@x.dev", "b@x.dev"], per_athlete=15)
    compared = 0
    for path in sorted(tmp_path.rglob("*.gpx")):
        content = path.read_bytes()
        try:
            reference = gpxpy.parse(content.decode())
        except Exception:
            with pytest.raises(ParseError):
                parse_gpx(content)
            continue
        times = [p.time for t in reference.tracks for s in t.segments for p in s.points if p.time]
        if len(times) < 2:
            continue
        ours = parse_gpx(content)
        assert ours.distance_m == round(float(reference.length_2d()), 1)
        assert ours.started_at == times[0].astimezone(UTC)
        assert ours.duration_s == round((times[-1] - times[0]).total_seconds())
        assert ours.activity == reference.tracks[0].type
        compared += 1
    assert compared >= 20


def test_segments_are_not_joined() -> None:
    """Розрив між сегментами треку (пауза запису) не додає дистанції."""
    track = (
        b'<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><type>run</type>'
        b'<trkseg><trkpt lat="46.0" lon="30.0"><time>2026-12-01T07:00:00Z</time></trkpt>'
        b'<trkpt lat="46.009" lon="30.0"><time>2026-12-01T07:05:00Z</time></trkpt></trkseg>'
        b'<trkseg><trkpt lat="47.0" lon="31.0"><time>2026-12-01T08:00:00Z</time></trkpt>'
        b'<trkpt lat="47.009" lon="31.0"><time>2026-12-01T08:05:00Z</time></trkpt></trkseg>'
        b"</trk></gpx>"
    )
    record = parse_gpx(track)
    assert record.distance_m == pytest.approx(2000, rel=0.01)
    assert record.duration_s == 3900


def test_type_outside_track_is_ignored() -> None:
    track = (
        b"<gpx><wpt lat='1' lon='1'><type>yoga</type></wpt><trk><type>cycling</type><trkseg>"
        b'<trkpt lat="46.0" lon="30.0"><time>2026-12-01T07:00:00Z</time></trkpt>'
        b'<trkpt lat="46.001" lon="30.0"><time>2026-12-01T07:01:00Z</time></trkpt>'
        b"</trkseg></trk></gpx>"
    )
    assert parse_gpx(track).activity == "cycling"


@pytest.mark.parametrize(
    "attack",
    [
        # «Billion laughs»: сутності, що розгортаються в гігабайти.
        b'<?xml version="1.0"?><!DOCTYPE g [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
        b"<gpx>&b;</gpx>",
        # XXE: спроба прочитати файл сервера через зовнішню сутність.
        b'<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        b"<gpx><trk><type>&x;</type></trk></gpx>",
        # DTD навіть без сутностей не потрібне треку.
        b'<?xml version="1.0"?><!DOCTYPE gpx SYSTEM "http://evil.example/gpx.dtd"><gpx/>',
    ],
)
def test_xml_attacks_are_rejected(attack: bytes) -> None:
    with pytest.raises(ParseError, match="not allowed"):
        parse_gpx(attack)


def test_point_without_coordinates() -> None:
    with pytest.raises(ParseError, match="invalid GPX"):
        parse_gpx(
            b"<gpx><trk><trkseg><trkpt lat='1'><time>2026-12-01T07:00:00Z</time></trkpt>"
            b"</trkseg></trk></gpx>"
        )
