"""Плани тренувань, їхні учасники й заплановані тренування."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from trainlog.api.deps import Completions, CurrentViewer, Plans
from trainlog.api.routes import FORBIDDEN, NOT_FOUND, responses
from trainlog.api.schemas import (
    CompletionIn,
    CompletionOut,
    PlanIn,
    PlannedIn,
    PlannedOut,
    PlannedPage,
    PlannedPatch,
    PlanOut,
    PlanPage,
    PlanPatch,
    UserOut,
)
from trainlog.domain.models import PlannedStatus
from trainlog.services.views import (
    Page,
    PageRequest,
    PlannedFilter,
    PlannedWorkoutView,
    PlanView,
    UserView,
)

router = APIRouter(prefix="/api/v1", tags=["plans"])

Limit = Annotated[int, Query(ge=1, le=100, description="розмір сторінки")]
Offset = Annotated[int, Query(ge=0, description="скільки записів пропустити")]


# ─────────────────────────────────────────────────────────────── плани


@router.post(
    "/plans",
    response_model=PlanOut,
    status_code=status.HTTP_201_CREATED,
    responses=responses(FORBIDDEN),
)
def create_plan(body: PlanIn, viewer: CurrentViewer, plans: Plans) -> PlanView:
    return plans.create(viewer, body.title, body.starts_on, body.ends_on)


@router.get("/plans", response_model=PlanPage)
def list_plans(
    viewer: CurrentViewer,
    plans: Plans,
    active_on: Annotated[date | None, Query(description="плани, що діють у цей день")] = None,
    limit: Limit = 20,
    offset: Offset = 0,
) -> Page[PlanView]:
    """Тренер бачить власні плани, спортсмен — ті, учасником яких є."""
    return plans.list_plans(viewer, PageRequest(limit, offset), active_on)


@router.get("/plans/{plan_id}", response_model=PlanOut, responses=responses(NOT_FOUND))
def get_plan(plan_id: int, viewer: CurrentViewer, plans: Plans) -> PlanView:
    return plans.get(viewer, plan_id)


@router.patch("/plans/{plan_id}", response_model=PlanOut, responses=responses(NOT_FOUND, FORBIDDEN))
def update_plan(plan_id: int, body: PlanPatch, viewer: CurrentViewer, plans: Plans) -> PlanView:
    return plans.update(viewer, plan_id, body.title, body.starts_on, body.ends_on)


@router.delete(
    "/plans/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(NOT_FOUND, FORBIDDEN, (409, "у плані є виконані тренування")),
)
def delete_plan(plan_id: int, viewer: CurrentViewer, plans: Plans) -> Response:
    plans.delete(viewer, plan_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ──────────────────────────────────────────────── учасники («багато-до-багатьох»)


@router.get(
    "/plans/{plan_id}/members", response_model=list[UserOut], responses=responses(NOT_FOUND)
)
def list_members(plan_id: int, viewer: CurrentViewer, plans: Plans) -> list[UserView]:
    return plans.members(viewer, plan_id)


@router.put(
    "/plans/{plan_id}/members/{athlete_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(NOT_FOUND, FORBIDDEN),
)
def add_member(plan_id: int, athlete_id: int, viewer: CurrentViewer, plans: Plans) -> Response:
    """Ідемпотентно: PUT того самого учасника вдруге нічого не змінює."""
    plans.add_member(viewer, plan_id, athlete_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/plans/{plan_id}/members/{athlete_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(NOT_FOUND, FORBIDDEN),
)
def remove_member(plan_id: int, athlete_id: int, viewer: CurrentViewer, plans: Plans) -> Response:
    plans.remove_member(viewer, plan_id, athlete_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ──────────────────────────────────────────────── заплановані тренування


@router.post(
    "/plans/{plan_id}/workouts",
    response_model=PlannedOut,
    status_code=status.HTTP_201_CREATED,
    responses=responses(NOT_FOUND, FORBIDDEN),
)
def add_planned(
    plan_id: int, body: PlannedIn, viewer: CurrentViewer, plans: Plans
) -> PlannedWorkoutView:
    return plans.add_planned(
        viewer,
        plan_id,
        body.scheduled_on,
        body.activity,
        body.target_distance_m,
        body.target_duration_s,
    )


@router.get("/plans/{plan_id}/workouts", response_model=PlannedPage, responses=responses(NOT_FOUND))
def list_planned(
    plan_id: int,
    viewer: CurrentViewer,
    plans: Plans,
    status_filter: Annotated[PlannedStatus | None, Query(alias="status")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Limit = 20,
    offset: Offset = 0,
) -> Page[PlannedWorkoutView]:
    return plans.list_planned(
        viewer,
        plan_id,
        PageRequest(limit, offset),
        PlannedFilter(status_filter, date_from, date_to),
    )


@router.get(
    "/planned-workouts/{planned_id}", response_model=PlannedOut, responses=responses(NOT_FOUND)
)
def get_planned(planned_id: int, viewer: CurrentViewer, plans: Plans) -> PlannedWorkoutView:
    return plans.get_planned(viewer, planned_id)


@router.patch(
    "/planned-workouts/{planned_id}",
    response_model=PlannedOut,
    responses=responses(NOT_FOUND, FORBIDDEN, (409, "тренування вже виконане")),
)
def update_planned(
    planned_id: int, body: PlannedPatch, viewer: CurrentViewer, plans: Plans
) -> PlannedWorkoutView:
    return plans.update_planned(
        viewer,
        planned_id,
        body.scheduled_on,
        body.activity,
        body.target_distance_m,
        body.target_duration_s,
    )


@router.delete(
    "/planned-workouts/{planned_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(NOT_FOUND, FORBIDDEN, (409, "тренування вже виконане")),
)
def delete_planned(planned_id: int, viewer: CurrentViewer, plans: Plans) -> Response:
    plans.delete_planned(viewer, planned_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ─────────────────────────────────────────────────────── ключова операція


@router.post(
    "/planned-workouts/{planned_id}/completion",
    response_model=CompletionOut,
    responses=responses(
        NOT_FOUND,
        FORBIDDEN,
        (409, "пункт уже виконано іншим тренуванням, пропущено, або тренування вже зараховане"),
        (422, "вид тренування не збігається з планом або дата поза періодом плану"),
    ),
)
def complete_planned(
    planned_id: int, body: CompletionIn, viewer: CurrentViewer, completions: Completions
) -> CompletionOut:
    """Зарахувати власне імпортоване тренування до запланованого.

    Ідемпотентно: повтор із тим самим тренуванням повертає той самий результат
    з `changed: false`. З двох одночасних запитів з різними тренуваннями
    виконається один, другий отримає 409.
    """
    result = completions.complete(viewer, planned_id, body.workout_id)
    return CompletionOut(
        planned_workout=PlannedOut.model_validate(result.planned),
        target_met=result.target_met,
        changed=result.changed,
    )


@router.post(
    "/planned-workouts/{planned_id}/skip",
    response_model=PlannedOut,
    responses=responses(NOT_FOUND, FORBIDDEN, (409, "пункт уже виконано")),
)
def skip_planned(
    planned_id: int, viewer: CurrentViewer, completions: Completions
) -> PlannedWorkoutView:
    """Позначити заплановане тренування пропущеним (ідемпотентно)."""
    return completions.skip(viewer, planned_id)
