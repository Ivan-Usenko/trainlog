"""Хешування паролів: Argon2id — рекомендований OWASP алгоритм для паролів.

Пароль ніде не зберігається у відкритому вигляді; у базі лежить лише
хеш із сіллю й параметрами алгоритму.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
