"""Фікстури тестів API: застосунок на тестовій базі, користувачі й токени."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from trainlog.api.app import create_app
from trainlog.api.deps import get_session, get_settings
from trainlog.config import Settings
from trainlog.domain.models import ActivityType, PlannedWorkout, Role, TrainingPlan, User
from trainlog.services.auth import TokenService
from trainlog.services.security import hash_password
from trainlog.services.views import UserView
from trainlog.storage.repositories import SqlPlanRepository, SqlUserRepository

SECRET = "test-secret-" + "x" * 40
PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session")
def password_hash() -> str:
    return hash_password(PASSWORD)  # один раз: Argon2 навмисно повільний


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, environment="test", jwt_secret=SECRET)


@pytest.fixture
def app(session: Session, settings: Settings) -> Iterator[FastAPI]:
    application = create_app()

    def test_session() -> Iterator[Session]:
        yield session

    application.dependency_overrides[get_session] = test_session
    application.dependency_overrides[get_settings] = lambda: settings
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


@dataclass(frozen=True)
class Account:
    user: UserView
    headers: dict[str, str]

    @property
    def id(self) -> int:
        return self.user.id


class MakeAccount(Protocol):
    def __call__(self, email: str, role: Role = Role.ATHLETE) -> Account: ...


@pytest.fixture
def make_account(session: Session, settings: Settings, password_hash: str) -> MakeAccount:
    tokens = TokenService(settings.jwt_secret.get_secret_value(), timedelta(minutes=5))
    users = SqlUserRepository(session)

    def make(email: str, role: Role = Role.ATHLETE) -> Account:
        name = email.split("@")[0]
        user_id = users.add(User(email, name, role), password_hash)
        view = UserView(user_id, email, name, role)
        return Account(view, {"Authorization": f"Bearer {tokens.issue(view)}"})

    return make


@pytest.fixture
def coach(make_account: MakeAccount) -> Account:
    return make_account("coach@x.dev", Role.COACH)


@pytest.fixture
def other_coach(make_account: MakeAccount) -> Account:
    return make_account("coach2@x.dev", Role.COACH)


@pytest.fixture
def athlete(make_account: MakeAccount) -> Account:
    return make_account("a@x.dev")


@pytest.fixture
def outsider(make_account: MakeAccount) -> Account:
    """Спортсмен, який не бере участі в жодному плані."""
    return make_account("b@x.dev")


@pytest.fixture
def plan_id(session: Session, coach: Account, athlete: Account) -> int:
    """План тренера на грудень, спортсмен athlete — учасник, у плані 3 тренування."""
    plans = SqlPlanRepository(session)
    pid = plans.add_plan(
        TrainingPlan(coach.id, "Грудень", date(2026, 12, 1), date(2026, 12, 31)), [athlete.id]
    )
    for day, activity in ((2, ActivityType.RUN), (4, ActivityType.RIDE), (6, ActivityType.RUN)):
        plans.add_planned(PlannedWorkout(pid, date(2026, 12, day), activity, 5000.0))
    return pid
