"""Контекст запиту: ідентифікатор для кореляції журналів і журнал доступу."""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from trainlog.api.problems import unexpected_error
from trainlog.logging_setup import request_id_var

logger = logging.getLogger("trainlog.access")

HEADER = "X-Request-ID"
# Приймаємо ідентифікатор від клієнта чи проксі, лише якщо він безпечний:
# інакше через заголовок можна було б підробити рядки журналу.
_SAFE_ID = re.compile(r"[A-Za-z0-9._-]{8,64}")


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(HEADER, "")
        request_id = incoming if _SAFE_ID.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                # Неочікувані помилки Starlette обробляє вже поза цим шаром;
                # формуємо 500 тут, щоб і він мав ідентифікатор запиту.
                response = unexpected_error(request)
            response.headers[HEADER] = request_id
            logger.info(
                "%s %s -> %d",
                request.method,
                request.url.path,
                response.status_code,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            return response
        finally:
            request_id_var.reset(token)
