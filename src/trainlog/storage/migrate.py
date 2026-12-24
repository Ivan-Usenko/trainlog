"""Запуск міграцій Alembic із коду: CLI і тести не залежать від робочого каталогу."""

from pathlib import Path

from alembic import command
from alembic.config import Config

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def upgrade_head(database_url: str) -> None:
    """Приводить схему до останньої версії; на новій базі створює все з нуля."""
    command.upgrade(alembic_config(database_url), "head")


def downgrade_base(database_url: str) -> None:
    """Видаляє всі таблиці, створені міграціями."""
    command.downgrade(alembic_config(database_url), "base")
