"""Інтерфейс командного рядка — точка входу й місце, де збираються залежності.

Команди:
    trainlog migrate              схема бази до останньої версії
    trainlog seed                 демонстраційні користувачі, плани й файли експорту
    trainlog import [DIR]         імпорт тренувань із каталогу GPX/CSV
    trainlog report               підсумок по спортсменах
    trainlog bootstrap [--reset]  усе разом: база з нуля однією командою
    trainlog create-user          обліковий запис (зокрема тренера)
"""

import argparse
import getpass
import logging
import os
import sys
import time
from importlib.metadata import version
from pathlib import Path

from trainlog.config import Settings
from trainlog.domain.models import Role
from trainlog.errors import TrainlogError
from trainlog.logging_setup import configure_logging
from trainlog.services.auth import AuthService
from trainlog.services.importer import ImportStats, WorkoutImporter
from trainlog.services.security import hash_password, verify_password
from trainlog.services.seeding import SeedResult, athlete_emails, seed_users_and_plans
from trainlog.sources.files import discover, parse_files
from trainlog.sources.synthetic import write_exports
from trainlog.storage.db import make_engine, make_session_factory, session_scope
from trainlog.storage.migrate import downgrade_base, upgrade_head
from trainlog.storage.repositories import (
    SqlImportRunRepository,
    SqlPlanRepository,
    SqlReportRepository,
    SqlUserRepository,
    SqlWorkoutRepository,
)

logger = logging.getLogger("trainlog.cli")

DEMO_PASSWORD_ENV = "TRAINLOG_SEED_PASSWORD"  # noqa: S105 — назва змінної, а не пароль
DEFAULT_DEMO_PASSWORD = "trainlog-demo"  # noqa: S105 — лише для демонстраційних облікових записів


# ──────────────────────────────────────────────────────────── команди


def cmd_migrate(settings: Settings, _args: argparse.Namespace) -> None:
    upgrade_head(settings.database_url)
    logger.info("схема бази в актуальному стані")


def cmd_seed(settings: Settings, args: argparse.Namespace) -> None:
    result = seed(settings, args.dir, args.athletes, args.per_athlete)
    print(f"Користувачів створено: {result.created_users} (тренер {result.coach_email})")
    print(f"Планів: {result.created_plans}, запланованих тренувань: {result.created_planned}")
    print(f"Файли експорту: {args.dir}")


def cmd_import(settings: Settings, args: argparse.Namespace) -> None:
    started = time.perf_counter()
    stats = import_dir(settings, args.dir, args.workers)
    print_stats(stats, time.perf_counter() - started)


def cmd_report(settings: Settings, _args: argparse.Namespace) -> None:
    factory = make_session_factory(make_engine(settings.database_url))
    with session_scope(factory) as session:
        rows = list(SqlReportRepository(session).athlete_summaries())
    print(f"{'Спортсмен':<26}{'трен.':>6}{'км':>8}{'год':>7}{'план':>6}{'вик.':>6}")
    for row in rows:
        print(
            f"{row.email:<26}{row.workouts:>6}{row.distance_km:>8.1f}{row.hours:>7.1f}"
            f"{row.planned:>6}{row.completed:>6}"
        )


def cmd_bootstrap(settings: Settings, args: argparse.Namespace) -> None:
    """База з нуля однією командою: міграції, seed-дані, імпорт."""
    if args.reset:
        downgrade_base(settings.database_url)
        logger.info("усі таблиці видалено")
    upgrade_head(settings.database_url)
    result = seed(settings, args.dir, args.athletes, args.per_athlete)
    logger.info("seed: користувачів %d, планів %d", result.created_users, result.created_plans)
    started = time.perf_counter()
    stats = import_dir(settings, args.dir, args.workers)
    print_stats(stats, time.perf_counter() - started)


def cmd_create_user(settings: Settings, args: argparse.Namespace) -> None:
    """Тренера через API зареєструвати не можна, тож його створює адміністратор тут.

    Пароль вводиться без відлуння або подається в stdin (--password-stdin),
    щоб не потрапити в історію командного рядка.
    """
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Пароль: ")
    if len(password) < 10:
        raise SystemExit("пароль має містити щонайменше 10 символів")
    factory = make_session_factory(make_engine(settings.database_url))
    with session_scope(factory) as session:
        auth = AuthService(SqlUserRepository(session), hash_password, verify_password)
        user = auth.create_user(args.email, args.name, password, Role(args.role))
    print(f"Створено {user.role}: {user.email} (id {user.id})")


