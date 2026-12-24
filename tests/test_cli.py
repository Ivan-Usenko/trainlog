"""Наскрізний сценарій CLI: база з нуля однією командою, повторний імпорт, звіт."""

import io
from pathlib import Path

import pytest
from sqlalchemy import Engine, func, select

from trainlog.cli import main
from trainlog.storage.models import Base, ImportRunRow, PlannedWorkoutRow, UserRow, WorkoutRow


@pytest.fixture
def cli_env(
    engine: Engine, database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Engine:
    monkeypatch.setenv("TRAINLOG_DATABASE_URL", database_url)
    monkeypatch.setenv("TRAINLOG_IMPORTS_DIR", str(tmp_path / "imports"))
    monkeypatch.setenv("TRAINLOG_SEED_PASSWORD", "test-password")
    return engine


def count(engine: Engine, table: type[Base]) -> int:
    with engine.connect() as conn:
        return int(conn.scalar(select(func.count()).select_from(table)) or 0)


def test_bootstrap_import_and_report(cli_env: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    main(["bootstrap", "--reset", "--athletes", "3", "--per-athlete", "10", "--workers", "2"])
    out = capsys.readouterr().out
    assert "Записано:          30" in out
    assert "Відхилено:" in out
    assert count(cli_env, UserRow) == 4
    assert count(cli_env, WorkoutRow) == 30
    assert count(cli_env, PlannedWorkoutRow) == 48

    # Повторний імпорт того самого каталогу нічого не дублює.
    main(["import", "--workers", "1"])
    out = capsys.readouterr().out
    assert "Записано:          0" in out
    assert count(cli_env, WorkoutRow) == 30
    assert count(cli_env, ImportRunRow) == 2

    main(["report"])
    out = capsys.readouterr().out
    assert "athlete1@trainlog.dev" in out
    assert "coach@trainlog.dev" not in out

    # Відновлення бази з нуля дає той самий результат.
    main(["bootstrap", "--reset", "--athletes", "3", "--per-athlete", "10", "--workers", "1"])
    assert count(cli_env, WorkoutRow) == 30


def test_missing_directory_is_a_clean_error(
    cli_env: Engine, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    main(["migrate"])
    with pytest.raises(SystemExit) as exit_info:
        main(["import", str(tmp_path / "nowhere"), "--workers", "1"])
    assert exit_info.value.code == 1
    assert "not found" in caplog.text


def test_create_coach_from_stdin(
    cli_env: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["migrate"])
    monkeypatch.setattr("sys.stdin", io.StringIO("long-enough-password\n"))
    main(["create-user", "--email", "Head@Coach.dev", "--name", "Головний", "--password-stdin"])
    assert "Створено coach: head@coach.dev" in capsys.readouterr().out
    with cli_env.connect() as conn:
        row = conn.execute(
            select(UserRow.role, UserRow.password_hash).where(UserRow.email == "head@coach.dev")
        ).one()
    assert row.role == "coach"
    assert row.password_hash.startswith("$argon2id$")


def test_create_user_rejects_short_password(
    cli_env: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    with pytest.raises(SystemExit, match="10"):
        main(["create-user", "--email", "c@x.dev", "--name", "C", "--password-stdin"])


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "trainlog 0.1.0" in capsys.readouterr().out
