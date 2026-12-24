"""Памʼять імпорту: ледачий конвеєр проти жадібного «спершу прочитати все».

Ледачий — як у застосунку: генератори передають файл за файлом, і в памʼяті
щоразу лише один файл і пачка записів. Жадібний — поширений наївний варіант:
прочитати всі файли в список, розібрати всі, а тоді записати.

Запуск:
    python scripts/memory_lazy_vs_eager.py
    python scripts/memory_lazy_vs_eager.py --athletes 8 --per-athlete 240

Пік памʼяті вимірює tracemalloc; запис у базу замінено лічильником, щоб
вимірювалася памʼять самого конвеєра, а не драйвера бази.
"""

import argparse
import logging
import tempfile
import time
import tracemalloc
from collections.abc import Callable, Iterable
from pathlib import Path

from trainlog.domain.models import Workout
from trainlog.services.importer import ImportStats, WorkoutImporter
from trainlog.services.seeding import athlete_emails
from trainlog.sources.files import discover, parse_content, parse_files
from trainlog.sources.synthetic import write_exports


class Directory:
    def __init__(self, emails: list[str]) -> None:
        self._ids = {email: n for n, email in enumerate(emails, start=1)}

    def athlete_ids_by_email(self) -> dict[str, int]:
        return self._ids


class CountingSink:
    """Приймає потік тренувань, нічого не зберігаючи."""

    def add_many(self, workouts: Iterable[Workout]) -> int:
        return sum(1 for _ in workouts)


class ListSink:
    """Жадібний запис: спершу зібрати все в список."""

    def add_many(self, workouts: Iterable[Workout]) -> int:
        return len(list(workouts))


def lazy(root: Path, emails: list[str]) -> ImportStats:
    return WorkoutImporter(Directory(emails), CountingSink()).run(parse_files(discover(root)))


def eager(root: Path, emails: list[str]) -> ImportStats:
    paths = list(discover(root))
    contents = [(path, path.read_bytes()) for path in paths]  # усі файли в памʼяті
    parsed = [parse_content(p.name, p.parent.name, c) for p, c in contents]
    return WorkoutImporter(Directory(emails), ListSink()).run(parsed)


def measure(
    run: Callable[[Path, list[str]], ImportStats], root: Path, emails: list[str]
) -> tuple[ImportStats, float, float]:
    tracemalloc.start()
    started = time.perf_counter()
    stats = run(root, emails)
    seconds = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return stats, peak / 1024 / 1024, seconds


def main() -> None:
    parser = argparse.ArgumentParser(description="Пік памʼяті: ледачий і жадібний імпорт")
    parser.add_argument("--athletes", type=int, default=8)
    parser.add_argument("--per-athlete", type=int, default=120)
    args = parser.parse_args()
    # Відхилені записи тут навмисні (битий рядок, обірваний файл): не засмічуємо вивід.
    logging.getLogger("trainlog.services.importer").setLevel(logging.ERROR)

    emails = athlete_emails(args.athletes)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_exports(root, emails, per_athlete=args.per_athlete)
        size_mb = sum(p.stat().st_size for p in root.rglob("*") if p.is_file()) / 1024 / 1024
        lazy_stats, lazy_peak, lazy_s = measure(lazy, root, emails)
        eager_stats, eager_peak, eager_s = measure(eager, root, emails)

    if lazy_stats.imported != eager_stats.imported:
        raise SystemExit("способи дали різний результат — вимір недійсний")
    print(f"Файлів: {lazy_stats.files}, записів: {lazy_stats.records}, ", end="")
    print(f"обсяг на диску: {size_mb:.1f} МБ\n")
    print("| Спосіб | Пік памʼяті | Час |")
    print("|---|---:|---:|")
    print(f"| ледачий (генератори) | {lazy_peak:.1f} МБ | {lazy_s:.2f} с |")
    print(f"| жадібний (усе в списки) | {eager_peak:.1f} МБ | {eager_s:.2f} с |")
    print(f"\nЖадібний підхід потребує в {eager_peak / lazy_peak:.0f} разів більше памʼяті.")


if __name__ == "__main__":
    main()
