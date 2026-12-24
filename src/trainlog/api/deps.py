"""Залежності API — композиційний корінь веб-частини, як cli.py для консолі.

Час життя обʼєктів:
    налаштування й рушій бази — весь процес (рушій тримає пул зʼєднань);
    сесія, репозиторії, сервіси й поточний користувач — один запит.
"""

from collections.abc import Iterator
from datetime import timedelta
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from trainlog.config import Settings
from trainlog.errors import StorageError
from trainlog.services.auth import AuthService, TokenService, viewer_for
from trainlog.services.completion import CompletionService
from trainlog.services.plans import PlanService
from trainlog.services.security import hash_password, verify_password
from trainlog.services.views import Viewer
from trainlog.services.workouts import WorkoutService
from trainlog.sources.files import parse_content
from trainlog.storage.db import make_engine, make_session_factory
from trainlog.storage.repositories import (
    SqlPlanRepository,
    SqlUserRepository,
    SqlWorkoutRepository,
)

TOKEN_URL = "/api/v1/auth/token"  # noqa: S105 — адреса, а не пароль
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=TOKEN_URL)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return make_engine(get_settings().database_url)


def get_session() -> Iterator[Session]:
    """Одна транзакція на запит.

    Залежність підключається з scope="function": код після yield
    виконується до надсилання відповіді. Інакше FastAPI фіксував би
    транзакцію вже після відповіді, і клієнт отримав би 200 навіть тоді,
    коли commit не вдався.
    """
    session = make_session_factory(get_engine())()
    try:
        yield session
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise StorageError(f"transaction failed: {exc}") from exc
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session, scope="function")]


def get_token_service(settings: Annotated[Settings, Depends(get_settings)]) -> TokenService:
    return TokenService(
        settings.jwt_secret.get_secret_value(), timedelta(minutes=settings.jwt_ttl_minutes)
    )


def get_auth_service(session: SessionDep) -> AuthService:
    return AuthService(SqlUserRepository(session), hash_password, verify_password)


def get_viewer(
    token: Annotated[str, Depends(oauth2_scheme)],
    tokens: Annotated[TokenService, Depends(get_token_service)],
    session: SessionDep,
) -> Viewer:
    return viewer_for(SqlUserRepository(session), tokens.user_id(token))


def get_plan_service(session: SessionDep) -> PlanService:
    return PlanService(SqlPlanRepository(session), SqlUserRepository(session))


def get_completion_service(session: SessionDep) -> CompletionService:
    return CompletionService(SqlPlanRepository(session), SqlWorkoutRepository(session))


def get_workout_service(session: SessionDep) -> WorkoutService:
    return WorkoutService(SqlWorkoutRepository(session), parse_content)


CurrentViewer = Annotated[Viewer, Depends(get_viewer)]
Auth = Annotated[AuthService, Depends(get_auth_service)]
Tokens = Annotated[TokenService, Depends(get_token_service)]
Plans = Annotated[PlanService, Depends(get_plan_service)]
Workouts = Annotated[WorkoutService, Depends(get_workout_service)]
Completions = Annotated[CompletionService, Depends(get_completion_service)]
