"""Профілювання розбору GPX: бібліотека gpxpy («до») проти власного розбору («після»).

Запуск:
    python scripts/profile_import.py                 # згенерує ~800 файлів у тимчасовий каталог
    python scripts/profile_import.py --dir data/imports

Друкує звіт у Markdown для docs/performance.md: час, кількість викликів
функцій і найдорожчі функції за cProfile для обох варіантів.
"""

import argparse
import cProfile
import hashlib
import io
import pstats
import tempfile
import time
from collections.abc import Callable
from datetime import UTC
from pathlib import Path

import gpxpy

from trainlog.errors import ParseError
from trainlog.services.ports import RawWorkout
from trainlog.services.seeding import athlete_emails
from trainlog.sources.gpx import parse_gpx
from trainlog.sources.synthetic import write_exports


def parse_gpx_with_gpxpy(content: bytes) -> RawWorkout:
    """Попередня реалізація (до оптимізації) — для порівняння."""
    try:
        gpx = gpxpy.parse(content.decode("utf-8"))
    except Exception as exc:
        raise ParseError(str(exc)) from exc
    times = [p.time for t in gpx.tracks for s in t.segments for p in s.points if p.time]
    if len(times) < 2:
        raise ParseError("track has fewer than 2 timestamped points")
    return RawWorkout(
        activity=(gpx.tracks[0].type or "") if gpx.tracks else "",
        started_at=times[0].astimezone(UTC),
        duration_s=round((times[-1] - times[0]).total_seconds()),
        distance_m=round(float(gpx.length_2d()), 1),
        source_hash=hashlib.sha256(content).hexdigest(),
    )


def run_all(parse: Callable[[bytes], RawWorkout], contents: list[bytes]) -> int:
    parsed = 0
    for content in contents:
        try:
            parse(content)
            parsed += 1
        except ParseError:
            pass
    return parsed


def best_time(parse: Callable[[bytes], RawWorkout], contents: list[bytes], runs: int) -> float:
    timings = []
    for _ in range(runs):
        started = time.perf_counter()
        run_all(parse, contents)
        timings.append(time.perf_counter() - started)
    return min(timings)


def profile(parse: Callable[[bytes], RawWorkout], contents: list[bytes]) -> tuple[int, str]:
    profiler = cProfile.Profile()
    profiler.runcall(run_all, parse, contents)
    stats = pstats.Stats(profiler)
    out = io.StringIO()
    stats.stream = out  # type: ignore[attr-defined]
    stats.strip_dirs().sort_stats("tottime").print_stats(6)
    lines = [line for line in out.getvalue().splitlines() if line.strip()]
    table_start = next(i for i, line in enumerate(lines) if line.lstrip().startswith("ncalls"))
    return stats.total_calls, "\n".join(lines[table_start:])  # type: ignore[attr-defined]


def main() -> None:
    parser = argparse.ArgumentParser(description="Профілювання розбору GPX до і після")
    parser.add_argument("--dir", type=Path, default=None, help="каталог з експортами")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        root = args.dir or Path(tmp)
        if args.dir is None:
            write_exports(root, athlete_emails(8), per_athlete=120)
        contents = [p.read_bytes() for p in sorted(root.rglob("*.gpx"))]

    points = sum(c.count(b"<trkpt") for c in contents)
    before = best_time(parse_gpx_with_gpxpy, contents, args.runs)
    after = best_time(parse_gpx, contents, args.runs)
    before_calls, before_top = profile(parse_gpx_with_gpxpy, contents)
    after_calls, after_top = profile(parse_gpx, contents)

    print(f"Файлів GPX: {len(contents)}, точок: {points:,}".replace(",", " "))
    print(f"Найкращий із {args.runs} запусків, один процес.\n")
    print("| | gpxpy (до) | власний розбір (після) |")
    print("|---|---:|---:|")
    print(f"| Час | {before:.2f} с | {after:.2f} с |")
    print(f"| Викликів функцій | {before_calls:,} | {after_calls:,} |".replace(",", " "))
    print(f"| Прискорення | | ×{before / after:.1f} |\n")
    print("Найдорожчі функції до (за власним часом):\n```\n" + before_top + "\n```\n")
    print("Найдорожчі функції після:\n```\n" + after_top + "\n```")


if __name__ == "__main__":
    main()
