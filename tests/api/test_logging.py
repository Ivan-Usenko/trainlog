"""Структуровані журнали й ідентифікатор запиту."""

import json
import logging
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import Account
from tests.api.test_completion import add_workout, planned_ids
from trainlog.api.deps import get_plan_service
from trainlog.logging_setup import JsonFormatter, RequestIdFilter, request_id_var

HEX_ID = 32


def test_response_carries_generated_request_id(client: TestClient) -> None:
    response = client.get("/healthz")
    request_id = response.headers["x-request-id"]
    assert len(request_id) == HEX_ID
    assert client.get("/healthz").headers["x-request-id"] != request_id


def test_incoming_request_id_is_kept(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "trace-from-proxy-42"})
    assert response.headers["x-request-id"] == "trace-from-proxy-42"


@pytest.mark.parametrize("unsafe", ["short", "x" * 65, "bad id with spaces", "evil\\nINFO fake"])
def test_unsafe_request_id_is_replaced(client: TestClient, unsafe: str) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": unsafe})
    assert response.headers["x-request-id"] != unsafe
    assert len(response.headers["x-request-id"]) == HEX_ID


def test_problem_body_has_the_same_request_id(client: TestClient) -> None:
    response = client.get("/api/v1/plans")
    assert response.json()["request_id"] == response.headers["x-request-id"]


def test_access_log_has_request_id_and_no_token(
    client: TestClient, coach: Account, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="trainlog.access"):
        response = client.get("/api/v1/plans?limit=5", headers=coach.headers)
    record = next(r for r in caplog.records if r.name == "trainlog.access")
    assert record.request_id == response.headers["x-request-id"]  # type: ignore[attr-defined]
    assert record.status == 200  # type: ignore[attr-defined]
    assert record.path == "/api/v1/plans"  # type: ignore[attr-defined]
    token = coach.headers["Authorization"].split()[1]
    assert token not in caplog.text


def test_service_logs_share_the_request_id(
    client: TestClient,
    session: Session,
    plan_id: int,
    athlete: Account,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Запис із глибини сервісу має той самий ідентифікатор, що й відповідь."""
    workout = add_workout(session, athlete, 2)
    first = planned_ids(session, plan_id)[0]
    with caplog.at_level(logging.INFO):
        response = client.post(
            f"/api/v1/planned-workouts/{first}/completion",
            json={"workout_id": workout},
            headers=athlete.headers,
        )
    service = next(r for r in caplog.records if r.name == "trainlog.services.completion")
    assert service.request_id == response.headers["x-request-id"]  # type: ignore[attr-defined]
    assert service.planned_id == first  # type: ignore[attr-defined]


def test_unexpected_error_still_has_request_id(app: FastAPI, coach: Account) -> None:
    class Buggy:
        def list_plans(self, *args: object) -> None:
            raise RuntimeError("boom")

    app.dependency_overrides[get_plan_service] = Buggy
    response = TestClient(app, raise_server_exceptions=False).get(
        "/api/v1/plans", headers=coach.headers
    )
    assert response.status_code == 500
    assert response.json()["request_id"] == response.headers["x-request-id"]


# ─────────────────────────────────────────────────────── формат запису


def make_record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord("trainlog.test", logging.INFO, __file__, 1, "подія %s", ("x",), None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_fields() -> None:
    token = request_id_var.set("req-12345678")
    try:
        record = make_record(planned_id=7)
        RequestIdFilter().filter(record)
        entry = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert entry["message"] == "подія x"
    assert entry["level"] == "INFO"
    assert entry["logger"] == "trainlog.test"
    assert entry["request_id"] == "req-12345678"
    assert entry["planned_id"] == 7
    assert entry["ts"].endswith("+00:00")


def test_secrets_are_masked() -> None:
    entry = json.loads(
        JsonFormatter().format(make_record(password="hunter2", Authorization="Bearer x"))
    )
    assert entry["password"] == "***"
    assert entry["Authorization"] == "***"
    assert "hunter2" not in json.dumps(entry)


def test_exception_goes_to_log_field() -> None:
    try:
        raise ValueError("усередині")
    except ValueError:
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "збій", (), sys.exc_info())
    entry = json.loads(JsonFormatter().format(record))
    assert "ValueError: усередині" in entry["exception"]
