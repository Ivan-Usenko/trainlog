"""Моделі читання: те, що сервіси віддають назовні, разом з ідентифікаторами.

Доменні класи ідентифікаторів не мають — це властивість рядка в таблиці.
API ж мусить посилатися на конкретні записи, тож між доменом і HTTP стоять
ці прості незмінні структури.
"""

from dataclasses import dataclass
from datetime import date, datetime

from trainlog.domain.models import ActivityType, PlannedStatus, Role


@dataclass(frozen=True, slots=True)
class Viewer:
    """Хто виконує запит. Від нього залежить, що видно і що дозволено."""

    id: int
    role: Role
    email: str

    @property
    def is_coach(self) -> bool:
        return self.role is Role.COACH


@dataclass(frozen=True, slots=True)
class UserView:
    id: int
    email: str
    display_name: str
    role: Role


@dataclass(frozen=True, slots=True)
class PlanView:
    id: int
    coach_id: int
    title: str
    starts_on: date
    ends_on: date
    members: int


@dataclass(frozen=True, slots=True)
class PlannedWorkoutView:
    id: int
    plan_id: int
    scheduled_on: date
    activity: ActivityType
    target_distance_m: float | None
    target_duration_s: int | None
    status: PlannedStatus
    workout_id: int | None
    completed_at: datetime | None


@dataclass(frozen=True, slots=True)
class Completion:
    """Результат ключової операції.

    changed=False — повтор того самого запиту: стан уже був таким, нічого
    не змінилося (ідемпотентність).
    """

    planned: PlannedWorkoutView
    target_met: bool
    changed: bool


@dataclass(frozen=True, slots=True)
class WorkoutView:
    id: int
    athlete_id: int
    activity: ActivityType
    started_at: datetime
    duration_s: int
    distance_m: float


@dataclass(frozen=True, slots=True)
class Page[T]:
    """Сторінка результатів разом із загальною кількістю за тими самими фільтрами."""

    items: list[T]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class PageRequest:
    limit: int = 20
    offset: int = 0

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if self.offset < 0:
            raise ValueError("offset must not be negative")


@dataclass(frozen=True, slots=True)
class WorkoutFilter:
    activity: ActivityType | None = None
    date_from: date | None = None
    date_to: date | None = None
    sort: str = "-started_at"


@dataclass(frozen=True, slots=True)
class PlannedFilter:
    status: PlannedStatus | None = None
    date_from: date | None = None
    date_to: date | None = None
