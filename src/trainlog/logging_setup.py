"""Журнали: JSON по рядку на подію, з ідентифікатором запиту в кожному записі.

Ідентифікатор запиту зберігається в contextvars: його бачать усі записи,
зроблені під час обробки запиту, зокрема з глибини сервісів, і навіть
синхронні обробники FastAPI, що виконуються в окремому потоці.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Literal

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Поля, які не можна писати в журнал навіть випадково (через extra=...).
SECRET_KEYS = frozenset({"password", "token", "access_token", "authorization", "secret", "cookie"})

# Стандартні атрибути LogRecord: усе інше в записі — це extra від програміста.
_STANDARD = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "request_id",
}


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            entry["request_id"] = request_id
        for key, value in record.__dict__.items():
            if key not in _STANDARD and not key.startswith("_"):
                entry[key] = "***" if key.lower() in SECRET_KEYS else value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s [%(request_id)s] %(message)s")


def configure_logging(level: str, fmt: Literal["json", "text"] = "json") -> None:
    """Налаштовує кореневий журнал один раз; повторний виклик замінює обробник."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    handler.addFilter(RequestIdFilter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_trainlog", False):
            root.removeHandler(existing)
    handler._trainlog = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)
    # Журнал доступу uvicorn дублював би наш і не знає ідентифікатора запиту.
    logging.getLogger("uvicorn.access").disabled = True
