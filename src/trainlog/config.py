"""Налаштування застосунку: зі змінних середовища з префіксом TRAINLOG_ і файлу .env."""

from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Значення лише для розробки й тестів. У промисловому середовищі
# застосунок відмовиться запускатися, поки його не замінять.
DEV_JWT_SECRET = "dev-only-secret-change-me-before-deploying"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TRAINLOG_", extra="ignore")

    environment: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://trainlog:trainlog@localhost:5432/trainlog"
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_minutes: int = 60
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"
    imports_dir: Path = Path("data/imports")

    @model_validator(mode="after")
    def secret_is_set_in_prod(self) -> Self:
        secret = self.jwt_secret.get_secret_value()
        if self.environment == "prod" and (secret == DEV_JWT_SECRET or len(secret) < 32):
            raise ValueError("TRAINLOG_JWT_SECRET must be set to 32+ random characters in prod")
        return self
