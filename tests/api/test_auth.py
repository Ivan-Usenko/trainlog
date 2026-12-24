"""Реєстрація, вхід, токени й формат помилок."""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.api.conftest import PASSWORD, SECRET, Account
from trainlog.api.deps import get_plan_service
from trainlog.domain.models import Role
from trainlog.errors import StorageError
from trainlog.services.auth import TokenService
from trainlog.services.views import UserView

PROBLEMS = "https://trainlog.dev/problems/"


def assert_problem(response: Any, status: int, slug: str) -> dict[str, Any]:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["type"] == PROBLEMS + slug
    assert body["status"] == status
    assert "Traceback" not in response.text
    return body


# ─────────────────────────────────────────────────────────── реєстрація


def test_register_creates_athlete(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "New@X.dev", "display_name": " Нова ", "password": PASSWORD},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new@x.dev"
    assert body["display_name"] == "Нова"
    assert body["role"] == "athlete"
    assert "password" not in response.text


def test_register_duplicate_is_conflict(client: TestClient, athlete: Account) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "A@x.dev", "display_name": "x", "password": PASSWORD},
    )
    assert_problem(response, 409, "conflict")


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"email": "not-an-email", "display_name": "x", "password": PASSWORD}, "email"),
        ({"email": "n@x.dev", "display_name": "x", "password": "short"}, "password"),
        ({"email": "n@x.dev", "display_name": "  ", "password": PASSWORD}, "display_name"),
        ({"email": "n@x.dev", "display_name": "x", "password": PASSWORD, "role": "coach"}, "role"),
    ],
)
def test_register_validation(client: TestClient, body: dict[str, str], field: str) -> None:
    problem = assert_problem(
        client.post("/api/v1/auth/register", json=body), 422, "validation-error"
    )
    assert problem["errors"][0]["loc"] == ["body", field]


# ──────────────────────────────────────────────────────────────── вхід


def login(client: TestClient, email: str, password: str) -> Any:
    return client.post("/api/v1/auth/token", data={"username": email, "password": password})


def test_login_returns_working_token(client: TestClient, athlete: Account) -> None:
    response = login(client, "A@x.dev", PASSWORD)
    assert response.status_code == 200
    token = response.json()["access_token"]
    me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "a@x.dev"


@pytest.mark.parametrize(
    ("email", "password"), [("a@x.dev", "wrong-password"), ("ghost@x.dev", PASSWORD)]
)
def test_bad_credentials_look_the_same(
    client: TestClient, athlete: Account, email: str, password: str
) -> None:
    """Невірний пароль і неіснуючий email дають ту саму відповідь."""
    problem = assert_problem(login(client, email, password), 401, "unauthorized")
    assert problem["detail"] == "invalid email or password"


# ─────────────────────────────────────────────────────────────── токени


def forged(
    claims: dict[str, Any], secret: str = SECRET, algorithm: str = "HS256"
) -> dict[str, str]:
    return {"Authorization": f"Bearer {jwt.encode(claims, secret, algorithm=algorithm)}"}


def valid_claims(user_id: int) -> dict[str, Any]:
    now = datetime.now(UTC)
    return {"sub": str(user_id), "iss": "trainlog", "iat": now, "exp": now + timedelta(minutes=5)}


def test_missing_token(client: TestClient) -> None:
    response = client.get("/api/v1/users/me")
    assert_problem(response, 401, "unauthorized")
    assert response.headers["www-authenticate"] == "Bearer"


def test_garbage_token(client: TestClient) -> None:
    response = client.get("/api/v1/users/me", headers={"Authorization": "Bearer abc.def.ghi"})
    assert_problem(response, 401, "unauthorized")


def test_expired_token(client: TestClient, athlete: Account) -> None:
    claims = valid_claims(athlete.id) | {"exp": datetime.now(UTC) - timedelta(seconds=1)}
    assert_problem(client.get("/api/v1/users/me", headers=forged(claims)), 401, "unauthorized")


def test_token_signed_with_another_secret(client: TestClient, athlete: Account) -> None:
    headers = forged(valid_claims(athlete.id), secret="attacker-" + "y" * 40)
    assert_problem(client.get("/api/v1/users/me", headers=headers), 401, "unauthorized")


def test_unsigned_token_is_rejected(client: TestClient, athlete: Account) -> None:
    """Атака alg=none: токен без підпису не має прийматися."""
    token = jwt.encode(valid_claims(athlete.id), key=None, algorithm="none")
    headers = {"Authorization": f"Bearer {token}"}
    assert_problem(client.get("/api/v1/users/me", headers=headers), 401, "unauthorized")


def test_token_without_expiry_is_rejected(client: TestClient, athlete: Account) -> None:
    claims = valid_claims(athlete.id)
    del claims["exp"]
    assert_problem(client.get("/api/v1/users/me", headers=forged(claims)), 401, "unauthorized")


def test_token_of_deleted_user(client: TestClient) -> None:
    ghost = UserView(987654, "ghost@x.dev", "ghost", Role.ATHLETE)
    token = TokenService(SECRET, timedelta(minutes=5)).issue(ghost)
    response = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert_problem(response, 401, "unauthorized")


# ─────────────────────────────────────────────────── загальні помилки


def test_unknown_route_is_problem(client: TestClient) -> None:
    assert_problem(client.get("/api/v1/nope"), 404, "not-found")


def test_wrong_method_is_problem(client: TestClient) -> None:
    assert_problem(client.put("/healthz"), 405, "method-not-allowed")


def test_storage_failure_is_503_without_details(app: FastAPI, coach: Account) -> None:
    class Broken:
        def list_plans(self, *args: object) -> None:
            raise StorageError("connection refused at 10.0.0.5:5432")

    app.dependency_overrides[get_plan_service] = Broken
    response = TestClient(app).get("/api/v1/plans", headers=coach.headers)
    problem = assert_problem(response, 503, "storage-unavailable")
    assert "10.0.0.5" not in response.text
    assert problem["detail"] == "storage is temporarily unavailable"


def test_unexpected_error_is_500_without_traceback(app: FastAPI, coach: Account) -> None:
    class Buggy:
        def list_plans(self, *args: object) -> None:
            raise RuntimeError("secret internal detail")

    app.dependency_overrides[get_plan_service] = Buggy
    response = TestClient(app, raise_server_exceptions=False).get(
        "/api/v1/plans", headers=coach.headers
    )
    assert_problem(response, 500, "internal-error")
    assert "secret internal detail" not in response.text


def test_health(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_openapi_documents_all_resources(client: TestClient) -> None:
    paths = set(client.get("/openapi.json").json()["paths"])
    assert {
        "/api/v1/auth/register",
        "/api/v1/auth/token",
        "/api/v1/users/me",
        "/api/v1/plans",
        "/api/v1/plans/{plan_id}",
        "/api/v1/plans/{plan_id}/members/{athlete_id}",
        "/api/v1/plans/{plan_id}/workouts",
        "/api/v1/planned-workouts/{planned_id}",
        "/api/v1/workouts",
        "/api/v1/workouts/{workout_id}",
        "/api/v1/workouts/import",
        "/healthz",
    } <= paths
