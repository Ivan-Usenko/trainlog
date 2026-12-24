"""Репозиторії: перетворення між доменними обʼєктами й рядками таблиць."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched

from sqlalchemy import case, func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from trainlog.domain.models import PlannedStatus, PlannedWorkout, Role, TrainingPlan, User, Workout
from trainlog.services.importer import ImportStats
from trainlog.storage.models import (
    ImportRunRow,
    PlannedWorkoutRow,
    TrainingPlanRow,
    UserRow,
    WorkoutRow,
    plan_members,
)


class SqlUserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, user: User, password_hash: str) -> int:
        row = UserRow(
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            password_hash=password_hash,
        )
        self._session.add(row)
        self._session.flush()
        return row.id

    def ids_by_email(self) -> dict[str, int]:
        rows = self._session.execute(select(UserRow.email, UserRow.id))
        return {email: user_id for email, user_id in rows}

    def athlete_ids_by_email(self) -> dict[str, int]:
        rows = self._session.execute(
            select(UserRow.email, UserRow.id).where(UserRow.role == Role.ATHLETE)
        )
        return {email: user_id for email, user_id in rows}


class SqlWorkoutRepository:
    """Записує тренування пачками; дублікати пропускає сама база."""

    def __init__(
        self, session: Session, batch_size: int = 500, import_run_id: int | None = None
    ) -> None:
        self._session = session
        self._batch_size = batch_size
        self._import_run_id = import_run_id

    def add_many(self, workouts: Iterable[Workout]) -> int:
        written = 0
        for batch in batched(workouts, self._batch_size):
            # ON CONFLICT DO NOTHING без цілі пропускає порушення будь-якого
            # унікального обмеження: і відбитка, і пари «спортсмен + час».
            statement = pg_insert(WorkoutRow).on_conflict_do_nothing().returning(WorkoutRow.id)
            result = self._session.execute(statement, [self._row(w) for w in batch])
            written += len(result.all())
        return written

    def _row(self, workout: Workout) -> dict[str, object]:
        return {
            "athlete_id": workout.athlete_id,
            "activity": workout.activity,
            "started_at": workout.started_at,
            "duration_s": workout.duration_s,
            "distance_m": workout.distance_m,
            "source_hash": workout.source_hash,
            "import_run_id": self._import_run_id,
        }

    def count(self) -> int:
        return int(self._session.scalar(select(func.count()).select_from(WorkoutRow)) or 0)


class SqlPlanRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_plan(self, plan: TrainingPlan, member_ids: Iterable[int]) -> int:
        row = TrainingPlanRow(
            coach_id=plan.coach_id,
            title=plan.title,
            starts_on=plan.starts_on,
            ends_on=plan.ends_on,
        )
        self._session.add(row)
        self._session.flush()
        members = [{"plan_id": row.id, "athlete_id": a} for a in member_ids]
        if members:
            self._session.execute(insert(plan_members), members)
        return row.id

    def add_planned(self, planned: PlannedWorkout) -> int:
        row = PlannedWorkoutRow(
            plan_id=planned.plan_id,
            scheduled_on=planned.scheduled_on,
            activity=planned.activity,
            target_distance_m=planned.target_distance_m,
            target_duration_s=planned.target_duration_s,
            status=planned.status,
            workout_id=planned.workout_id,
        )
        self._session.add(row)
        self._session.flush()
        return row.id


class SqlImportRunRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def start(self, source: str) -> int:
        row = ImportRunRow(source=source, files=0, records=0, imported=0, duplicates=0, rejected=0)
        self._session.add(row)
        self._session.flush()
        return row.id

    def finish(self, run_id: int, totals: ImportStats) -> None:
        row = self._session.get_one(ImportRunRow, run_id)
        row.finished_at = datetime.now(UTC)
        row.files = totals.files
        row.records = totals.records
        row.imported = totals.imported
        row.duplicates = totals.duplicates
        row.rejected = totals.rejected
        self._session.flush()


@dataclass(frozen=True, slots=True)
class AthleteSummary:
    email: str
    display_name: str
    workouts: int
    distance_km: float
    hours: float
    planned: int
    completed: int


class SqlReportRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def athlete_summaries(self) -> Iterator[AthleteSummary]:
        """Підсумок по кожному спортсмену: тренування й виконання планів."""
        workouts = (
            select(
                WorkoutRow.athlete_id,
                func.count().label("n"),
                func.coalesce(func.sum(WorkoutRow.distance_m), 0).label("meters"),
                func.coalesce(func.sum(WorkoutRow.duration_s), 0).label("seconds"),
            )
            .group_by(WorkoutRow.athlete_id)
            .subquery()
        )
        planned = (
            select(
                plan_members.c.athlete_id,
                func.count(PlannedWorkoutRow.id).label("planned"),
                func.count(case((PlannedWorkoutRow.status == PlannedStatus.COMPLETED, 1))).label(
                    "completed"
                ),
            )
            .join(PlannedWorkoutRow, PlannedWorkoutRow.plan_id == plan_members.c.plan_id)
            .group_by(plan_members.c.athlete_id)
            .subquery()
        )
        statement = (
            select(
                UserRow.email,
                UserRow.display_name,
                func.coalesce(workouts.c.n, 0),
                func.coalesce(workouts.c.meters, 0),
                func.coalesce(workouts.c.seconds, 0),
                func.coalesce(planned.c.planned, 0),
                func.coalesce(planned.c.completed, 0),
            )
            .outerjoin(workouts, workouts.c.athlete_id == UserRow.id)
            .outerjoin(planned, planned.c.athlete_id == UserRow.id)
            .where(UserRow.role == Role.ATHLETE)
            .order_by(UserRow.email)
        )
        for email, name, n, meters, seconds, planned_n, completed_n in self._session.execute(
            statement
        ):
            yield AthleteSummary(
                email=email,
                display_name=name,
                workouts=int(n),
                distance_km=round(float(meters) / 1000, 1),
                hours=round(float(seconds) / 3600, 1),
                planned=int(planned_n),
                completed=int(completed_n),
            )
