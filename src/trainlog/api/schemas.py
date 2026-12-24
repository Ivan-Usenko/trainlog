"""Схеми HTTP-рівня: що API приймає й що повертає.

Це окремий опис від доменних класів і таблиць: схема відповіді визначає,
що бачить клієнт (наприклад, хеш пароля сюди ніколи не потрапляє), а схема
запиту — що він має право надіслати.
"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from trainlog.domain.models import ActivityType, PlannedStatus, Role
from trainlog.services.importer import ImportStats

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Strict(BaseModel):
    """Зайве поле в запиті — помилка 422, а не тихо проігнорована опечатка."""

    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ───────────────────────────────────────────────────────────── користувачі


class RegisterIn(Strict):
    email: EmailStr
    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    password: Annotated[str, Field(min_length=10, max_length=128)]


class UserOut(Out):
    id: int
    email: str
    display_name: str
    role: Role


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 — тип токена за OAuth2
    expires_in: int


# ────────────────────────────────────────────────────────────────── плани


class PlanIn(Strict):
    title: Title
    starts_on: date
    ends_on: date


class PlanPatch(Strict):
    title: Title | None = None
    starts_on: date | None = None
    ends_on: date | None = None


class PlanOut(Out):
    id: int
    coach_id: int
    title: str
    starts_on: date
    ends_on: date
    members: int


class PlannedIn(Strict):
    scheduled_on: date
    activity: ActivityType
    target_distance_m: Annotated[float, Field(gt=0, le=1_000_000)] | None = None
    target_duration_s: Annotated[int, Field(gt=0, le=48 * 3600)] | None = None


class PlannedPatch(Strict):
    scheduled_on: date | None = None
    activity: ActivityType | None = None
    target_distance_m: Annotated[float, Field(gt=0, le=1_000_000)] | None = None
    target_duration_s: Annotated[int, Field(gt=0, le=48 * 3600)] | None = None


class PlannedOut(Out):
    id: int
    plan_id: int
    scheduled_on: date
    activity: ActivityType
    target_distance_m: float | None
    target_duration_s: int | None
    status: PlannedStatus
    workout_id: int | None
    completed_at: datetime | None


class CompletionIn(Strict):
    workout_id: Annotated[int, Field(gt=0)]


class CompletionOut(BaseModel):
    planned_workout: PlannedOut
    target_met: bool = Field(description="чи досягнуто цілей пункту плану")
    changed: bool = Field(description="false — повторний запит, стан уже був таким")


# ───────────────────────────────────────────────────────────── тренування


class WorkoutOut(Out):
    id: int
    activity: ActivityType
    started_at: datetime
    duration_s: int
    distance_m: float


class ImportOut(BaseModel):
    files: int
    records: int
    imported: int
    duplicates: int
    rejected: int
    reasons: dict[str, int]

    @classmethod
    def of(cls, stats: ImportStats) -> "ImportOut":
        return cls(
            files=stats.files,
            records=stats.records,
            imported=stats.imported,
            duplicates=stats.duplicates,
            rejected=stats.rejected,
            reasons=dict(stats.reasons),
        )


# ────────────────────────────────────────────────────────────── сторінки


class PlanPage(BaseModel):
    items: list[PlanOut]
    total: int
    limit: int
    offset: int


class PlannedPage(BaseModel):
    items: list[PlannedOut]
    total: int
    limit: int
    offset: int


class WorkoutPage(BaseModel):
    items: list[WorkoutOut]
    total: int
    limit: int
    offset: int


class Health(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]
    version: str
