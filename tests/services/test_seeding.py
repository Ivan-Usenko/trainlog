"""Seed-дані: користувачі, плани, звʼязок «багато-до-багатьох», ідемпотентність."""

from collections.abc import Iterable

import pytest

from trainlog.domain.models import PlannedWorkout, Role, TrainingPlan, User
from trainlog.services.security import hash_password, verify_password
from trainlog.services.seeding import COACH, seed_users_and_plans


class MemoryUsers:
    def __init__(self) -> None:
        self.users: dict[str, tuple[int, User, str]] = {}

    def add(self, user: User, password_hash: str) -> int:
        user_id = len(self.users) + 1
        self.users[user.email] = (user_id, user, password_hash)
        return user_id

    def ids_by_email(self) -> dict[str, int]:
        return {email: row[0] for email, row in self.users.items()}

    def athlete_ids_by_email(self) -> dict[str, int]:
        return {e: r[0] for e, r in self.users.items() if r[1].role is Role.ATHLETE}


class MemoryPlans:
    def __init__(self) -> None:
        self.plans: list[tuple[TrainingPlan, list[int]]] = []
        self.planned: list[PlannedWorkout] = []

    def add_plan(self, plan: TrainingPlan, member_ids: Iterable[int]) -> int:
        self.plans.append((plan, list(member_ids)))
        return len(self.plans)

    def add_planned(self, planned: PlannedWorkout) -> int:
        self.planned.append(planned)
        return len(self.planned)


def fast_hash(password: str) -> str:
    return f"hashed:{password}"


def test_seed_creates_coach_athletes_and_plans() -> None:
    users, plans = MemoryUsers(), MemoryPlans()
    result = seed_users_and_plans(users, plans, fast_hash, athletes=5, password="pw")

    assert result.created_users == 6
    assert users.users[COACH[0]][1].role is Role.COACH
    assert len(users.athlete_ids_by_email()) == 5
    assert result.created_plans == 2
    assert result.created_planned == len(plans.planned) == 48

    # Хоча б один спортсмен — у двох планах: звʼязок «багато-до-багатьох».
    first, second = (set(members) for _, members in plans.plans)
    assert first & second
    # Усі заплановані тренування — всередині періоду свого плану.
    for item in plans.planned:
        plan, _ = plans.plans[item.plan_id - 1]
        assert plan.includes(item.scheduled_on)


def test_seed_is_idempotent() -> None:
    users, plans = MemoryUsers(), MemoryPlans()
    seed_users_and_plans(users, plans, fast_hash, athletes=3, password="pw")
    again = seed_users_and_plans(users, plans, fast_hash, athletes=3, password="pw")
    assert (again.created_users, again.created_plans) == (0, 0)
    assert len(plans.plans) == 2


@pytest.mark.parametrize("athletes", [1, 9])
def test_seed_rejects_odd_athlete_counts(athletes: int) -> None:
    with pytest.raises(ValueError, match="athletes"):
        seed_users_and_plans(MemoryUsers(), MemoryPlans(), fast_hash, athletes, "pw")


def test_password_hash_roundtrip() -> None:
    stored = hash_password("correct horse")
    assert stored.startswith("$argon2id$")
    assert "correct horse" not in stored
    assert verify_password(stored, "correct horse")
    assert not verify_password(stored, "wrong")
    assert not verify_password("not-a-hash", "correct horse")
