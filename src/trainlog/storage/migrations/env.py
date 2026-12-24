"""Середовище Alembic: адреса бази — з налаштувань застосунку або з Config."""

from alembic import context
from sqlalchemy import engine_from_config, pool

from trainlog.config import Settings
from trainlog.storage.models import Base

config = context.config
target_metadata = Base.metadata

# `trainlog migrate` передає адресу явно; команда `alembic` бере її з налаштувань.
url = config.get_main_option("sqlalchemy.url") or Settings().database_url


def run_offline() -> None:
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connectable = engine_from_config(
        {"sqlalchemy.url": url}, prefix="sqlalchemy.", poolclass=pool.NullPool
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
