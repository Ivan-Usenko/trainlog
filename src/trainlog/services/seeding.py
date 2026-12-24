"""Демонстраційні користувачі й плани для seed-даних.

Повторний запуск нічого не дублює: наявних користувачів пропускає, а
плани створює лише тоді, коли користувачі зʼявилися вперше.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from trainlog.domain.models import ActivityType, PlannedWorkout, Role, TrainingPlan, User
from trainlog.services.ports import PlanStore, UserStore

COACH = ("coach@trainlog.dev", "Олена Коваль")
ATHLETE_NAMES = [
    "Андрій Мельник",
    "Ірина Бондар",
    "Тарас Шевчук",
    "Софія Ткаченко",
    "Максим Кравець",
    "Дарина Лисенко",
    "Олег Савченко",
    "Наталія Руденко",
]
PLAN_START = date(2026, 12, 7)  # понеділок
PLAN_WEEKS = 8


@dataclass(frozen=True, slots=True)
class SeedResult:
    coach_email: str
    athlete_emails: list[str]
    created_users: int
    created_plans: int
    created_planned: int


def athlete_emails(count: int) -> list[str]:
    return [f"athlete{n}@trainlog.dev" for n in range(1, count + 1)]


def seed_users_and_plans(
    users: UserStore,
    plans: PlanStore,
    hash_password: Callable[[str], str],
    athletes: int,
    password: str,
) -> SeedResult:
    if not 2 <= athletes <= len(ATHLETE_NAMES):
        raise ValueError(f"athletes must be between 2 and {len(ATHLETE_NAMES)}")
    existing = users.ids_by_email()
    emails = athlete_emails(athletes)
    password_hash = hash_password(password)  # один хеш: Argon2 навмисно повільний

    created = 0
    wanted = [(COACH[0], COACH[1], Role.COACH)]
    wanted += [(e, n, Role.ATHLETE) for e, n in zip(emails, ATHLETE_NAMES, strict=False)]
    for email, name, role in wanted:
        if email not in existing:
            existing[email] = users.add(User(email, name, role), password_hash)
            created += 1

    plans_created = planned_created = 0
    if created:
        coach_id = existing[COACH[0]]
        ids = [existing[e] for e in emails]
        half = len(ids) // 2 + 1
        # Середній спортсмен у двох планах: звʼязок «багато-до-багатьох» у дії.
        for title, members, schedule in (
            ("Підготовка до 10 км", ids[:half], _ten_k_schedule),
            ("Загальна витривалість", ids[half - 1 :], _endurance_schedule),
        ):
            plan = TrainingPlan(
                coach_id, title, PLAN_START, PLAN_START + timedelta(weeks=PLAN_WEEKS, days=-1)
            )
            plan_id = plans.add_plan(plan, members)
            plans_created += 1
            for item in schedule(plan_id):
                plans.add_planned(item)
                planned_created += 1

    return SeedResult(COACH[0], emails, created, plans_created, planned_created)


def _ten_k_schedule(plan_id: int) -> list[PlannedWorkout]:
    """Три пробіжки на тиждень із поступовим зростанням дистанції."""
    items = []
    for week in range(PLAN_WEEKS):
        monday = PLAN_START + timedelta(weeks=week)
        base = 5000 + 500 * week
        for offset, distance in ((0, base), (2, base), (5, base + 2000)):
            items.append(
                PlannedWorkout(
                    plan_id, monday + timedelta(days=offset), ActivityType.RUN, float(distance)
                )
            )
    return items


def _endurance_schedule(plan_id: int) -> list[PlannedWorkout]:
    """Велосипед за часом, ходьба й плавання за дистанцією."""
    items = []
    for week in range(PLAN_WEEKS):
        monday = PLAN_START + timedelta(weeks=week)
        items += [
            PlannedWorkout(
                plan_id, monday + timedelta(days=1), ActivityType.RIDE, target_duration_s=3600
            ),
            PlannedWorkout(plan_id, monday + timedelta(days=3), ActivityType.WALK, 6000.0),
            PlannedWorkout(plan_id, monday + timedelta(days=6), ActivityType.SWIM, 1500.0),
        ]
    return items
