"""Ключова операція через API: зарахування тренування до плану й пропуск."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.api.conftest import Account
from tests.api.test_auth import assert_problem
from trainlog.domain.models import ActivityType, Workout
from trainlog.storage.models import PlannedWorkoutRow, WorkoutRow
from trainlog.storage.repositories import SqlWorkoutRepository


def add_workout(
    session: Session,
    athlete: Account,
    day: int,
    activity: ActivityType = ActivityType.RUN,
    distance: float = 6000.0,
    month: int = 12,
) -> int:
    started = datetime(2026, month, day, 7, tzinfo=UTC)
    SqlWorkoutRepository(session).add_many(
        [
            Workout(
                athlete.id,
                activity,
                started,
                1800,
                distance,
                f"{month:02d}{day:02d}".ljust(64, "f"),
            )
        ]
    )
    found = session.scalar(
        select(WorkoutRow.id).where(
            WorkoutRow.athlete_id == athlete.id, WorkoutRow.started_at == started
        )
    )
    assert found is not None
    return found


def planned_ids(session: Session, plan_id: int) -> list[int]:
    rows = session.scalars(
        select(PlannedWorkoutRow.id)
        .where(PlannedWorkoutRow.plan_id == plan_id)
        .order_by(PlannedWorkoutRow.id)
    )
    return list(rows)


def complete(client: TestClient, account: Account, planned_id: int, workout_id: int):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/planned-workouts/{planned_id}/completion",
        json={"workout_id": workout_id},
        headers=account.headers,
    )


# ─────────────────────────────────────────────────────── основний шлях


def test_athlete_completes_planned(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    first = planned_ids(session, plan_id)[0]  # біг 5 км, 2 грудня
    workout = add_workout(session, athlete, 2, distance=6000.0)

    response = complete(client, athlete, first, workout)

    assert response.status_code == 200
    body = response.json()
    assert body["changed"] is True
    assert body["target_met"] is True
    assert body["planned_workout"]["status"] == "completed"
    assert body["planned_workout"]["workout_id"] == workout
    assert body["planned_workout"]["completed_at"] is not None


def test_target_not_met_is_reported(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    workout = add_workout(session, athlete, 2, distance=3000.0)
    response = complete(client, athlete, planned_ids(session, plan_id)[0], workout)
    assert response.json()["target_met"] is False


def test_repeat_is_idempotent(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    first = planned_ids(session, plan_id)[0]
    workout = add_workout(session, athlete, 2)
    initial = complete(client, athlete, first, workout).json()
    repeated = complete(client, athlete, first, workout)
    assert repeated.status_code == 200
    assert repeated.json()["changed"] is False
    assert repeated.json()["planned_workout"] == initial["planned_workout"]


def test_progress_is_visible_to_the_coach(
    client: TestClient, session: Session, plan_id: int, coach: Account, athlete: Account
) -> None:
    complete(client, athlete, planned_ids(session, plan_id)[0], add_workout(session, athlete, 2))
    done = client.get(f"/api/v1/plans/{plan_id}/workouts?status=completed", headers=coach.headers)
    assert done.json()["total"] == 1


# ──────────────────────────────────────────────────── конфлікти й правила


def test_another_workout_for_completed_is_conflict(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    first = planned_ids(session, plan_id)[0]
    complete(client, athlete, first, add_workout(session, athlete, 2))
    response = complete(client, athlete, first, add_workout(session, athlete, 3))
    assert_problem(response, 409, "conflict")


def test_one_workout_cannot_complete_two_items(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    first, _, third = planned_ids(session, plan_id)
    workout = add_workout(session, athlete, 5)
    assert complete(client, athlete, first, workout).status_code == 200
    assert_problem(complete(client, athlete, third, workout), 409, "conflict")


def test_skipped_cannot_be_completed(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    first = planned_ids(session, plan_id)[0]
    client.post(f"/api/v1/planned-workouts/{first}/skip", headers=athlete.headers)
    assert_problem(
        complete(client, athlete, first, add_workout(session, athlete, 2)), 409, "conflict"
    )


def test_activity_must_match(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    second = planned_ids(session, plan_id)[1]  # велосипед
    problem = assert_problem(
        complete(client, athlete, second, add_workout(session, athlete, 4)), 422, "rule-violation"
    )
    assert "does not match" in problem["detail"]


def test_workout_outside_plan_period(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    october = add_workout(session, athlete, 20, month=10)
    problem = assert_problem(
        complete(client, athlete, planned_ids(session, plan_id)[0], october), 422, "rule-violation"
    )
    assert "outside the plan period" in problem["detail"]


# ─────────────────────────────────────────────────────────── доступ


def test_foreign_workout_is_not_found(
    client: TestClient, session: Session, plan_id: int, athlete: Account, outsider: Account
) -> None:
    strangers = add_workout(session, outsider, 2)
    assert_problem(
        complete(client, athlete, planned_ids(session, plan_id)[0], strangers), 404, "not-found"
    )


def test_non_member_sees_nothing(
    client: TestClient, session: Session, plan_id: int, outsider: Account
) -> None:
    workout = add_workout(session, outsider, 2)
    assert_problem(
        complete(client, outsider, planned_ids(session, plan_id)[0], workout), 404, "not-found"
    )


def test_coach_cannot_complete(
    client: TestClient,
    session: Session,
    plan_id: int,
    coach: Account,
    other_coach: Account,
    athlete: Account,
) -> None:
    first = planned_ids(session, plan_id)[0]
    workout = add_workout(session, athlete, 2)
    assert_problem(complete(client, coach, first, workout), 403, "forbidden")
    assert_problem(complete(client, other_coach, first, workout), 404, "not-found")


@pytest.mark.parametrize(
    "body", [{}, {"workout_id": 0}, {"workout_id": "x"}, {"workout_id": 1, "x": 1}]
)
def test_completion_validation(
    client: TestClient, session: Session, plan_id: int, athlete: Account, body: dict[str, object]
) -> None:
    url = f"/api/v1/planned-workouts/{planned_ids(session, plan_id)[0]}/completion"
    assert_problem(client.post(url, json=body, headers=athlete.headers), 422, "validation-error")


# ─────────────────────────────────────────────────────────── пропуск


def test_skip_is_idempotent(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    url = f"/api/v1/planned-workouts/{planned_ids(session, plan_id)[0]}/skip"
    first = client.post(url, headers=athlete.headers)
    again = client.post(url, headers=athlete.headers)
    assert first.status_code == again.status_code == 200
    assert again.json()["status"] == "skipped"


def test_completed_cannot_be_skipped(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    first = planned_ids(session, plan_id)[0]
    complete(client, athlete, first, add_workout(session, athlete, 2))
    response = client.post(f"/api/v1/planned-workouts/{first}/skip", headers=athlete.headers)
    assert_problem(response, 409, "conflict")


def test_coach_cannot_skip(
    client: TestClient, session: Session, plan_id: int, coach: Account
) -> None:
    response = client.post(
        f"/api/v1/planned-workouts/{planned_ids(session, plan_id)[0]}/skip", headers=coach.headers
    )
    assert_problem(response, 403, "forbidden")
