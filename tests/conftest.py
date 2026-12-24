"""Спільні фікстури: тестова база PostgreSQL.

Схема створюється міграціями один раз на запуск, а кожен тест працює
всередині транзакції, яку наприкінці відкочують: тести не бачать даних
один одного й не потребують очищення.
"""

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from trainlog.storage.db import make_engine
from trainlog.storage.migrate import downgrade_base, upgrade_head

DEFAULT_TEST_DATABASE_URL = "postgresql+psycopg://trainlog:trainlog@localhost:5432/trainlog_test"


@pytest.fixture(scope="session")
def database_url() -> str:
    return os.environ.get("TRAINLOG_TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    """Рушій тестової бази зі свіжою схемою.

    Локально без запущеної бази тести шару даних пропускаються; у CI
    (TRAINLOG_ENVIRONMENT=test) відсутність бази — помилка, а не пропуск.
    """
    test_engine = make_engine(database_url)
    try:
        with test_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError as exc:
        if os.environ.get("TRAINLOG_ENVIRONMENT") == "test":
            raise
        pytest.skip(f"PostgreSQL недоступна ({database_url}): docker compose up -d db — {exc}")
    downgrade_base(database_url)
    upgrade_head(database_url)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as conn:
        transaction = conn.begin()
        yield conn
        transaction.rollback()


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    """Сесія всередині зовнішньої транзакції: commit у коді стає точкою збереження."""
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield db
    db.close()
