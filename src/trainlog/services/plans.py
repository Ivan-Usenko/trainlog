"""Плани тренувань: що видно кожній ролі й що їй дозволено.

Правило видимості: тренер бачить лише власні плани, спортсмен — лише ті,
учасником яких є. Чужий план для всіх виглядає як неіснуючий (404), щоб
відповідь не підтверджувала навіть факт його існування. Дія, на яку не
вистачає ролі, над видимим планом — 403.
"""

from datetime import date

from trainlog.domain.models import ActivityType, PlannedStatus, PlannedWorkout, Role, TrainingPlan
from trainlog.errors import ConflictError, ForbiddenError, NotFoundError, RuleViolationError
from trainlog.services.ports import PlanRepository, UserRepository
from trainlog.services.views import (
    Page,
    PageRequest,
    PlannedFilter,
    PlannedWorkoutView,
    PlanView,
    UserView,
    Viewer,
)


class PlanService:
    def __init__(self, plans: PlanRepository, users: UserRepository) -> None:
        self._plans = plans
        self._users = users

    # ─────────────────────────────────────────────────────────── плани

    def create(self, viewer: Viewer, title: str, starts_on: date, ends_on: date) -> PlanView:
        if not viewer.is_coach:
            raise ForbiddenError("only a coach can create training plans")
        plan = _plan(viewer.id, title, starts_on, ends_on)
        plan_id = self._plans.add_plan(plan, [])
        return self.get(viewer, plan_id)

    def get(self, viewer: Viewer, plan_id: int) -> PlanView:
        plan = self._plans.get_visible(viewer, plan_id)
        if plan is None:
            raise NotFoundError(f"training plan {plan_id} not found")
        return plan

    def list_plans(
        self, viewer: Viewer, page: PageRequest, active_on: date | None
    ) -> Page[PlanView]:
        return self._plans.list_visible(viewer, page, active_on)

    def update(
        self,
        viewer: Viewer,
        plan_id: int,
        title: str | None,
        starts_on: date | None,
        ends_on: date | None,
    ) -> PlanView:
        current = self._owned(viewer, plan_id)
        plan = _plan(
            viewer.id,
            title if title is not None else current.title,
            starts_on or current.starts_on,
            ends_on or current.ends_on,
        )
        self._plans.update_plan(plan_id, plan.title, plan.starts_on, plan.ends_on)
        return self.get(viewer, plan_id)

    def delete(self, viewer: Viewer, plan_id: int) -> None:
        self._owned(viewer, plan_id)
        if self._plans.has_completed(plan_id):
            raise ConflictError("plan has completed workouts and cannot be deleted")
        self._plans.delete_plan(plan_id)

    # ─────────────────────────────────────────────────────── учасники

    def members(self, viewer: Viewer, plan_id: int) -> list[UserView]:
        self.get(viewer, plan_id)
        return self._plans.members(plan_id)

    def add_member(self, viewer: Viewer, plan_id: int, athlete_id: int) -> None:
        """Ідемпотентно: повторне додавання того самого спортсмена нічого не змінює."""
        self._owned(viewer, plan_id)
        athlete = self._users.get(athlete_id)
        if athlete is None or athlete.role is not Role.ATHLETE:
            raise NotFoundError(f"athlete {athlete_id} not found")
        self._plans.add_member(plan_id, athlete_id)

    def remove_member(self, viewer: Viewer, plan_id: int, athlete_id: int) -> None:
        self._owned(viewer, plan_id)
        if not self._plans.remove_member(plan_id, athlete_id):
            raise NotFoundError(f"athlete {athlete_id} is not a member of plan {plan_id}")

    # ────────────────────────────────────────── заплановані тренування

    def add_planned(
        self,
        viewer: Viewer,
        plan_id: int,
        scheduled_on: date,
        activity: ActivityType,
        target_distance_m: float | None,
        target_duration_s: int | None,
    ) -> PlannedWorkoutView:
        plan = self._owned(viewer, plan_id)
        item = _planned(plan_id, scheduled_on, activity, target_distance_m, target_duration_s)
        _check_in_period(plan, scheduled_on)
        return self._planned_view(self._plans.add_planned(item))

    def list_planned(
        self, viewer: Viewer, plan_id: int, page: PageRequest, filters: PlannedFilter
    ) -> Page[PlannedWorkoutView]:
        self.get(viewer, plan_id)
        return self._plans.list_planned(plan_id, page, filters)

    def get_planned(self, viewer: Viewer, planned_id: int) -> PlannedWorkoutView:
        item = self._plans.get_planned(planned_id)
        if item is None or self._plans.get_visible(viewer, item.plan_id) is None:
            raise NotFoundError(f"planned workout {planned_id} not found")
        return item

    def update_planned(
        self,
        viewer: Viewer,
        planned_id: int,
        scheduled_on: date | None,
        activity: ActivityType | None,
        target_distance_m: float | None,
        target_duration_s: int | None,
    ) -> PlannedWorkoutView:
        current = self.get_planned(viewer, planned_id)
        plan = self._owned(viewer, current.plan_id)
        if current.status is not PlannedStatus.PLANNED:
            raise ConflictError(f"planned workout is {current.status} and cannot be changed")
        day = scheduled_on or current.scheduled_on
        item = _planned(
            current.plan_id,
            day,
            activity or current.activity,
            target_distance_m if target_distance_m is not None else current.target_distance_m,
            target_duration_s if target_duration_s is not None else current.target_duration_s,
        )
        _check_in_period(plan, day)
        self._plans.update_planned(planned_id, item)
        return self._planned_view(planned_id)

    def delete_planned(self, viewer: Viewer, planned_id: int) -> None:
        current = self.get_planned(viewer, planned_id)
        self._owned(viewer, current.plan_id)
        if current.status is PlannedStatus.COMPLETED:
            raise ConflictError("completed workout cannot be removed from the plan")
        self._plans.delete_planned(planned_id)

    # ──────────────────────────────────────────────────────── допоміжне

    def _owned(self, viewer: Viewer, plan_id: int) -> PlanView:
        """План, яким може керувати цей користувач, — тобто його автор-тренер."""
        plan = self.get(viewer, plan_id)
        if plan.coach_id != viewer.id:
            raise ForbiddenError("only the coach who created the plan can change it")
        return plan

    def _planned_view(self, planned_id: int) -> PlannedWorkoutView:
        item = self._plans.get_planned(planned_id)
        if item is None:  # щойно записаний рядок не може зникнути в тій самій транзакції
            raise NotFoundError(f"planned workout {planned_id} not found")
        return item


def _plan(coach_id: int, title: str, starts_on: date, ends_on: date) -> TrainingPlan:
    try:
        return TrainingPlan(coach_id, title.strip(), starts_on, ends_on)
    except ValueError as exc:
        raise RuleViolationError(str(exc)) from exc


def _planned(
    plan_id: int,
    scheduled_on: date,
    activity: ActivityType,
    target_distance_m: float | None,
    target_duration_s: int | None,
) -> PlannedWorkout:
    try:
        return PlannedWorkout(plan_id, scheduled_on, activity, target_distance_m, target_duration_s)
    except ValueError as exc:
        raise RuleViolationError(str(exc)) from exc


def _check_in_period(plan: PlanView, day: date) -> None:
    if not plan.starts_on <= day <= plan.ends_on:
        raise RuleViolationError(
            f"{day} is outside the plan period {plan.starts_on} – {plan.ends_on}"
        )