# ─────────────────────────────────────────────────── складання сценаріїв


def seed(settings: Settings, directory: Path, athletes: int, per_athlete: int) -> SeedResult:
    password = os.environ.get(DEMO_PASSWORD_ENV, DEFAULT_DEMO_PASSWORD)
    factory = make_session_factory(make_engine(settings.database_url))
    with session_scope(factory) as session:
        result = seed_users_and_plans(
            SqlUserRepository(session),
            SqlPlanRepository(session),
            hash_password,
            athletes=athletes,
            password=password,
        )
    generated = write_exports(directory, athlete_emails(athletes), per_athlete=per_athlete)
    logger.info(
        "створено файлів експорту: %d (навмисно битих записів: %d)",
        generated.files,
        generated.broken,
    )
    return result


def import_dir(settings: Settings, directory: Path, workers: int) -> ImportStats:
    factory = make_session_factory(make_engine(settings.database_url))
    with session_scope(factory) as session:
        runs = SqlImportRunRepository(session)
        run_id = runs.start(str(directory))
        importer = WorkoutImporter(
            SqlUserRepository(session), SqlWorkoutRepository(session, import_run_id=run_id)
        )
        stats = importer.run(parse_files(discover(directory), workers=workers))
        runs.finish(run_id, stats)
    return stats


def print_stats(stats: ImportStats, seconds: float) -> None:
    print(f"Файлів:            {stats.files}")
    print(f"Прочитано записів: {stats.records}")
    print(f"Записано:          {stats.imported}")
    print(f"Дублікатів:        {stats.duplicates}")
    print(f"Відхилено:         {stats.rejected} ({stats.rejected_share:.1f} %)")
    for reason, count in stats.reasons.most_common():
        print(f"   {reason}: {count}")
    print(f"Час:               {seconds:.2f} с")


# ───────────────────────────────────────────────────────────── розбір


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="trainlog", description="Планувальник і журнал тренувань")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('trainlog')}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="КОМАНДА")

    commands.add_parser("migrate", help="оновити схему бази").set_defaults(handler=cmd_migrate)

    def add_seed_options(cmd: argparse.ArgumentParser) -> None:
        cmd.add_argument("--athletes", type=int, default=5, help="скільки спортсменів (2–8)")
        cmd.add_argument("--per-athlete", type=int, default=60, help="тренувань на спортсмена")

    def add_workers(cmd: argparse.ArgumentParser) -> None:
        cmd.add_argument(
            "--workers",
            type=int,
            default=os.cpu_count() or 1,
            help="процесів для розбору файлів (1 — послідовно)",
        )

    seed_cmd = commands.add_parser("seed", help="демонстраційні дані")
    seed_cmd.add_argument("--dir", type=Path, default=None, help="куди писати файли експорту")
    add_seed_options(seed_cmd)
    seed_cmd.set_defaults(handler=cmd_seed)

    import_cmd = commands.add_parser("import", help="імпорт тренувань із каталогу")
    import_cmd.add_argument("dir", type=Path, nargs="?", default=None)
    add_workers(import_cmd)
    import_cmd.set_defaults(handler=cmd_import)

    commands.add_parser("report", help="підсумок по спортсменах").set_defaults(handler=cmd_report)

    user_cmd = commands.add_parser("create-user", help="створити обліковий запис")
    user_cmd.add_argument("--email", required=True)
    user_cmd.add_argument("--name", required=True, help="імʼя для відображення")
    user_cmd.add_argument("--role", choices=[r.value for r in Role], default=Role.COACH.value)
    user_cmd.add_argument("--password-stdin", action="store_true", help="прочитати пароль зі stdin")
    user_cmd.set_defaults(handler=cmd_create_user)

    boot = commands.add_parser("bootstrap", help="база з нуля: міграції, seed, імпорт")
    boot.add_argument("--reset", action="store_true", help="спершу видалити всі таблиці")
    boot.add_argument("--dir", type=Path, default=None)
    add_seed_options(boot)
    add_workers(boot)
    boot.set_defaults(handler=cmd_bootstrap)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level, settings.log_format)
    if getattr(args, "dir", None) is None and args.command in {"seed", "import", "bootstrap"}:
        args.dir = settings.imports_dir
    try:
        args.handler(settings, args)
    except TrainlogError as exc:
        logger.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
