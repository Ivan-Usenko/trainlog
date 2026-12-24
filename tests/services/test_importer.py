"""Модульні тести конвеєра імпорту з підставними сховищами (без бази)."""

from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trainlog.domain.models import ActivityType, Workout
from trainlog.services.importer import ImportStats, WorkoutImporter, normalize_activity
from trainlog.services.ports import ParsedFile, RawWorkout

START = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)


class FakeAthletes:
    def athlete_ids_by_email(self) -> dict[str, int]:
        return {"a@x.dev": 1, "b@x.dev": 2}


class FakeSink:
    """Записує все, що отримав; дублікатом вважає повтор source_hash."""

    def __init__(self) -> None:
        self.stored: list[Workout] = []
        self.consumed_lazily = False

    def add_many(self, workouts: Iterable[Workout]) -> int:
        self.consumed_lazily = isinstance(workouts, Iterator)
        seen = {w.source_hash for w in self.stored}
        written = 0
        for workout in workouts:
            if workout.source_hash not in seen:
                self.stored.append(workout)
                seen.add(workout.source_hash)
                written += 1
        return written


def raw(n: int, activity: str = "running", **changes: object) -> RawWorkout:
    fields: dict[str, object] = {
        "activity": activity,
        "started_at": START + timedelta(days=n),
        "duration_s": 1800,
        "distance_m": 5000.0,
        "source_hash": f"{n:064x}",
    }
    fields.update(changes)
    return RawWorkout(**fields)  # type: ignore[arg-type]


def parsed(owner: str, *records: RawWorkout, errors: list[str] | None = None) -> ParsedFile:
    return ParsedFile(Path(f"{owner}/file.gpx"), owner, list(records), errors or [])


def run(*files: ParsedFile) -> tuple[FakeSink, ImportStats]:
    sink = FakeSink()
    stats = WorkoutImporter(FakeAthletes(), sink).run(iter(files))
    return sink, stats


def test_good_records_are_stored() -> None:
    sink, stats = run(parsed("a@x.dev", raw(1), raw(2)), parsed("b@x.dev", raw(3)))
    assert [w.athlete_id for w in sink.stored] == [1, 1, 2]
    assert stats.files == 2
    assert (stats.records, stats.imported, stats.rejected) == (3, 3, 0)


def test_activity_synonyms_are_normalized() -> None:
    sink, _ = run(parsed("a@x.dev", raw(1, "Cycling"), raw(2, "open-water swimming")))
    assert [w.activity for w in sink.stored] == [ActivityType.RIDE, ActivityType.SWIM]


def test_bad_records_are_counted_not_fatal() -> None:
    sink, stats = run(
        parsed("a@x.dev", raw(1), raw(2, "yoga"), raw(3, duration_s=0)),
        parsed("a@x.dev", errors=["invalid GPX: truncated"]),
        parsed("ghost@x.dev", raw(4)),
        parsed("b@x.dev", raw(5)),
    )
    assert len(sink.stored) == 2
    assert stats.records == 6
    assert stats.rejected == 4
    assert stats.reasons == {
        "unknown activity": 1,
        "duration_s out of range": 1,
        "invalid GPX": 1,
        "unknown athlete": 1,
    }
    assert stats.rejected_share == pytest.approx(66.7, abs=0.1)


def test_duplicates_are_counted() -> None:
    _, stats = run(parsed("a@x.dev", raw(1), raw(1), raw(2)))
    assert (stats.imported, stats.duplicates) == (2, 1)


def test_sink_receives_a_lazy_stream() -> None:
    sink, _ = run(parsed("a@x.dev", raw(1)))
    assert sink.consumed_lazily


def test_empty_import() -> None:
    _, stats = run()
    assert (stats.files, stats.records, stats.rejected_share) == (0, 0, 0.0)


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        ("run", ActivityType.RUN),
        (" Hiking ", ActivityType.HIKE),
        ("road-biking", ActivityType.RIDE),
    ],
)
def test_normalize_activity(raw_value: str, expected: ActivityType) -> None:
    assert normalize_activity(raw_value) is expected


def test_unknown_activity() -> None:
    with pytest.raises(ValueError, match="unknown activity"):
        normalize_activity("chess")
