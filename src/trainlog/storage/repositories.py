"""Репозиторії: перетворення між доменними обʼєктами й рядками таблиць."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from itertools import batched
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Select,
    UnaryExpression,
    case,
    delete,
    exists,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trainlog.domain.models import PlannedStatus, PlannedWorkout, Role, TrainingPlan, User, Workout
from trainlog.errors import ConflictError
from trainlog.services.importer import ImportStats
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
from trainlog.storage.models import (
    ImportRunRow,
    PlannedWorkoutRow,
    TrainingPlanRow,
    UserRow,
    WorkoutRow,
    plan_members,
)


def _page(session: Session, query: Select[Any], page: PageRequest) -> tuple[list[Any], int]:
    """Одна сторінка запиту й загальна кількість рядків за тими самими умовами."""
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items = list(session.scalars(query.limit(page.limit).offset(page.offset)))
    return items, int(total or 0)


def _user_view(row: UserRow) -> UserView:
    return UserView(row.id, row.email, row.display_name, row.role)


# ─────────────────────────────────────────────────────────── користувачі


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

    def get(self, user_id: int) -> UserView | None:
        row = self._session.get(UserRow, user_id)
        return None if row is None else _user_view(row)

    def credentials(self, email: str) -> tuple[UserView, str] | None:
        row = self._session.scalar(select(UserRow).where(UserRow.email == email))
        return None if row is None else (_user_view(row), row.password_hash)

    def ids_by_email(self) -> dict[str, int]:
        rows = self._session.execute(select(UserRow.email, UserRow.id))
        return {email: user_id for email, user_id in rows}

    def athlete_ids_by_email(self) -> dict[str, int]:
        rows = self._session.execute(
            select(UserRow.email, UserRow.id).where(UserRow.role == Role.ATHLETE)
        )
        return {email: user_id for email, user_id in rows}


# ─────────────────────────────────────────────────────────── тренування


def _workout_view(row: WorkoutRow) -> WorkoutView:
    return WorkoutView(
        row.id, row.athlete_id, row.activity, row.started_at, row.duration_s, row.distance_m
    )


WORKOUT_SORTS: dict[str, UnaryExpression[Any]] = {
    "started_at": WorkoutRow.started_at.asc(),
    "-started_at": WorkoutRow.started_at.desc(),
    "distance_m": WorkoutRow.distance_m.asc(),
    "-distance_m": WorkoutRow.distance_m.desc(),
    "duration_s": WorkoutRow.duration_s.asc(),
    "-duration_s": WorkoutRow.duration_s.desc(),
}


def _day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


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

    def get_own(self, athlete_id: int, workout_id: int) -> WorkoutView | None:
        row = self._session.scalar(
            select(WorkoutRow).where(
                WorkoutRow.id == workout_id, WorkoutRow.athlete_id == athlete_id
            )
        )
        return None if row is None else _workout_view(row)

    def list_own(
        self, athlete_id: int, page: PageRequest, filters: WorkoutFilter
    ) -> Page[WorkoutView]:
        conditions: list[ColumnElement[bool]] = [WorkoutRow.athlete_id == athlete_id]
        if filters.activity is not None:
            conditions.append(WorkoutRow.activity == filters.activity)
        if filters.date_from is not None:
            conditions.append(WorkoutRow.started_at >= _day_start(filters.date_from))
        if filters.date_to is not None:
            conditions.append(WorkoutRow.started_at < _day_start(filters.date_to + timedelta(1)))
        # Друге поле сортування — id: без нього рядки з однаковим значенням
        # могли б переставлятися між сторінками.
        query = (
            select(WorkoutRow)
            .where(*conditions)
            .order_by(WORKOUT_SORTS[filters.sort], WorkoutRow.id)
        )
        rows, total = _page(self._session, query, page)
        return Page([_workout_view(r) for r in rows], total, page.limit, page.offset)

    def is_counted_in_plan(self, workout_id: int) -> bool:
        return bool(
            self._session.scalar(select(exists().where(PlannedWorkoutRow.workout_id == workout_id)))
        )

    def delete(self, workout_id: int) -> None:
        self._session.execute(delete(WorkoutRow).where(WorkoutRow.id == workout_id))


# ─────────────────────────────────────────────────────────────── плани


def _planned_view(row: PlannedWorkoutRow) -> PlannedWorkoutView:
    return PlannedWorkoutView(
        row.id,
        row.plan_id,
        row.scheduled_on,
        row.activity,
        row.target_distance_m,
        row.target_duration_s,
        row.status,
        row.workout_id,
        row.completed_at,
    )


class SqlPlanRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # ── запис (імпорт і seed)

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

    # ── видимість

    @staticmethod
    def _visible_to(viewer: Viewer) -> ColumnElement[bool]:
        """Умова видимості плану, обчислена в самій базі."""
        if viewer.role is Role.COACH:
            return TrainingPlanRow.coach_id == viewer.id
        return exists().where(
            plan_members.c.plan_id == TrainingPlanRow.id,
            plan_members.c.athlete_id == viewer.id,
        )

    def _plan_query(self) -> Select[TrainingPlanRow, int]:
        members = (
            select(func.count())
            .where(plan_members.c.plan_id == TrainingPlanRow.id)
            .correlate(TrainingPlanRow)
            .scalar_subquery()
        )
        return select(TrainingPlanRow, members)

    @staticmethod
    def _plan_view(row: TrainingPlanRow, members: int) -> PlanView:
        return PlanView(row.id, row.coach_id, row.title, row.starts_on, row.ends_on, members)

    def get_visible(self, viewer: Viewer, plan_id: int) -> PlanView | None:
        found = self._session.execute(
            self._plan_query().where(TrainingPlanRow.id == plan_id, self._visible_to(viewer))
        ).first()
        return None if found is None else self._plan_view(found[0], found[1])

    def list_visible(
        self, viewer: Viewer, page: PageRequest, active_on: date | None
    ) -> Page[PlanView]:
        conditions = [self._visible_to(viewer)]
        if active_on is not None:
            conditions += [
                TrainingPlanRow.starts_on <= active_on,
                TrainingPlanRow.ends_on >= active_on,
            ]
        query = (
            self._plan_query()
            .where(*conditions)
            .order_by(TrainingPlanRow.starts_on.desc(), TrainingPlanRow.id)
        )
        total = self._session.scalar(
            select(func.count()).select_from(query.order_by(None).subquery())
        )
        rows = self._session.execute(query.limit(page.limit).offset(page.offset)).all()
        items = [self._plan_view(row, members) for row, members in rows]
        return Page(items, int(total or 0), page.limit, page.offset)

    # ── зміни плану

    def update_plan(self, plan_id: int, title: str, starts_on: date, ends_on: date) -> None:
        self._session.execute(
            update(TrainingPlanRow)
            .where(TrainingPlanRow.id == plan_id)
            .values(title=title, starts_on=starts_on, ends_on=ends_on)
        )

    def delete_plan(self, plan_id: int) -> None:
        self._session.execute(delete(TrainingPlanRow).where(TrainingPlanRow.id == plan_id))

    def has_completed(self, plan_id: int) -> bool:
        return bool(
            self._session.scalar(
                select(
                    exists().where(
                        PlannedWorkoutRow.plan_id == plan_id,
                        PlannedWorkoutRow.status == PlannedStatus.COMPLETED,
                    )
                )
            )
        )

    # ── учасники

    def members(self, plan_id: int) -> list[UserView]:
        rows = self._session.scalars(
            select(UserRow)
            .join(plan_members, plan_members.c.athlete_id == UserRow.id)
            .where(plan_members.c.plan_id == plan_id)
            .order_by(UserRow.email)
        )
        return [_user_view(r) for r in rows]

    def add_member(self, plan_id: int, athlete_id: int) -> None:
        self._session.execute(
            pg_insert(plan_members)
            .values(plan_id=plan_id, athlete_id=athlete_id)
            .on_conflict_do_nothing()
        )

    def remove_member(self, plan_id: int, athlete_id: int) -> bool:
        result = self._session.execute(
            delete(plan_members).where(
                plan_members.c.plan_id == plan_id, plan_members.c.athlete_id == athlete_id
            )
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    # ── заплановані тренування

    def get_planned(self, planned_id: int) -> PlannedWorkoutView | None:
        row = self._session.get(PlannedWorkoutRow, planned_id)
        return None if row is None else _planned_view(row)

    def list_planned(
        self, plan_id: int, page: PageRequest, filters: PlannedFilter
    ) -> Page[PlannedWorkoutView]:
        conditions: list[ColumnElement[bool]] = [PlannedWorkoutRow.plan_id == plan_id]
        if filters.status is not None:
            conditions.append(PlannedWorkoutRow.status == filters.status)
        if filters.date_from is not None:
            conditions.append(PlannedWorkoutRow.scheduled_on >= filters.date_from)
        if filters.date_to is not None:
            conditions.append(PlannedWorkoutRow.scheduled_on <= filters.date_to)
        query = (
            select(PlannedWorkoutRow)
            .where(*conditions)
            .order_by(PlannedWorkoutRow.scheduled_on, PlannedWorkoutRow.id)
        )
        rows, total = _page(self._session, query, page)
        return Page([_planned_view(r) for r in rows], total, page.limit, page.offset)

    def update_planned(self, planned_id: int, planned: PlannedWorkout) -> None:
        self._session.execute(
            update(PlannedWorkoutRow)
            .where(PlannedWorkoutRow.id == planned_id)
            .values(
                scheduled_on=planned.scheduled_on,
                activity=planned.activity,
                target_distance_m=planned.target_distance_m,
                target_duration_s=planned.target_duration_s,
            )
        )

    def delete_planned(self, planned_id: int) -> None:
        self._session.execute(delete(PlannedWorkoutRow).where(PlannedWorkoutRow.id == planned_id))

    def try_complete(self, planned_id: int, workout_id: int) -> bool:
        """Перехід planned → completed одним умовним UPDATE.

        Якщо паралельна транзакція вже змінює цей рядок, PostgreSQL чекає на
        її завершення, а потім заново перевіряє умову WHERE: після чужого
        commit статус уже не planned, і цей UPDATE не змінить жодного рядка.
        """
        statement = (
            update(PlannedWorkoutRow)
            .where(
                PlannedWorkoutRow.id == planned_id,
                PlannedWorkoutRow.status == PlannedStatus.PLANNED,
            )
            .values(status=PlannedStatus.COMPLETED, workout_id=workout_id, completed_at=func.now())
        )
        try:
            result = self._session.execute(statement)
        except IntegrityError as exc:
            # Унікальний індекс на workout_id: те саме тренування щойно
            # зарахували до іншого пункту плану паралельним запитом.
            raise ConflictError("workout is already counted in another planned workout") from exc
        return bool(result.rowcount == 1)  # type: ignore[attr-defined]

    def try_skip(self, planned_id: int) -> bool:
        result = self._session.execute(
            update(PlannedWorkoutRow)
            .where(
                PlannedWorkoutRow.id == planned_id,
                PlannedWorkoutRow.status == PlannedStatus.PLANNED,
            )
            .values(status=PlannedStatus.SKIPPED)
        )
        return bool(result.rowcount == 1)  # type: ignore[attr-defined]


# ────────────────────────────────────────────────────── журнал імпорту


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


# ─────────────────────────────────────────────────────────────── звіт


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
