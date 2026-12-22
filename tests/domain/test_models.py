"""Модульні тести доменної моделі: інваріанти й переходи стану."""

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime

import pytest

from trainlog.domain.models import (
    ActivityType,
    PlannedStatus,
    PlannedWorkout,
    Role,
    TrainingPlan,
    User,
    Workout,
)
from trainlog.errors import ConflictError, RuleViolationError

HASH = "a" * 64
START = datetime(2026, 12, 20, 7, 30, tzinfo=UTC)


def workout(**changes: object) -> Workout:
    fields: dict[str, object] = {
        "athlete_id": 1,
        "activity": ActivityType.RUN,
        "started_at": START,
        "duration_s": 1800,
        "distance_m": 5000.0,
        "source_hash": HASH,
    }
    fields.update(changes)
    return Workout(**fields)  # type: ignore[arg-type]


def planned(**changes: object) -> PlannedWorkout:
    fields: dict[str, object] = {
        "plan_id": 1,
        "scheduled_on": date(2026, 12, 20),
        "activity": ActivityType.RUN,
        "target_distance_m": 5000.0,
    }
    fields.update(changes)
    return PlannedWorkout(**fields)  # type: ignore[arg-type]


# ─────────────────────────────────────────────────────────── User


def test_user_is_created() -> None:
    user = User(email="coach@example.com", display_name="Тренер", role=Role.COACH)
    assert user.role is Role.COACH


@pytest.mark.parametrize("email", ["", "no-at-sign", "a@b", "a b@c.d"])
def test_user_rejects_bad_email(email: str) -> None:
    with pytest.raises(ValueError, match="email"):
        User(email=email, display_name="X", role=Role.ATHLETE)


def test_user_rejects_blank_name() -> None:
    with pytest.raises(ValueError, match="display_name"):
        User(email="a@b.cd", display_name="   ", role=Role.ATHLETE)


# ──────────────────────────────────────────────────────── Workout


def test_workout_derived_values() -> None:
    w = workout(duration_s=1800, distance_m=5000.0)
    assert w.pace_s_per_km == 360.0  # 6:00 на кілометр
    assert w.speed_kmh == 10.0
    assert w.finished_at == datetime(2026, 12, 20, 8, 0, tzinfo=UTC)


def test_workout_without_distance_has_no_pace() -> None:
    assert workout(distance_m=0.0).pace_s_per_km is None


def test_workout_is_immutable() -> None:
    with pytest.raises(FrozenInstanceError):
        workout().duration_s = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"started_at": datetime(2026, 12, 20, 7, 30)}, "timezone"),
        ({"duration_s": 0}, "duration_s"),
        ({"duration_s": 48 * 3600 + 1}, "duration_s"),
        ({"distance_m": -1.0}, "distance_m"),
        ({"distance_m": 1_000_001.0}, "distance_m"),
        ({"source_hash": "abc"}, "source_hash"),
        ({"source_hash": "A" * 64}, "source_hash"),
    ],
)
def test_workout_invariants(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        workout(**changes)


# ─────────────────────────────────────────────────── TrainingPlan


def test_plan_includes_its_period() -> None:
    plan = TrainingPlan(1, "Підготовка до 10 км", date(2026, 12, 1), date(2026, 12, 31))
    assert plan.includes(date(2026, 12, 1))
    assert plan.includes(date(2026, 12, 31))
    assert not plan.includes(date(2027, 1, 1))


@pytest.mark.parametrize(
    ("title", "starts", "ends", "message"),
    [
        ("  ", date(2026, 12, 1), date(2026, 12, 2), "title"),
        ("x" * 201, date(2026, 12, 1), date(2026, 12, 2), "title"),
        ("План", date(2026, 12, 2), date(2026, 12, 1), "ends_on"),
    ],
)
def test_plan_invariants(title: str, starts: date, ends: date, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        TrainingPlan(1, title, starts, ends)


# ───────────────────────────────────────────── PlannedWorkout: створення


def test_planned_needs_a_target() -> None:
    with pytest.raises(ValueError, match="target"):
        planned(target_distance_m=None, target_duration_s=None)


@pytest.mark.parametrize(
    "changes",
    [
        {"target_distance_m": 0.0},
        {"target_distance_m": None, "target_duration_s": -5},
    ],
)
def test_planned_targets_must_be_positive(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="out of range"):
        planned(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": PlannedStatus.COMPLETED},  # виконане без тренування
        {"workout_id": 7},  # тренування без статусу «виконано»
    ],
)
def test_status_and_workout_are_consistent(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="workout_id"):
        planned(**changes)


# ─────────────────────────────────────── PlannedWorkout: ключова операція


def test_complete_moves_to_completed() -> None:
    before = planned()
    after = before.complete(workout_id=7, activity=ActivityType.RUN)
    assert after.status is PlannedStatus.COMPLETED
    assert after.workout_id == 7
    assert before.status is PlannedStatus.PLANNED  # оригінал не змінився


def test_complete_is_idempotent() -> None:
    done = planned().complete(7, ActivityType.RUN)
    assert done.complete(7, ActivityType.RUN) == done


def test_complete_with_another_workout_is_conflict() -> None:
    done = planned().complete(7, ActivityType.RUN)
    with pytest.raises(ConflictError, match="another workout"):
        done.complete(8, ActivityType.RUN)


def test_skipped_cannot_be_completed() -> None:
    with pytest.raises(ConflictError, match="skipped"):
        planned().skip().complete(7, ActivityType.RUN)


def test_activity_must_match() -> None:
    with pytest.raises(RuleViolationError, match="does not match"):
        planned(activity=ActivityType.SWIM).complete(7, ActivityType.RUN)


def test_skip_is_idempotent() -> None:
    skipped = planned().skip()
    assert skipped.status is PlannedStatus.SKIPPED
    assert skipped.skip() == skipped


def test_completed_cannot_be_skipped() -> None:
    with pytest.raises(ConflictError, match="cannot be skipped"):
        planned().complete(7, ActivityType.RUN).skip()


# ──────────────────────────────────────────────────── досягнення цілі


@pytest.mark.parametrize(
    ("targets", "distance", "duration", "met"),
    [
        ({"target_distance_m": 5000.0}, 5000.0, 1, True),
        ({"target_distance_m": 5000.0}, 4999.0, 9999, False),
        ({"target_distance_m": None, "target_duration_s": 1800}, 0.0, 1800, True),
        ({"target_distance_m": 5000.0, "target_duration_s": 1800}, 6000.0, 1700, False),
    ],
)
def test_target_met(targets: dict[str, object], distance: float, duration: int, met: bool) -> None:
    plan_item = planned(**targets)
    assert plan_item.target_met(workout(distance_m=distance, duration_s=duration)) is met
