"""Маршрути API, згруповані за ресурсами."""

from typing import Any

Code = tuple[int, str]

NOT_FOUND: Code = (404, "не існує або належить іншому користувачу")
FORBIDDEN: Code = (403, "дія не дозволена роллю")


def responses(*codes: Code) -> dict[int | str, dict[str, Any]]:
    """Опис можливих кодів відповіді для документації OpenAPI."""
    return {code: {"description": text} for code, text in codes}
