"""Журнал тренувань: завантаження файлів, фільтри, сортування, чужі записи."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import Account
from tests.api.test_auth import assert_problem
from tests.api.test_plans import complete_first
from trainlog.api.routes import workouts as workout_routes

GPX = b"""<?xml version="1.0"?><gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
<trk><type>running</type><trkseg>
<trkpt lat="46.0" lon="30.0"><time>2026-12-05T07:00:00Z</time></trkpt>
<trkpt lat="46.009" lon="30.0"><time>2026-12-05T07:05:00Z</time></trkpt>
</trkseg></trk></gpx>"""

CSV = """activity,started_at,duration,distance_km
swimming,2026-12-01T07:00:00+02:00,0:45:00,1.5
cycling,2026-12-03T18:00:00+02:00,1:30:00,40
walking,2026-12-07T09:00:00+02:00,1:00:00,6
running,2026-12-08T07:00:00+02:00,довго,10
""".encode()


def upload(client: TestClient, account: Account, name: str, content: bytes) -> dict[str, object]:
    response = client.post(
        "/api/v1/workouts/import", files={"file": (name, content)}, headers=account.headers
    )
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


# ──────────────────────────────────────────────────────── завантаження


def test_upload_gpx(client: TestClient, athlete: Account) -> None:
    assert upload(client, athlete, "run.gpx", GPX) | {"reasons": {}} == {
        "files": 1,
        "records": 1,
        "imported": 1,
        "duplicates": 0,
        "rejected": 0,
        "reasons": {},
    }


def test_reupload_is_duplicate(client: TestClient, athlete: Account) -> None:
    upload(client, athlete, "run.gpx", GPX)
    again = upload(client, athlete, "same-run.gpx", GPX)
    assert (again["imported"], again["duplicates"]) == (0, 1)


def test_upload_csv_counts_bad_rows(client: TestClient, athlete: Account) -> None:
    result = upload(client, athlete, "export.csv", CSV)
    assert (result["imported"], result["rejected"]) == (3, 1)
    assert result["reasons"] == {"invalid duration": 1}


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [("broken.gpx", b"<gpx><trk", "invalid GPX"), ("notes.txt", b"hello", "unsupported file type")],
)
def test_upload_bad_file_is_rejected_not_failed(
    client: TestClient, athlete: Account, name: str, content: bytes, reason: str
) -> None:
    result = upload(client, athlete, name, content)
    assert result["rejected"] == 1
    assert result["reasons"] == {reason: 1}


def test_coach_cannot_upload(client: TestClient, coach: Account) -> None:
    response = client.post(
        "/api/v1/workouts/import", files={"file": ("r.gpx", GPX)}, headers=coach.headers
    )
    assert_problem(response, 403, "forbidden")


def test_upload_size_limit(
    client: TestClient, athlete: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(workout_routes, "MAX_UPLOAD_BYTES", 100)
    response = client.post(
        "/api/v1/workouts/import", files={"file": ("big.gpx", GPX)}, headers=athlete.headers
    )
    assert_problem(response, 413, "payload-too-large")


def test_upload_without_file(client: TestClient, athlete: Account) -> None:
    response = client.post("/api/v1/workouts/import", headers=athlete.headers)
    assert_problem(response, 422, "validation-error")


# ───────────────────────────────────────────── перегляд, фільтри, сортування


@pytest.fixture
def journal(client: TestClient, athlete: Account) -> Account:
    upload(client, athlete, "run.gpx", GPX)
    upload(client, athlete, "export.csv", CSV)
    return athlete


def test_list_newest_first(client: TestClient, journal: Account) -> None:
    page = client.get("/api/v1/workouts", headers=journal.headers).json()
    assert page["total"] == 4
    assert [w["activity"] for w in page["items"]] == ["walk", "run", "ride", "swim"]


@pytest.mark.parametrize(
    ("query", "activities"),
    [
        ("activity=ride", ["ride"]),
        ("date_from=2026-12-03&date_to=2026-12-05", ["run", "ride"]),
        ("sort=-distance_m&limit=2", ["ride", "walk"]),
        ("sort=duration_s", ["run", "swim", "walk", "ride"]),
        ("limit=2&offset=2", ["ride", "swim"]),
    ],
)
def test_filters_sorting_paging(
    client: TestClient, journal: Account, query: str, activities: list[str]
) -> None:
    page = client.get(f"/api/v1/workouts?{query}", headers=journal.headers).json()
    assert [w["activity"] for w in page["items"]] == activities


@pytest.mark.parametrize("query", ["sort=password", "activity=chess", "limit=1000"])
def test_bad_workout_query(client: TestClient, journal: Account, query: str) -> None:
    assert_problem(
        client.get(f"/api/v1/workouts?{query}", headers=journal.headers), 422, "validation-error"
    )


def test_foreign_workout_is_not_found(
    client: TestClient, journal: Account, outsider: Account
) -> None:
    workout_id = client.get("/api/v1/workouts", headers=journal.headers).json()["items"][0]["id"]
    url = f"/api/v1/workouts/{workout_id}"
    assert client.get(url, headers=journal.headers).status_code == 200
    assert_problem(client.get(url, headers=outsider.headers), 404, "not-found")
    assert_problem(client.delete(url, headers=outsider.headers), 404, "not-found")
    assert client.get("/api/v1/workouts", headers=outsider.headers).json()["total"] == 0


def test_delete_workout(client: TestClient, journal: Account) -> None:
    workout_id = client.get("/api/v1/workouts", headers=journal.headers).json()["items"][0]["id"]
    response = client.delete(f"/api/v1/workouts/{workout_id}", headers=journal.headers)
    assert response.status_code == 204
    assert client.get("/api/v1/workouts", headers=journal.headers).json()["total"] == 3


def test_counted_workout_cannot_be_deleted(
    client: TestClient, session: Session, plan_id: int, athlete: Account
) -> None:
    complete_first(session, plan_id, athlete)
    workout_id = client.get("/api/v1/workouts", headers=athlete.headers).json()["items"][0]["id"]
    response = client.delete(f"/api/v1/workouts/{workout_id}", headers=athlete.headers)
    assert_problem(response, 409, "conflict")
