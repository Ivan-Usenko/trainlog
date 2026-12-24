"""Конвеєр імпорту: розібрані файли → доменні тренування → сховище.

Етапи ледачі: файл розбирається, перевіряється й іде в пачку для запису,
поки наступний ще не прочитано. Споживання памʼяті залежить від розміру
пачки, а не від кількості файлів.
"""

import logging
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from trainlog.domain.models import ActivityType, Workout
from trainlog.services.ports import AthleteDirectory, ParsedFile, RawWorkout, WorkoutSink

logger = logging.getLogger(__name__)

# Як різні трекери називають ті самі види активності.
ACTIVITY_ALIASES: dict[str, ActivityType] = {
    "running": ActivityType.RUN,
    "trail_running": ActivityType.RUN,
    "cycling": ActivityType.RIDE,
    "biking": ActivityType.RIDE,
    "road_biking": ActivityType.RIDE,
    "walking": ActivityType.WALK,
    "hiking": ActivityType.HIKE,
    "swimming": ActivityType.SWIM,
    "open_water_swimming": ActivityType.SWIM,
}


def normalize_activity(raw: str) -> ActivityType:
    key = raw.strip().lower().replace(" ", "_").replace("-", "_")
    if key in ActivityType.__members__.values():
        return ActivityType(key)
    try:
        return ACTIVITY_ALIASES[key]
    except KeyError:
        raise ValueError(f"unknown activity: {raw!r}") from None


@dataclass
class ImportStats:
    files: int = 0
    records: int = 0
    imported: int = 0
    duplicates: int = 0
    rejected: int = 0
    reasons: Counter[str] = field(default_factory=Counter)

    @property
    def rejected_share(self) -> float:
        """Частка відхилених записів, %."""
        return 100 * self.rejected / self.records if self.records else 0.0


class WorkoutImporter:
    """Перетворює розібрані файли на доменні тренування й передає їх сховищу."""

    def __init__(self, athletes: AthleteDirectory, sink: WorkoutSink) -> None:
        self._athletes = athletes
        self._sink = sink

    def run(self, parsed: Iterable[ParsedFile]) -> ImportStats:
        stats = ImportStats()
        athlete_ids = self._athletes.athlete_ids_by_email()
        stats.imported = self._sink.add_many(self._workouts(parsed, athlete_ids, stats))
        stats.duplicates = stats.records - stats.rejected - stats.imported
        logger.info(
            "імпорт завершено: файлів %d, записів %d, записано %d, дублікатів %d, відхилено %d",
            stats.files,
            stats.records,
            stats.imported,
            stats.duplicates,
            stats.rejected,
        )
        return stats

    def _workouts(
        self, parsed: Iterable[ParsedFile], athlete_ids: dict[str, int], stats: ImportStats
    ) -> Iterator[Workout]:
        for file in parsed:
            stats.files += 1
            for error in file.errors:
                stats.records += 1
                self._reject(stats, file, error)
            athlete_id = athlete_ids.get(file.owner)
            for record in file.records:
                stats.records += 1
                if athlete_id is None:
                    self._reject(stats, file, f"unknown athlete: {file.owner}")
                    continue
                try:
                    yield self._workout(athlete_id, record)
                except ValueError as exc:
                    self._reject(stats, file, str(exc))

    @staticmethod
    def _workout(athlete_id: int, record: RawWorkout) -> Workout:
        return Workout(
            athlete_id=athlete_id,
            activity=normalize_activity(record.activity),
            started_at=record.started_at,
            duration_s=record.duration_s,
            distance_m=record.distance_m,
            source_hash=record.source_hash,
        )

    @staticmethod
    def _reject(stats: ImportStats, file: ParsedFile, reason: str) -> None:
        """Некоректний запис не зупиняє імпорт: його враховують і пропускають."""
        stats.rejected += 1
        stats.reasons[reason.split(":")[0]] += 1
        logger.warning("відхилено запис із %s/%s: %s", file.owner, file.path.name, reason)
