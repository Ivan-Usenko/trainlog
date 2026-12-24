"""Порти сервісного шару: дані, якими обмінюються шари, і протоколи адаптерів.

Протоколи оголошено з боку споживача (сервісів): адаптери sources і storage
їм відповідають структурно, нічого не успадковуючи.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from trainlog.domain.models import PlannedWorkout, TrainingPlan, User, Workout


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
