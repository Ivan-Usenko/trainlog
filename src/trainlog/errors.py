"""Ієрархія винятків застосунку: один корінь і нащадки за змістом помилки.

Кожен клас відповідає одному коду стану HTTP, тож API перетворює винятки
на відповіді в одному місці, не розбираючи текст повідомлень.
"""


class TrainlogError(Exception):
    """Базовий виняток застосунку."""


class SourceError(TrainlogError):
    """Проблема з джерелом даних: файл, формат, мережа."""


class ParseError(SourceError):
    """Запис (файл тренування) не вдалося розібрати."""


class ConfigError(TrainlogError):
    """Некоректна або неповна конфігурація застосунку."""


class StorageError(TrainlogError):
    """Проблема зі сховищем: підключення, схема, транзакція. HTTP 503."""


class NotFoundError(TrainlogError):
    """Ресурсу немає або він належить іншому користувачеві. HTTP 404."""


class ConflictError(TrainlogError):
    """Запит суперечить поточному стану ресурсу. HTTP 409."""


class RuleViolationError(TrainlogError):
    """Дані коректні за формою, але порушують правило предметної області. HTTP 422."""


class AuthError(TrainlogError):
    """Користувача не автентифіковано: немає токена або він недійсний. HTTP 401."""


class ForbiddenError(TrainlogError):
    """Ресурс видно, але ця дія не дозволена роллю користувача. HTTP 403."""
