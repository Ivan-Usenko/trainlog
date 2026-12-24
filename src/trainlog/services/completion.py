"""Ключова операція: зарахування імпортованого тренування до запланованого.

Три вимоги до неї й те, як кожну виконано:

* Транзакційність. Перевірки й зміна стану відбуваються в одній транзакції
  запиту: або змінилося все, або нічого.
* Ідемпотентність. Повтор того самого запиту (той самий пункт плану й те саме
  тренування) повертає той самий результат і нічого не змінює — клієнт може
  безпечно повторити запит після обриву звʼязку.
* Паралельні звернення. Перехід planned → completed робить один умовний
  UPDATE … WHERE status = 'planned'. З двох одночасних запитів PostgreSQL
  пропустить лише один; другий побачить нульову кількість змінених рядків,
  перечитає стан і отримає або той самий результат (повтор), або 409.
  Унікальний індекс на workout_id не дає зарахувати одне тренування до двох
  пунктів навіть у разі гонки.

Рішення «чи можна» ухвалює домен (PlannedWorkout.complete), а не SQL.
"""

import logging

from trainlog.domain.models import PlannedWorkout
from trainlog.errors import ConflictError, ForbiddenError, NotFoundError, RuleViolationError
from trainlog.services.ports import PlanRepository, WorkoutLookup
from trainlog.services.views import Completion, PlannedWorkoutView, PlanView, Viewer, WorkoutView

logger = logging.getLogger(__name__)

# Скільки разів перечитати стан, якщо паралельний запит змінив рядок між
# читанням і записом. Другої спроби завжди досить: після неї рядок уже не
# в стані planned, і домен однозначно вирішує — повтор чи конфлікт.
MAX_ATTEMPTS = 2


class CompletionService:
    def __init__(self, plans: PlanRepository, workouts: WorkoutLookup) -> None:
        self._plans = plans
        self._workouts = workouts

    def complete(self, viewer: Viewer, planned_id: int, workout_id: int) -> Completion:
        current, plan = self._visible(viewer, planned_id)
        if viewer.is_coach:
            raise ForbiddenError("only an athlete can complete a planned workout")
        workout = self._workouts.get_own(viewer.id, workout_id)
        if workout is None:
            raise NotFoundError(f"workout {workout_id} not found")
        _check_in_period(plan, workout)

        for _ in range(MAX_ATTEMPTS):
            before = _domain(current)
            after = before.complete(workout_id, workout.activity)  # Conflict / RuleViolation
            met = after.target_met(workout.distance_m, workout.duration_s)
            if after == before:
                return Completion(current, met, changed=False)
            if current.workout_id is None and self._workouts.is_counted_in_plan(workout_id):
                raise ConflictError("workout is already counted in another planned workout")
            if self._plans.try_complete(planned_id, workout_id):
                logger.info(
                    "тренування зараховано до плану",
                    extra={
                        "planned_id": planned_id,
                        "workout_id": workout_id,
                        "athlete_id": viewer.id,
                        "target_met": met,
                    },
                )
                return Completion(self._reload(planned_id), met, changed=True)
            logger.info(
                "паралельна зміна пункту плану, перечитую", extra={"planned_id": planned_id}
            )
            current = self._reload(planned_id)
        raise ConflictError("planned workout is being changed concurrently, retry the request")

    def skip(self, viewer: Viewer, planned_id: int) -> PlannedWorkoutView:
        current, _ = self._visible(viewer, planned_id)
        if viewer.is_coach:
            raise ForbiddenError("only an athlete can skip a planned workout")
        for _ in range(MAX_ATTEMPTS):
            before = _domain(current)
            after = before.skip()  # ConflictError для виконаного
            if after == before:
                return current
            if self._plans.try_skip(planned_id):
                logger.info("тренування пропущено", extra={"planned_id": planned_id})
                return self._reload(planned_id)
            current = self._reload(planned_id)
        raise ConflictError("planned workout is being changed concurrently, retry the request")

    # ──────────────────────────────────────────────────────── допоміжне

    def _visible(self, viewer: Viewer, planned_id: int) -> tuple[PlannedWorkoutView, PlanView]:
        item = self._plans.get_planned(planned_id)
        plan = None if item is None else self._plans.get_visible(viewer, item.plan_id)
        if item is None or plan is None:
            raise NotFoundError(f"planned workout {planned_id} not found")
        return item, plan

    def _reload(self, planned_id: int) -> PlannedWorkoutView:
        item = self._plans.get_planned(planned_id)
        if item is None:  # пункт видалили між читанням і записом
            raise NotFoundError(f"planned workout {planned_id} not found")
        return item


def _domain(view: PlannedWorkoutView) -> PlannedWorkout:
    return PlannedWorkout(
        plan_id=view.plan_id,
        scheduled_on=view.scheduled_on,
        activity=view.activity,
        target_distance_m=view.target_distance_m,
        target_duration_s=view.target_duration_s,
        status=view.status,
        workout_id=view.workout_id,
    )


def _check_in_period(plan: PlanView, workout: WorkoutView) -> None:
    day = workout.started_at.date()
    if not plan.starts_on <= day <= plan.ends_on:
        raise RuleViolationError(
            f"workout of {day} is outside the plan period {plan.starts_on} – {plan.ends_on}"
        )
