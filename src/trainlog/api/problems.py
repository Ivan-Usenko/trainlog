"""Помилки у форматі RFC 9457 (application/problem+json).

Кожна відповідь з помилкою має стабільне поле `type` — за ним клієнт
розрізняє ситуації, не розбираючи текст. Трасування стеку й внутрішні
подробиці назовні не потрапляють ніколи: вони йдуть лише в журнал.
"""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from trainlog.errors import (
    AuthError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
    StorageError,
    TrainlogError,
)
from trainlog.logging_setup import request_id_var

logger = logging.getLogger(__name__)

PROBLEM_BASE = "https://trainlog.dev/problems/"
MEDIA_TYPE = "application/problem+json"

# Виняток застосунку → (код стану, слаг типу проблеми). Порядок важливий:
# перевіряється перший відповідний клас.
ERROR_MAP: list[tuple[type[TrainlogError], HTTPStatus, str]] = [
    (AuthError, HTTPStatus.UNAUTHORIZED, "unauthorized"),
    (ForbiddenError, HTTPStatus.FORBIDDEN, "forbidden"),
    (NotFoundError, HTTPStatus.NOT_FOUND, "not-found"),
    (ConflictError, HTTPStatus.CONFLICT, "conflict"),
    (RuleViolationError, HTTPStatus.UNPROCESSABLE_ENTITY, "rule-violation"),
    (StorageError, HTTPStatus.SERVICE_UNAVAILABLE, "storage-unavailable"),
]

HTTP_SLUGS = {
    HTTPStatus.UNAUTHORIZED: "unauthorized",
    HTTPStatus.FORBIDDEN: "forbidden",
    HTTPStatus.NOT_FOUND: "not-found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method-not-allowed",
    HTTPStatus.REQUEST_ENTITY_TOO_LARGE: "payload-too-large",
    HTTPStatus.UNSUPPORTED_MEDIA_TYPE: "unsupported-media-type",
}


def problem(
    request: Request,
    status: HTTPStatus,
    slug: str,
    detail: str,
    headers: Mapping[str, str] | None = None,
    **extra: Any,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": PROBLEM_BASE + slug,
        "title": status.phrase,
        "status": int(status),
        "detail": detail,
        "instance": request.url.path,
        **extra,
    }
    request_id = request_id_var.get()
    if request_id:
        body["request_id"] = request_id  # за ним підтримка знайде запис у журналі
    return JSONResponse(body, status_code=status, media_type=MEDIA_TYPE, headers=headers)


def _app_error(request: Request, exc: Exception) -> JSONResponse:
    for error_type, status, slug in ERROR_MAP:
        if isinstance(exc, error_type):
            if status is HTTPStatus.SERVICE_UNAVAILABLE:
                logger.error("сховище недоступне: %s", exc)
                return problem(request, status, slug, "storage is temporarily unavailable")
            headers = {"WWW-Authenticate": "Bearer"} if status is HTTPStatus.UNAUTHORIZED else None
            return problem(request, status, slug, str(exc), headers)
    return _unexpected(request, exc)


def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    # Starlette викликає обробник лише для зареєстрованого класу винятку.
    details = cast(RequestValidationError, exc).errors()
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in details]
    return problem(
        request,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "validation-error",
        "request data failed validation",
        errors=errors,
    )


def _http_error(request: Request, exc: Exception) -> JSONResponse:
    http_exc = cast(StarletteHTTPException, exc)
    status = HTTPStatus(http_exc.status_code)
    slug = HTTP_SLUGS.get(status, "http-error")
    return problem(request, status, slug, str(http_exc.detail), http_exc.headers)


def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    return unexpected_error(request)


def unexpected_error(request: Request) -> JSONResponse:
    """500 без подробиць для клієнта; трасування — лише в журнал."""
    logger.exception("неочікувана помилка під час %s %s", request.method, request.url.path)
    return problem(
        request,
        HTTPStatus.INTERNAL_SERVER_ERROR,
        "internal-error",
        "unexpected server error",
    )


def install(app: FastAPI) -> None:
    app.add_exception_handler(TrainlogError, _app_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected)
