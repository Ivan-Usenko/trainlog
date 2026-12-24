"""Доменна модель: користувачі, тренування, плани й правила їх зміни.

Модуль залежить лише від стандартної бібліотеки: ні бази даних, ні HTTP.
Правила перевіряються в __post_init__, тож некоректний обʼєкт неможливо
навіть створити, а зміни стану роблять методи, що повертають новий обʼєкт.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum

from trainlog.errors import ConflictError, RuleViolationError

MAX_WORKOUT_DURATION = timedelta(hours=48)
MAX_DISTANCE_M = 1_000_000.0  # 1000 км — більше за будь-яке справжнє тренування
MAX_TITLE_LENGTH = 200

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class Role(StrEnum):
    """Роль користувача визначає, що йому дозволено."""

    COACH = "coach"  # створює плани й призначає їх спортсменам
    ATHLETE = "athlete"  # імпортує тренування й виконує плани


class ActivityType(StrEnum):
    RUN = "run"
    RIDE = "ride"
    WALK = "walk"
    HIKE = "hike"
    SWIM = "swim"


class PlannedStatus(StrEnum):
    PLANNED = "planned"
    COMPLETED = "completed"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class User:
    email: str
    display_name: str
    role: Role

    def __post_init__(self) -> None:
        if not _EMAIL.fullmatch(self.email):
            raise ValueError(f"invalid email: {self.email!r}")
        if not self.display_name.strip():
            raise ValueError("display_name must not be empty")


@dataclass(frozen=True, slots=True)
class Workout:
    """Виконане тренування, імпортоване з файлу трекера."""

    athlete_id: int
    activity: ActivityType
    started_at: datetime
    duration_s: int
    distance_m: float
    source_hash: str  # sha256 файлу GPX або рядка CSV: той самий запис двічі не імпортується

    def __post_init__(self) -> None:
        if self.started_at.tzinfo is None:
            raise ValueError("started_at must be timezone-aware")
        if not 0 < self.duration_s <= MAX_WORKOUT_DURATION.total_seconds():
            raise ValueError(f"duration_s out of range: {self.duration_s}")
        if not 0 <= self.distance_m <= MAX_DISTANCE_M:
            raise ValueError(f"distance_m out of range: {self.distance_m}")
        if not _SHA256.fullmatch(self.source_hash):
            raise ValueError("source_hash must be a lowercase sha256 hex digest")

    @property
    def finished_at(self) -> datetime:
        return self.started_at + timedelta(seconds=self.duration_s)

    @property
    def pace_s_per_km(self) -> float | None:
        """Темп у секундах на кілометр; для тренування без дистанції — None."""
        if self.distance_m == 0:
            return None
        return self.duration_s / (self.distance_m / 1000)

    @property
    def speed_kmh(self) -> float:
        return (self.distance_m / 1000) / (self.duration_s / 3600)


@dataclass(frozen=True, slots=True)
class TrainingPlan:
    """План тренера на певний період."""

    coach_id: int
    title: str
    starts_on: date
    ends_on: date

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("title must not be empty")
        if len(self.title) > MAX_TITLE_LENGTH:
            raise ValueError(f"title longer than {MAX_TITLE_LENGTH} characters")
        if self.ends_on < self.starts_on:
            raise ValueError("ends_on must not be earlier than starts_on")

    def includes(self, day: date) -> bool:
        return self.starts_on <= day <= self.ends_on


@dataclass(frozen=True, slots=True)
class PlannedWorkout:
    """Тренування в плані. Ключова операція — complete: planned → completed."""

    plan_id: int
    scheduled_on: date
    activity: ActivityType
    target_distance_m: float | None = None
    target_duration_s: int | None = None
    status: PlannedStatus = PlannedStatus.PLANNED
    workout_id: int | None = None

    def __post_init__(self) -> None:
        if self.target_distance_m is None and self.target_duration_s is None:
            raise ValueError("at least one target (distance or duration) is required")
        if self.target_distance_m is not None and not (
            0 < self.target_distance_m <= MAX_DISTANCE_M
        ):
            raise ValueError("target_distance_m out of range")
        if self.target_duration_s is not None and not (
            0 < self.target_duration_s <= MAX_WORKOUT_DURATION.total_seconds()
        ):
            raise ValueError("target_duration_s out of range")
        # Виконане тренування завжди посилається на імпортоване, і лише воно.
        if (self.status is PlannedStatus.COMPLETED) != (self.workout_id is not None):
            raise ValueError("workout_id must be set exactly when status is completed")

    def complete(self, workout_id: int, activity: ActivityType) -> PlannedWorkout:
        """Зараховує імпортоване тренування до запланованого.

        Повтор із тим самим тренуванням нічого не змінює й не є помилкою:
        так операція стає ідемпотентною. Інше тренування до вже виконаного
        або пропущеного — конфлікт стану.
        """
        if self.status is PlannedStatus.COMPLETED:
            if self.workout_id == workout_id:
                return self
            raise ConflictError("planned workout is already completed by another workout")
        if self.status is PlannedStatus.SKIPPED:
            raise ConflictError("planned workout was skipped and cannot be completed")
        if activity is not self.activity:
            raise RuleViolationError(
                f"workout activity {activity} does not match planned {self.activity}"
            )
        return replace(self, status=PlannedStatus.COMPLETED, workout_id=workout_id)

    def skip(self) -> PlannedWorkout:
        """Позначає тренування пропущеним; повторний пропуск нічого не змінює."""
        if self.status is PlannedStatus.COMPLETED:
            raise ConflictError("completed workout cannot be skipped")
        return replace(self, status=PlannedStatus.SKIPPED)

    def target_met(self, distance_m: float, duration_s: int) -> bool:
        """Чи досягнуто всіх заданих цілей тренуванням із такою дистанцією й тривалістю."""
        distance_ok = self.target_distance_m is None or distance_m >= self.target_distance_m
        duration_ok = self.target_duration_s is None or duration_s >= self.target_duration_s
        return distance_ok and duration_ok
