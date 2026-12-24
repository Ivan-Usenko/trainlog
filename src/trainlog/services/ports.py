"""Порти сервісного шару: дані, якими обмінюються шари, і протоколи адаптерів.

Протоколи оголошено з боку споживача (сервісів): адаптери sources і storage
їм відповідають структурно, нічого не успадковуючи. Кожен сервіс залежить
лише від потрібних йому методів (розділення інтерфейсів).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from trainlog.domain.models import PlannedWorkout, TrainingPlan, User, Workout
from trainlog.services.views import (
    Page,
    PageRequest,
    PlannedFilter,
    PlannedWorkoutView,
    PlanView,
    UserView,
    Viewer,
    WorkoutFilter,
    WorkoutView,
)


@dataclass(frozen=True, slots=True)
class RawWorkout:
    """Тренування, як його прочитано з файлу, ще без привʼязки до спортсмена."""

    activity: str
    started_at: datetime
    duration_s: int
    distance_m: float
    source_hash: str


@dataclass(frozen=True, slots=True)
class ParsedFile:
    """Результат розбору одного файлу: записи й помилки окремих записів.

    `owner` — назва каталогу, у якому лежить файл: email спортсмена.
    Файл, що не розібрався зовсім, має порожні records і одну помилку.
    """

    path: Path
    owner: str
    records: list[RawWorkout] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ───────────────────────────────────────────────────── імпорт і seed


class AthleteDirectory(Protocol):
    def athlete_ids_by_email(self) -> dict[str, int]: ...


class WorkoutSink(Protocol):
    def add_many(self, workouts: Iterable[Workout]) -> int:
        """Записує тренування, пропускаючи дублікати; повертає кількість записаних."""
        ...


class UserStore(Protocol):
    def add(self, user: User, password_hash: str) -> int: ...

    def athlete_ids_by_email(self) -> dict[str, int]: ...

    def ids_by_email(self) -> dict[str, int]: ...


class PlanStore(Protocol):
    def add_plan(self, plan: TrainingPlan, member_ids: Iterable[int]) -> int: ...

    def add_planned(self, planned: PlannedWorkout) -> int: ...


# ───────────────────────────────────────────────────────────────── API


class UserRepository(Protocol):
    def add(self, user: User, password_hash: str) -> int: ...

    def get(self, user_id: int) -> UserView | None: ...

    def credentials(self, email: str) -> tuple[UserView, str] | None:
        """Користувач і хеш його пароля — лише для перевірки входу."""
        ...


class PlanRepository(Protocol):
    def add_plan(self, plan: TrainingPlan, member_ids: Iterable[int]) -> int: ...

    def get_visible(self, viewer: Viewer, plan_id: int) -> PlanView | None:
        """План, якщо він належить тренеру-автору або спортсмен — його учасник."""
        ...

    def list_visible(
        self, viewer: Viewer, page: PageRequest, active_on: date | None
    ) -> Page[PlanView]: ...

    def update_plan(self, plan_id: int, title: str, starts_on: date, ends_on: date) -> None: ...

    def delete_plan(self, plan_id: int) -> None: ...

    def has_completed(self, plan_id: int) -> bool: ...

    def members(self, plan_id: int) -> list[UserView]: ...

    def add_member(self, plan_id: int, athlete_id: int) -> None: ...

    def remove_member(self, plan_id: int, athlete_id: int) -> bool: ...

    def add_planned(self, planned: PlannedWorkout) -> int: ...

    def get_planned(self, planned_id: int) -> PlannedWorkoutView | None: ...

    def list_planned(
        self, plan_id: int, page: PageRequest, filters: PlannedFilter
    ) -> Page[PlannedWorkoutView]: ...

    def update_planned(self, planned_id: int, planned: PlannedWorkout) -> None: ...

    def delete_planned(self, planned_id: int) -> None: ...

    def try_complete(self, planned_id: int, workout_id: int) -> bool:
        """Умовний перехід planned → completed одним UPDATE … WHERE status = 'planned'.

        False — рядок уже не в стані planned (його змінив паралельний запит).
        Тренування, вже зараховане до іншого пункту плану, — ConflictError.
        """
        ...

    def try_skip(self, planned_id: int) -> bool: ...


class WorkoutLookup(Protocol):
    """Те, що потрібно від тренувань ключовій операції, — і нічого більше."""

    def get_own(self, athlete_id: int, workout_id: int) -> WorkoutView | None: ...

    def is_counted_in_plan(self, workout_id: int) -> bool: ...


class WorkoutRepository(Protocol):
    def add_many(self, workouts: Iterable[Workout]) -> int: ...

    def get_own(self, athlete_id: int, workout_id: int) -> WorkoutView | None: ...

    def list_own(
        self, athlete_id: int, page: PageRequest, filters: WorkoutFilter
    ) -> Page[WorkoutView]: ...

    def is_counted_in_plan(self, workout_id: int) -> bool: ...

    def delete(self, workout_id: int) -> None: ...
