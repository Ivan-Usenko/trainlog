"""Плани, учасники й заплановані тренування: ролі, видимість, CRUD."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.api.conftest import Account
from tests.api.test_auth import assert_problem
from trainlog.domain.models import ActivityType, PlannedStatus, Workout
from trainlog.storage.models import PlannedWorkoutRow, WorkoutRow
from trainlog.storage.repositories import SqlWorkoutRepository

PLAN = {"title": "Січень", "starts_on": "2027-01-01", "ends_on": "2027-01-31"}


# ──────────────────────────────────────────────────────── створення


def test_coach_creates_plan(client: TestClient, coach: Account) -> None:
    response = client.post("/api/v1/plans", json=PLAN, headers=coach.headers)
    assert response.status_code == 201
    body = response.json()
    assert body["coach_id"] == coach.id
    assert body["members"] == 0


def test_athlete_cannot_create_plan(client: TestClient, athlete: Account) -> None:
    assert_problem(
        client.post("/api/v1/plans", json=PLAN, headers=athlete.headers), 403, "forbidden"
    )


def test_plan_period_is_a_rule(client: TestClient, coach: Account) -> None:
    body = PLAN | {"ends_on": "2026-12-01"}
    problem = assert_problem(
        client.post("/api/v1/plans", json=body, headers=coach.headers), 422, "rule-violation"
    )
    assert "ends_on" in problem["detail"]


@pytest.mark.parametrize("body", [PLAN | {"title": " "}, PLAN | {"extra": 1}, {"title": "x"}])
def test_plan_validation(client: TestClient, coach: Account, body: dict[str, object]) -> None:
    assert_problem(
        client.post("/api/v1/plans", json=body, headers=coach.headers), 422, "validation-error"
    )


# ────────────────────────────────────────────── видимість: чуже — це 404


def test_owner_and_member_see_the_plan(
    client: TestClient, plan_id: int, coach: Account, athlete: Account
) -> None:
    for account in (coach, athlete):
        response = client.get(f"/api/v1/plans/{plan_id}", headers=account.headers)
        assert response.status_code == 200
        assert response.json()["members"] == 1


@pytest.mark.parametrize("who", ["other_coach", "outsider"])
def test_foreign_plan_is_not_found(
    client: TestClient, plan_id: int, who: str, request: pytest.FixtureRequest
) -> None:
    account: Account = request.getfixturevalue(who)
    response = client.get(f"/api/v1/plans/{plan_id}", headers=account.headers)
    # Та сама відповідь, що й для неіснуючого плану: факт існування не розкривається.
    assert_problem(response, 404, "not-found")
    missing = client.get("/api/v1/plans/999999", headers=account.headers)
    assert missing.json()["detail"].replace("999999", str(plan_id)) == response.json()["detail"]


def test_lists_show_only_visible_plans(
    client: TestClient,
    plan_id: int,
    coach: Account,
    other_coach: Account,
    athlete: Account,
    outsider: Account,
) -> None:
    client.post("/api/v1/plans", json=PLAN, headers=other_coach.headers)
    totals = {
        a.user.email: client.get("/api/v1/plans", headers=a.headers).json()["total"]
        for a in (coach, other_coach, athlete, outsider)
    }
    assert totals == {"coach@x.dev": 1, "coach2@x.dev": 1, "a@x.dev": 1, "b@x.dev": 0}


def test_member_athlete_cannot_change_plan(
    client: TestClient, plan_id: int, athlete: Account
) -> None:
    response = client.patch(
        f"/api/v1/plans/{plan_id}", json={"title": "x"}, headers=athlete.headers
    )
    assert_problem(response, 403, "forbidden")


def test_other_coach_cannot_change_plan(
    client: TestClient, plan_id: int, other_coach: Account
) -> None:
    response = client.patch(
        f"/api/v1/plans/{plan_id}", json={"title": "x"}, headers=other_coach.headers
    )
    assert_problem(response, 404, "not-found")


# ───────────────────────────────────────────── зміна, видалення, список


def test_update_plan(client: TestClient, plan_id: int, coach: Account) -> None:
    response = client.patch(
        f"/api/v1/plans/{plan_id}", json={"title": " Новий "}, headers=coach.headers
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Новий"
    assert response.json()["starts_on"] == "2026-12-01"


def test_delete_plan(client: TestClient, plan_id: int, coach: Account) -> None:
    assert client.delete(f"/api/v1/plans/{plan_id}", headers=coach.headers).status_code == 204
    assert_problem(client.get(f"/api/v1/plans/{plan_id}", headers=coach.headers), 404, "not-found")


def test_pagination_and_filter(client: TestClient, coach: Account) -> None:
    for month in range(1, 6):
        body = {
            "title": f"План {month}",
            "starts_on": f"2027-0{month}-01",
            "ends_on": f"2027-0{month}-28",
        }
        client.post("/api/v1/plans", json=body, headers=coach.headers)
    page = client.get("/api/v1/plans?limit=2&offset=1", headers=coach.headers).json()
    assert page["total"] == 5
    assert [p["title"] for p in page["items"]] == ["План 4", "План 3"]  # новіші спершу
    active = client.get("/api/v1/plans?active_on=2027-03-15", headers=coach.headers).json()
    assert [p["title"] for p in active["items"]] == ["План 3"]


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "offset=-1", "active_on=вчора"])
def test_bad_query_is_validation_error(client: TestClient, coach: Account, query: str) -> None:
    assert_problem(
        client.get(f"/api/v1/plans?{query}", headers=coach.headers), 422, "validation-error"
    )


# ──────────────────────────────────────── учасники: «багато-до-багатьох»


def test_add_member_is_idempotent(
    client: TestClient, plan_id: int, coach: Account, outsider: Account
) -> None:
    url = f"/api/v1/plans/{plan_id}/members/{outsider.id}"
    assert client.put(url, headers=coach.headers).status_code == 204
    assert client.put(url, headers=coach.headers).status_code == 204
    members = client.get(f"/api/v1/plans/{plan_id}/members", headers=coach.headers).json()
    assert sorted(m["email"] for m in members) == ["a@x.dev", "b@x.dev"]
    # Тепер план видно й новому учаснику.
    assert client.get(f"/api/v1/plans/{plan_id}", headers=outsider.headers).status_code == 200


def test_athlete_in_two_plans(
    client: TestClient, plan_id: int, coach: Account, athlete: Account
) -> None:
    second = client.post("/api/v1/plans", json=PLAN, headers=coach.headers).json()["id"]
    client.put(f"/api/v1/plans/{second}/members/{athlete.id}", headers=coach.headers)
    assert client.get("/api/v1/plans", headers=athlete.headers).json()["total"] == 2


@pytest.mark.parametrize("member", ["coach", "missing"])
def test_only_existing_athletes_can_join(
    client: TestClient, plan_id: int, coach: Account, member: str
) -> None:
    member_id = coach.id if member == "coach" else 999999
    response = client.put(f"/api/v1/plans/{plan_id}/members/{member_id}", headers=coach.headers)
    assert_problem(response, 404, "not-found")


def test_remove_member(client: TestClient, plan_id: int, coach: Account, athlete: Account) -> None:
    url = f"/api/v1/plans/{plan_id}/members/{athlete.id}"
    assert client.delete(url, headers=coach.headers).status_code == 204
    assert_problem(client.delete(url, headers=coach.headers), 404, "not-found")
    assert_problem(
        client.get(f"/api/v1/plans/{plan_id}", headers=athlete.headers), 404, "not-found"
    )


# ─────────────────────────────────────────────── заплановані тренування


def planned_body(**changes: object) -> dict[str, object]:
    return {"scheduled_on": "2026-12-10", "activity": "run", "target_distance_m": 8000} | changes


def test_add_planned(client: TestClient, plan_id: int, coach: Account) -> None:
    response = client.post(
        f"/api/v1/plans/{plan_id}/workouts", json=planned_body(), headers=coach.headers
    )
    assert response.status_code == 201
    assert response.json()["status"] == "planned"


@pytest.mark.parametrize(
    ("changes", "slug"),
    [
        ({"scheduled_on": "2027-02-01"}, "rule-violation"),  # поза періодом плану
        ({"target_distance_m": None}, "rule-violation"),  # жодної цілі
        ({"target_distance_m": -1}, "validation-error"),
        ({"activity": "chess"}, "validation-error"),
    ],
)
def test_planned_rules(
    client: TestClient, plan_id: int, coach: Account, changes: dict[str, object], slug: str
) -> None:
    response = client.post(
        f"/api/v1/plans/{plan_id}/workouts", json=planned_body(**changes), headers=coach.headers
    )
    assert_problem(response, 422, slug)


def test_athlete_cannot_add_planned(client: TestClient, plan_id: int, athlete: Account) -> None:
    response = client.post(
        f"/api/v1/plans/{plan_id}/workouts", json=planned_body(), headers=athlete.headers
    )
    assert_problem(response, 403, "forbidden")


def test_list_planned_with_filters(client: TestClient, plan_id: int, athlete: Account) -> None:
    url = f"/api/v1/plans/{plan_id}/workouts"
    assert client.get(url, headers=athlete.headers).json()["total"] == 3
    page = client.get(f"{url}?date_from=2026-12-03&status=planned", headers=athlete.headers).json()
    assert [p["scheduled_on"] for p in page["items"]] == ["2026-12-04", "2026-12-06"]


def test_planned_visibility(
    client: TestClient, plan_id: int, athlete: Account, outsider: Account
) -> None:
    items = client.get(f"/api/v1/plans/{plan_id}/workouts", headers=athlete.headers).json()["items"]
    planned_id = items[0]["id"]
    assert (
        client.get(f"/api/v1/planned-workouts/{planned_id}", headers=athlete.headers).status_code
        == 200
    )
    response = client.get(f"/api/v1/planned-workouts/{planned_id}", headers=outsider.headers)
    assert_problem(response, 404, "not-found")


def complete_first(session: Session, plan_id: int, athlete: Account) -> int:
    """Позначає перше тренування плану виконаним напряму в базі (ключова операція — день 4)."""
    SqlWorkoutRepository(session).add_many(
        [
            Workout(
                athlete.id,
                ActivityType.RUN,
                datetime(2026, 12, 2, 7, tzinfo=UTC),
                1800,
                5000.0,
                "c" * 64,
            )
        ]
    )
    workout_id = session.query(WorkoutRow.id).scalar()
    planned_id = (
        session.query(PlannedWorkoutRow.id)
        .filter(PlannedWorkoutRow.plan_id == plan_id)
        .order_by(PlannedWorkoutRow.id)
        .first()[0]  # type: ignore[index]
    )
    session.execute(
        update(PlannedWorkoutRow)
        .where(PlannedWorkoutRow.id == planned_id)
        .values(status=PlannedStatus.COMPLETED, workout_id=workout_id)
    )
    return int(planned_id)


def test_update_and_delete_planned(client: TestClient, plan_id: int, coach: Account) -> None:
    items = client.get(f"/api/v1/plans/{plan_id}/workouts", headers=coach.headers).json()["items"]
    url = f"/api/v1/planned-workouts/{items[1]['id']}"
    response = client.patch(url, json={"target_duration_s": 3600}, headers=coach.headers)
    assert response.status_code == 200
    assert response.json()["target_duration_s"] == 3600
    assert response.json()["target_distance_m"] == 5000.0
    assert client.delete(url, headers=coach.headers).status_code == 204
    assert_problem(client.get(url, headers=coach.headers), 404, "not-found")


def test_completed_planned_is_frozen(
    client: TestClient, session: Session, plan_id: int, coach: Account, athlete: Account
) -> None:
    planned_id = complete_first(session, plan_id, athlete)
    url = f"/api/v1/planned-workouts/{planned_id}"
    assert_problem(
        client.patch(url, json={"target_distance_m": 1}, headers=coach.headers), 409, "conflict"
    )
    assert_problem(client.delete(url, headers=coach.headers), 409, "conflict")
    assert_problem(
        client.delete(f"/api/v1/plans/{plan_id}", headers=coach.headers), 409, "conflict"
    )
