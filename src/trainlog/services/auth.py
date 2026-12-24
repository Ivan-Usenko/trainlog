"""Реєстрація, вхід і токени доступу (JWT).

Токен підписано секретом сервера (HS256) і обмежено в часі. У ньому лише
ідентифікатор користувача: роль щоразу береться з бази, тож зміна ролі
або видалення облікового запису діє одразу, а не після закінчення токена.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt

from trainlog.domain.models import Role, User
from trainlog.errors import AuthError, ConflictError
from trainlog.services.ports import UserRepository
from trainlog.services.views import UserView, Viewer

ALGORITHM = "HS256"
ISSUER = "trainlog"

# Хеш для неіснуючого користувача: перевірка займає той самий час, і за
# тривалістю відповіді не видно, чи зареєстровано такий email.
_DUMMY_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$2vDyzSc8JaOkV6pn7IOJRA$"
    "FV5WEgpIqdPcy6yckX3iNzgkNuN2rpXW3A5IUs1Xvdw"
)


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        hash_password: Callable[[str], str],
        verify_password: Callable[[str, str], bool],
    ) -> None:
        self._users = users
        self._hash = hash_password
        self._verify = verify_password

    def register(self, email: str, display_name: str, password: str) -> UserView:
        """Самостійна реєстрація створює лише спортсмена.

        Обліковий запис тренера створюють командою CLI: інакше будь-хто
        зміг би надати собі права тренера.
        """
        return self.create_user(email, display_name, password, Role.ATHLETE)

    def create_user(self, email: str, display_name: str, password: str, role: Role) -> UserView:
        email = email.strip().lower()
        if self._users.credentials(email) is not None:
            raise ConflictError(f"user {email} already exists")
        user_id = self._users.add(User(email, display_name.strip(), role), self._hash(password))
        return UserView(user_id, email, display_name.strip(), role)

    def profile(self, user_id: int) -> UserView | None:
        return self._users.get(user_id)

    def authenticate(self, email: str, password: str) -> UserView:
        found = self._users.credentials(email.strip().lower())
        if found is None:
            self._verify(_DUMMY_HASH, password)
            raise AuthError("invalid email or password")
        user, password_hash = found
        if not self._verify(password_hash, password):
            raise AuthError("invalid email or password")
        return user


class TokenService:
    def __init__(self, secret: str, ttl: timedelta) -> None:
        self._secret = secret
        self._ttl = ttl

    def issue(self, user: UserView, now: datetime | None = None) -> str:
        issued = now or datetime.now(UTC)
        claims = {"sub": str(user.id), "iss": ISSUER, "iat": issued, "exp": issued + self._ttl}
        return jwt.encode(claims, self._secret, algorithm=ALGORITHM)

    def user_id(self, token: str) -> int:
        try:
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=[ALGORITHM],  # явний список: інакше можна підсунути alg=none
                issuer=ISSUER,
                options={"require": ["sub", "exp", "iat", "iss"]},
            )
            return int(claims["sub"])
        except (jwt.InvalidTokenError, ValueError) as exc:
            raise AuthError("invalid or expired token") from exc


def viewer_for(users: UserRepository, user_id: int) -> Viewer:
    """Хто стоїть за токеном. Видалений користувач — недійсний токен."""
    user = users.get(user_id)
    if user is None:
        raise AuthError("user no longer exists")
    return Viewer(user.id, user.role, user.email)
