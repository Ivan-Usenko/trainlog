"""Підключення до бази й межі транзакцій."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from trainlog.errors import StorageError


def make_engine(url: str, echo: bool = False) -> Engine:
    # pool_pre_ping: керована база в хмарі закриває простійні зʼєднання,
    # і без перевірки перший запит після паузи падав би.
    return create_engine(url, echo=echo, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Одна транзакція: commit, якщо блок завершився успішно, інакше rollback.

    Помилки бази загортаються у StorageError з причиною в __cause__;
    винятки застосунку (TrainlogError) проходять без змін.
    """
    session = factory()
    try:
        yield session
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise StorageError(f"transaction failed: {exc}") from exc
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
