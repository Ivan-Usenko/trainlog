"""Реєстрація, вхід і поточний користувач."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from trainlog.api.deps import Auth, CurrentViewer, Tokens, get_settings
from trainlog.api.routes import responses
from trainlog.api.schemas import RegisterIn, TokenOut, UserOut
from trainlog.config import Settings
from trainlog.errors import NotFoundError
from trainlog.services.views import UserView

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.post(
    "/auth/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    responses=responses((409, "користувач з таким email уже існує")),
)
def register(body: RegisterIn, auth: Auth) -> UserView:
    """Реєстрація спортсмена. Облікові записи тренерів створює адміністратор через CLI."""
    return auth.register(str(body.email), body.display_name, body.password)


@router.post(
    "/auth/token",
    response_model=TokenOut,
    responses=responses((401, "невірний email або пароль")),
)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    auth: Auth,
    tokens: Tokens,
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenOut:
    """Вхід за email (поле username) і паролем; повертає токен доступу.

    Формат форми OAuth2 дозволяє увійти прямо зі сторінки /docs кнопкою Authorize.
    """
    user = auth.authenticate(form.username, form.password)
    return TokenOut(access_token=tokens.issue(user), expires_in=settings.jwt_ttl_minutes * 60)


@router.get("/users/me", response_model=UserOut)
def me(viewer: CurrentViewer, auth: Auth) -> UserView:
    user = auth.profile(viewer.id)
    if user is None:
        raise NotFoundError("user not found")
    return user
