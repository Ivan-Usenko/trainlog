"""Налаштування застосунку: зі змінних середовища з префіксом TRAINLOG_ і файлу .env."""

from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Значення лише для розробки й тестів. У промисловому середовищі
# застосунок відмовиться запускатися, поки його не замінять.
DEV_JWT_SECRET = "dev-only-secret-change-me-before-deploying"  # noqa: S105
DEV_SEED_PASSWORD = "trainlog-demo"  # noqa: S105 — лише демо-облікові записи поза prod


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TRAINLOG_", extra="ignore")

    environment: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://trainlog:trainlog@localhost:5432/trainlog"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_minutes: int = 60
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"
    imports_dir: Path = Path("data/imports")

    seed_password: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        """Хмарні платформи (Render, Heroku) дають postgres:// чи postgresql://.

        SQLAlchemy з такою адресою шукав би драйвер psycopg2; явно обираємо psycopg 3.
        """
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @model_validator(mode="after")
    def secret_is_set_in_prod(self) -> Self:
        secret = self.jwt_secret.get_secret_value()
        if self.environment == "prod" and (secret == DEV_JWT_SECRET or len(secret) < 32):
            raise ValueError("TRAINLOG_JWT_SECRET must be set to 32+ random characters in prod")
        return self

    def demo_password(self) -> str:
        """Пароль демо-облікових записів seed-даних.

        У prod типового пароля немає: інакше будь-хто увійшов би тренером
        на публічному сайті, прочитавши README.
        """
        if self.seed_password is not None:
            return self.seed_password.get_secret_value()
        if self.environment == "prod":
            raise ValueError("set TRAINLOG_SEED_PASSWORD to seed demo accounts in prod")
        return DEV_SEED_PASSWORD
