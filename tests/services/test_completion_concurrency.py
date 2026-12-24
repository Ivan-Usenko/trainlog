"""Паралельні звернення до ключової операції на справжній PostgreSQL.

Кожен потік — окрема транзакція, як окремий запит до API. Щоб гонка
відбувалася гарантовано, а не випадково, потоки зупиняються на барʼєрі
між читанням стану й записом: обидва бачать «planned», і лише тоді обидва
намагаються записати.
"""

import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from trainlog.domain.models import (
    ActivityType,
    PlannedStatus,
    PlannedWorkout,
    Role,
    TrainingPlan,
    User,
    Workout,
)
from trainlog.errors import ConflictError
from trainlog.services.completion import CompletionService
from trainlog.services.views import Completion, Viewer
from trainlog.storage.db import make_session_factory, session_scope
from trainlog.storage.models import PlannedWorkoutRow, WorkoutRow
from trainlog.storage.repositories import (
    SqlPlanRepository,
    SqlUserRepository,
    SqlWorkoutRepository,
)


@dataclass(frozen=True)
class World:
    factory: sessionmaker[Session]
    athlete: Viewer
    planned: list[int]
    workouts: list[int]


@pytest.fixture
def world(engine: Engine) -> Iterator[World]:
    """Зафіксовані в базі дані: потоки бачать лише те, що вже закомічено."""
    factory = make_session_factory(engine)
    with session_scope(factory) as session:
        users = SqlUserRepository(session)
        coach = users.add(User("coach@race.dev", "Тренер", Role.COACH), "hash")
        athlete = users.add(User("athlete@race.dev", "Спортсмен", Role.ATHLETE), "hash")
        plans = SqlPlanRepository(session)
        plan = plans.add_plan(
            TrainingPlan(coach, "Гонка", date(2026, 12, 1), date(2026, 12, 31)), [athlete]
        )
        planned = [
            plans.add_planned(PlannedWorkout(plan, date(2026, 12, d), ActivityType.RUN, 5000.0))
            for d in (2, 3)
        ]
        SqlWorkoutRepository(session).add_many(
            Workout(
                athlete,
                ActivityType.RUN,
                datetime(2026, 12, 2, h, tzinfo=UTC),
                1800,
                5000.0,
                f"{h:064x}",
            )
            for h in range(6, 16)
        )
        workouts = list(session.scalars(select(WorkoutRow.id).order_by(WorkoutRow.started_at)))
    yield World(factory, Viewer(athlete, Role.ATHLETE, "athlete@race.dev"), planned, workouts)
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE users, training_plans, workouts, import_runs RESTART IDENTITY CASCADE")
        )


class RacingPlans(SqlPlanRepository):
    """Репозиторій, що чекає на барʼєрі перед записом: гонка гарантована."""

    def __init__(self, session: Session, barrier: threading.Barrier) -> None:
        super().__init__(session)
        self._barrier = barrier

    def try_complete(self, planned_id: int, workout_id: int) -> bool:
        self._barrier.wait()
        return super().try_complete(planned_id, workout_id)


Outcome = Completion | ConflictError


def race(
    world: World, calls: list[tuple[int, int]], barrier: threading.Barrier | None
) -> list[Outcome]:
    """Запускає виклики complete одночасно, кожен у своїй транзакції."""
    outcomes: list[Outcome | None] = [None] * len(calls)
    start = threading.Barrier(len(calls))

    def worker(index: int, planned_id: int, workout_id: int) -> None:
        start.wait()
        try:
            with session_scope(world.factory) as session:
                plans = RacingPlans(session, barrier) if barrier else SqlPlanRepository(session)
                service = CompletionService(plans, SqlWorkoutRepository(session))
                outcomes[index] = service.complete(world.athlete, planned_id, workout_id)
        except ConflictError as exc:
            outcomes[index] = exc

    threads = [threading.Thread(target=worker, args=(i, *call)) for i, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(o is not None for o in outcomes), "потік не завершився"
    return [o for o in outcomes if o is not None]


def stored(world: World, planned_id: int) -> tuple[PlannedStatus, int | None]:
    with world.factory() as session:
        row = session.get_one(PlannedWorkoutRow, planned_id)
        return row.status, row.workout_id


def successes(outcomes: list[Outcome]) -> list[Completion]:
    return [o for o in outcomes if isinstance(o, Completion)]


# ──────────────────────────────────────────────────────────────── тести


def test_two_workouts_one_item_exactly_one_wins(world: World) -> None:
    item = world.planned[0]
    first, second = world.workouts[:2]
    outcomes = race(world, [(item, first), (item, second)], threading.Barrier(2, timeout=10))

    won = successes(outcomes)
    assert len(won) == 1
    assert sum(isinstance(o, ConflictError) for o in outcomes) == 1
    assert stored(world, item) == (PlannedStatus.COMPLETED, won[0].planned.workout_id)


def test_same_request_twice_is_applied_once(world: World) -> None:
    """Подвійне натискання кнопки: обидва запити успішні, змінює стан лише один."""
    item, workout = world.planned[0], world.workouts[0]
    outcomes = race(world, [(item, workout), (item, workout)], threading.Barrier(2, timeout=10))

    won = successes(outcomes)
    assert len(won) == 2
    assert sorted(c.changed for c in won) == [False, True]
    assert stored(world, item) == (PlannedStatus.COMPLETED, workout)


def test_one_workout_two_items_only_one_counts(world: World) -> None:
    """Обидва пункти ще planned, тож обидва проходять перевірки — рятує унікальний індекс."""
    workout = world.workouts[0]
    outcomes = race(
        world,
        [(world.planned[0], workout), (world.planned[1], workout)],
        threading.Barrier(2, timeout=10),
    )

    assert len(successes(outcomes)) == 1
    assert sum(isinstance(o, ConflictError) for o in outcomes) == 1
    statuses = {stored(world, p)[0] for p in world.planned}
    assert statuses == {PlannedStatus.COMPLETED, PlannedStatus.PLANNED}


def test_many_parallel_requests_one_winner(world: World) -> None:
    """Десять одночасних запитів з різними тренуваннями без штучного барʼєра."""
    item = world.planned[0]
    outcomes = race(world, [(item, w) for w in world.workouts], barrier=None)

    won = successes(outcomes)
    assert len(won) == 1
    assert len(outcomes) - len(won) == len(world.workouts) - 1
    assert stored(world, item) == (PlannedStatus.COMPLETED, won[0].planned.workout_id)
