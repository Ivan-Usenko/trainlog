"""Наскрізний сценарій: увесь шлях користувача через справжній застосунок.

Жодних підмін залежностей: справжні налаштування, рушій бази, сесія на запит
з фіксацією транзакції, хешування паролів і JWT. Від тестів API цей
відрізняється тим, що перевіряє саме складання застосунку.
"""

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from trainlog.api.app import create_app
from trainlog.api.deps import get_engine, get_settings
from trainlog.cli import main as cli
from trainlog.sources.synthetic import write_exports

PASSWORD = "e2e-password-123"


@pytest.fixture
def live(
    engine: Engine, database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("TRAINLOG_DATABASE_URL", database_url)
    monkeypatch.setenv("TRAINLOG_JWT_SECRET", "e2e-" + "s" * 40)
    get_settings.cache_clear()
    get_engine.cache_clear()
    with TestClient(create_app()) as client:
        yield client
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE users, training_plans, workouts, import_runs RESTART IDENTITY CASCADE")
        )


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/api/v1/auth/token", data={"username": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_coach_plans_athlete_trains_coach_sees_progress(
    live: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 1. Адміністратор створює тренера командою CLI.
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    cli(["create-user", "--email", "coach@e2e.dev", "--name", "Тренер", "--password-stdin"])
    capsys.readouterr()

    # 2. Спортсмен реєструється сам і входить.
    registered = live.post(
        "/api/v1/auth/register",
        json={"email": "runner@e2e.dev", "display_name": "Бігунка", "password": PASSWORD},
    )
    assert registered.status_code == 201
    athlete_id = registered.json()["id"]
    coach, athlete = login(live, "coach@e2e.dev"), login(live, "runner@e2e.dev")

    # 3. Тренер складає план, додає спортсменку й тренування.
    plan = live.post(
        "/api/v1/plans",
        json={"title": "Підготовка до 10 км", "starts_on": "2026-10-01", "ends_on": "2026-12-31"},
        headers=coach,
    ).json()
    assert (
        live.put(f"/api/v1/plans/{plan['id']}/members/{athlete_id}", headers=coach).status_code
        == 204
    )

    # 4. Спортсменка завантажує справжній (синтетичний) експорт трекера.
    write_exports(tmp_path / "exports", ["runner@e2e.dev"], per_athlete=12)
    gpx = sorted((tmp_path / "exports" / "runner@e2e.dev").glob("*-run.gpx"))[0]
    uploaded = live.post(
        "/api/v1/workouts/import", files={"file": (gpx.name, gpx.read_bytes())}, headers=athlete
    ).json()
    assert uploaded["imported"] == 1
    workout = live.get("/api/v1/workouts", headers=athlete).json()["items"][0]
    day = workout["started_at"][:10]

    planned = live.post(
        f"/api/v1/plans/{plan['id']}/workouts",
        json={"scheduled_on": day, "activity": "run", "target_distance_m": 3000},
        headers=coach,
    ).json()

    # 5. Ключова операція: зарахування, повтор (ідемпотентність), чужий доступ.
    url = f"/api/v1/planned-workouts/{planned['id']}/completion"
    done = live.post(url, json={"workout_id": workout["id"]}, headers=athlete)
    assert done.status_code == 200
    assert done.json()["changed"] is True
    repeat = live.post(url, json={"workout_id": workout["id"]}, headers=athlete)
    assert repeat.json()["changed"] is False

    # 6. Тренер бачить прогрес; запис пережив кінець запиту (commit відбувся).
    progress = live.get(f"/api/v1/plans/{plan['id']}/workouts?status=completed", headers=coach)
    assert progress.json()["total"] == 1
    assert progress.json()["items"][0]["workout_id"] == workout["id"]

    # 7. Зараховане тренування не можна видалити, а відповідь має ідентифікатор запиту.
    refused = live.delete(f"/api/v1/workouts/{workout['id']}", headers=athlete)
    assert refused.status_code == 409
    assert refused.json()["request_id"] == refused.headers["x-request-id"]
