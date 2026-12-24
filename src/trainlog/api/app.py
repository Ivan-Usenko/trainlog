"""Фабрика застосунку FastAPI.

Запуск для розробки:
    uvicorn trainlog.api.app:app --reload
"""

from importlib.metadata import version

from fastapi import FastAPI
from sqlalchemy import text

from trainlog.api import problems
from trainlog.api.deps import SessionDep
from trainlog.api.routes import auth, plans, workouts
from trainlog.api.schemas import Health

DESCRIPTION = """
Планувальник і журнал тренувань.

* **Тренер** створює плани, додає до них тренування й призначає спортсменів.
* **Спортсмен** завантажує тренування з файлів GPX/CSV і бачить свої плани.

Увійти: кнопка **Authorize** (email у полі *username*). Помилки повертаються
у форматі `application/problem+json` (RFC 9457) зі стабільним полем `type`.
"""


def create_app() -> FastAPI:
    app = FastAPI(
        title="trainlog API",
        version=version("trainlog"),
        description=DESCRIPTION,
    )
    problems.install(app)
    app.include_router(auth.router)
    app.include_router(plans.router)
    app.include_router(workouts.router)

    @app.get("/healthz", response_model=Health, tags=["system"])
    def health(session: SessionDep) -> Health:
        """Перевірка для платформи розгортання: застосунок живий і бачить базу."""
        session.execute(text("SELECT 1"))
        return Health(status="ok", database="ok", version=version("trainlog"))

    return app


app = create_app()
