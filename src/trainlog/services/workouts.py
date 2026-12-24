"""Журнал тренувань: перегляд, видалення й завантаження файлів експорту.

Тренування належать спортсмену, і бачить їх лише він сам: чужі для всіх
виглядають як неіснуючі (404).
"""

from collections.abc import Callable
from pathlib import Path

from trainlog.errors import ConflictError, ForbiddenError, NotFoundError
from trainlog.services.importer import ImportStats, WorkoutImporter
from trainlog.services.ports import ParsedFile, WorkoutRepository
from trainlog.services.views import Page, PageRequest, Viewer, WorkoutFilter, WorkoutView

# Розбирає вміст файлу за його назвою; адаптер підставляє композиційний корінь.
FileParser = Callable[[str, str, bytes], ParsedFile]


class _OneAthlete:
    """Каталог спортсменів, у якому лише той, хто завантажує файл."""

    def __init__(self, viewer: Viewer) -> None:
        self._viewer = viewer

    def athlete_ids_by_email(self) -> dict[str, int]:
        return {self._viewer.email: self._viewer.id}


class WorkoutService:
    def __init__(self, workouts: WorkoutRepository, parse: FileParser) -> None:
        self._workouts = workouts
        self._parse = parse

    def list_workouts(
        self, viewer: Viewer, page: PageRequest, filters: WorkoutFilter
    ) -> Page[WorkoutView]:
        return self._workouts.list_own(viewer.id, page, filters)

    def get(self, viewer: Viewer, workout_id: int) -> WorkoutView:
        workout = self._workouts.get_own(viewer.id, workout_id)
        if workout is None:
            raise NotFoundError(f"workout {workout_id} not found")
        return workout

    def delete(self, viewer: Viewer, workout_id: int) -> None:
        self.get(viewer, workout_id)
        if self._workouts.is_counted_in_plan(workout_id):
            raise ConflictError("workout is counted in a training plan and cannot be deleted")
        self._workouts.delete(workout_id)

    def upload(self, viewer: Viewer, filename: str, content: bytes) -> ImportStats:
        """Імпорт одного файлу GPX/CSV тим самим конвеєром, що й імпорт каталогу."""
        if viewer.is_coach:
            raise ForbiddenError("only an athlete can upload workouts")
        parsed = self._parse(Path(filename).name, viewer.email, content)
        return WorkoutImporter(_OneAthlete(viewer), self._workouts).run([parsed])
