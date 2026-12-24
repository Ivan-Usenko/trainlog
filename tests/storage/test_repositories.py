"""Інтеграційні тести шару зберігання на справжній PostgreSQL."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trainlog.domain.models import (
    ActivityType,
    PlannedStatus,
    PlannedWorkout,
    Role,
    TrainingPlan,
    User,
    Workout,
)
from trainlog.services.importer import ImportStats
from trainlog.storage.models import ImportRunRow, PlannedWorkoutRow, WorkoutRow, plan_members
from trainlog.storage.repositories import (
    SqlImportRunRepository,
    SqlPlanRepository,
    SqlReportRepository,
    SqlUserRepository,
    SqlWorkoutRepository,
)

START = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)


def add_user(session: Session, email: str, role: Role = Role.ATHLETE) -> int:
    return SqlUserRepository(session).add(User(email, email.split("@")[0], role), "hash")


def workout(athlete_id: int, n: int, **changes: object) -> Workout:
    fields: dict[str, object] = {
        "athlete_id": athlete_id,
        "activity": ActivityType.RUN,
        "started_at": START + timedelta(days=n),
        "duration_s": 1800 + n,
        "distance_m": 5000.0 + n,
        "source_hash": f"{n:064x}",
    }
    fields.update(changes)
    return Workout(**fields)  # type: ignore[arg-type]


# ──────────────────────────────────────────────────────────── схема


def test_schema_has_all_tables(engine: Engine) -> None:
    tables = set(inspect(engine).get_table_names())
    assert {
        "users",
        "training_plans",
        "plan_members",
        "workouts",
        "planned_workouts",
        "import_runs",
    } <= tables


# ───────────────────────────────────────────────────────── користувачі


def test_users_by_email_and_role(session: Session) -> None:
    coach = add_user(session, "coach@x.dev", Role.COACH)
    athlete = add_user(session, "a@x.dev")
    users = SqlUserRepository(session)
    assert users.ids_by_email() == {"coach@x.dev": coach, "a@x.dev": athlete}
    assert users.athlete_ids_by_email() == {"a@x.dev": athlete}


def test_email_is_unique(session: Session) -> None:
    add_user(session, "a@x.dev")
    with pytest.raises(IntegrityError):
        add_user(session, "a@x.dev")


# ───────────────────────────────────────────────────────── тренування


def test_add_many_writes_in_batches(session: Session) -> None:
    athlete = add_user(session, "a@x.dev")
    repo = SqlWorkoutRepository(session, batch_size=2)
    assert repo.add_many(workout(athlete, n) for n in range(5)) == 5
    assert repo.count() == 5


def test_reimport_adds_nothing(session: Session) -> None:
    athlete = add_user(session, "a@x.dev")
    repo = SqlWorkoutRepository(session)
    items = [workout(athlete, n) for n in range(3)]
    repo.add_many(items)
    assert repo.add_many(items) == 0
    assert repo.count() == 3


def test_same_start_from_another_file_is_duplicate(session: Session) -> None:
    """Те саме тренування з GPX і з CSV: різні відбитки, той самий початок."""
    athlete = add_user(session, "a@x.dev")
    repo = SqlWorkoutRepository(session)
    repo.add_many([workout(athlete, 1)])
    assert repo.add_many([workout(athlete, 1, source_hash="f" * 64)]) == 0


def test_same_start_for_other_athlete_is_new(session: Session) -> None:
    first, second = add_user(session, "a@x.dev"), add_user(session, "b@x.dev")
    repo = SqlWorkoutRepository(session)
    assert repo.add_many([workout(first, 1), workout(second, 1, source_hash="e" * 64)]) == 2


def test_same_record_for_two_athletes_is_kept_for_both(session: Session) -> None:
    """Спільне тренування з однаковим відбитком належить кожному учаснику."""
    first, second = add_user(session, "a@x.dev"), add_user(session, "b@x.dev")
    repo = SqlWorkoutRepository(session)
    assert repo.add_many([workout(first, 1), workout(second, 1)]) == 2
    assert repo.add_many([workout(first, 1), workout(second, 1)]) == 0


def test_workout_keeps_timezone_and_enum(session: Session) -> None:
    athlete = add_user(session, "a@x.dev")
    SqlWorkoutRepository(session).add_many([workout(athlete, 0, activity=ActivityType.SWIM)])
    row = session.scalars(select(WorkoutRow)).one()
    assert row.activity is ActivityType.SWIM
    assert row.started_at == START


# ──────────────────────────────────────────── плани й «багато-до-багатьох»


def test_plan_with_members_and_planned(session: Session) -> None:
    coach = add_user(session, "coach@x.dev", Role.COACH)
    a, b = add_user(session, "a@x.dev"), add_user(session, "b@x.dev")
    plans = SqlPlanRepository(session)
    first = plans.add_plan(
        TrainingPlan(coach, "10 км", date(2026, 12, 1), date(2026, 12, 31)), [a, b]
    )
    second = plans.add_plan(
        TrainingPlan(coach, "Відновлення", date(2027, 1, 1), date(2027, 1, 31)), [a]
    )
    planned_id = plans.add_planned(
        PlannedWorkout(first, date(2026, 12, 2), ActivityType.RUN, target_distance_m=5000.0)
    )

    pairs = set(session.execute(select(plan_members.c.plan_id, plan_members.c.athlete_id)))
    assert pairs == {(first, a), (first, b), (second, a)}
    stored = session.get_one(PlannedWorkoutRow, planned_id)
    assert stored.status is PlannedStatus.PLANNED


def test_member_pair_is_unique(session: Session) -> None:
    coach = add_user(session, "coach@x.dev", Role.COACH)
    athlete = add_user(session, "a@x.dev")
    with pytest.raises(IntegrityError):
        SqlPlanRepository(session).add_plan(
            TrainingPlan(coach, "План", date(2026, 12, 1), date(2026, 12, 2)), [athlete, athlete]
        )


@pytest.mark.parametrize(
    ("status", "workout_id"),
    [(PlannedStatus.COMPLETED, None), (PlannedStatus.PLANNED, "workout")],
)
def test_database_enforces_completed_rule(
    session: Session, status: PlannedStatus, workout_id: str | None
) -> None:
    """Правило домену продубльоване CHECK-обмеженням: його не обійти і в обхід коду."""
    coach = add_user(session, "coach@x.dev", Role.COACH)
    athlete = add_user(session, "a@x.dev")
    SqlWorkoutRepository(session).add_many([workout(athlete, 0)])
    existing = session.scalars(select(WorkoutRow.id)).one()
    plan = SqlPlanRepository(session).add_plan(
        TrainingPlan(coach, "План", date(2026, 12, 1), date(2026, 12, 2)), []
    )
    session.add(
        PlannedWorkoutRow(
            plan_id=plan,
            scheduled_on=date(2026, 12, 1),
            activity=ActivityType.RUN,
            target_distance_m=1000.0,
            status=status,
            workout_id=existing if workout_id else None,
        )
    )
    with pytest.raises(IntegrityError, match="completed_has_workout"):
        session.flush()


# ─────────────────────────────────────────────── журнал імпорту й звіт


def test_import_run_is_recorded(session: Session) -> None:
    runs = SqlImportRunRepository(session)
    run_id = runs.start("data/imports")
    runs.finish(run_id, ImportStats(files=3, records=10, imported=7, duplicates=2, rejected=1))
    row = session.get_one(ImportRunRow, run_id)
    assert (row.files, row.imported, row.rejected) == (3, 7, 1)
    assert row.finished_at is not None


def test_report_summarises_each_athlete(session: Session) -> None:
    coach = add_user(session, "coach@x.dev", Role.COACH)
    a = add_user(session, "a@x.dev")
    add_user(session, "b@x.dev")  # спортсмен без жодного тренування
    SqlWorkoutRepository(session).add_many([workout(a, 0), workout(a, 1)])
    plans = SqlPlanRepository(session)
    plan = plans.add_plan(TrainingPlan(coach, "План", date(2026, 12, 1), date(2026, 12, 9)), [a])
    plans.add_planned(PlannedWorkout(plan, date(2026, 12, 2), ActivityType.RUN, 5000.0))

    summaries = {s.email: s for s in SqlReportRepository(session).athlete_summaries()}
    assert set(summaries) == {"a@x.dev", "b@x.dev"}  # тренера у звіті немає
    assert summaries["a@x.dev"].workouts == 2
    assert summaries["a@x.dev"].distance_km == 10.0
    assert summaries["a@x.dev"].planned == 1
    assert summaries["a@x.dev"].completed == 0
    assert summaries["b@x.dev"].workouts == 0
