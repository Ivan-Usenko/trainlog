"""Журнал тренувань спортсмена: перегляд, видалення, завантаження файлу."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response, UploadFile, status

from trainlog.api.deps import CurrentViewer, Workouts
from trainlog.api.routes import NOT_FOUND, responses
from trainlog.api.schemas import ImportOut, WorkoutOut, WorkoutPage
from trainlog.domain.models import ActivityType
from trainlog.services.views import Page, PageRequest, WorkoutFilter, WorkoutView

router = APIRouter(prefix="/api/v1", tags=["workouts"])

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
Sort = Literal[
    "started_at", "-started_at", "distance_m", "-distance_m", "duration_s", "-duration_s"
]


@router.get("/workouts", response_model=WorkoutPage)
def list_workouts(
    viewer: CurrentViewer,
    workouts: Workouts,
    activity: ActivityType | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Annotated[Sort, Query(description="поле сортування; «-» — за спаданням")] = (
        "-started_at"
    ),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[WorkoutView]:
    """Власні тренування; фільтрація, сортування й пагінація — на сервері."""
    return workouts.list_workouts(
        viewer, PageRequest(limit, offset), WorkoutFilter(activity, date_from, date_to, sort)
    )


@router.get("/workouts/{workout_id}", response_model=WorkoutOut, responses=responses(NOT_FOUND))
def get_workout(workout_id: int, viewer: CurrentViewer, workouts: Workouts) -> WorkoutView:
    return workouts.get(viewer, workout_id)


@router.delete(
    "/workouts/{workout_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(NOT_FOUND, (409, "тренування зараховане до плану")),
)
def delete_workout(workout_id: int, viewer: CurrentViewer, workouts: Workouts) -> Response:
    workouts.delete(viewer, workout_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/workouts/import",
    response_model=ImportOut,
    status_code=status.HTTP_201_CREATED,
    responses=responses((403, "лише для спортсмена"), (413, "файл завеликий")),
)
async def upload_workouts(file: UploadFile, viewer: CurrentViewer, workouts: Workouts) -> ImportOut:
    """Завантаження файлу GPX або CSV тим самим конвеєром, що й імпорт каталогу.

    Битий запис не зупиняє імпорт: він потрапляє в `rejected` з причиною.
    """
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"file is larger than {MAX_UPLOAD_BYTES} bytes"
        )
    stats = workouts.upload(viewer, file.filename or "upload", content)
    return ImportOut.of(stats)
