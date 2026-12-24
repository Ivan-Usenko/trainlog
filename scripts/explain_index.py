"""Вимір впливу індексу: EXPLAIN ANALYZE одного запиту до і після.

Запит — те, що виконує GET /api/v1/plans/{id}/workouts: пункти одного плану
за діапазоном дат, з сортуванням і першою сторінкою.

Запуск (за замовчуванням — тестова база, бо скрипт наповнює й очищає таблиці):
    python scripts/explain_index.py
    python scripts/explain_index.py --plans 5000 --per-plan 40

Друкує звіт у Markdown для docs/performance.md.
"""

import argparse
import os
import statistics
import sys

from sqlalchemy import Connection, text

from trainlog.storage.db import make_engine
from trainlog.storage.migrate import upgrade_head

INDEX = "ix_planned_workouts_plan_id_scheduled_on"
QUERY = """
SELECT id, plan_id, scheduled_on, activity, status
FROM planned_workouts
WHERE plan_id = :plan_id AND scheduled_on BETWEEN :date_from AND :date_to
ORDER BY scheduled_on, id
LIMIT 20
"""
DEFAULT_URL = "postgresql+psycopg://trainlog:trainlog@localhost:5432/trainlog_test"


def fill(conn: Connection, plans: int, per_plan: int) -> None:
    """Синтетичні дані одним SQL-запитом на таблицю — секунди, а не хвилини."""
    conn.execute(
        text("TRUNCATE users, training_plans, workouts, import_runs RESTART IDENTITY CASCADE")
    )
    conn.execute(
        text(
            "INSERT INTO users (email, display_name, role, password_hash) "
            "VALUES ('bench@trainlog.dev', 'Bench', 'coach', 'x')"
        )
    )
    conn.execute(
        text(
            "INSERT INTO training_plans (coach_id, title, starts_on, ends_on) "
            "SELECT 1, 'План ' || n, DATE '2026-01-01', DATE '2026-12-31' "
            "FROM generate_series(1, :plans) AS n"
        ),
        {"plans": plans},
    )
    conn.execute(
        text(
            "INSERT INTO planned_workouts "
            "(plan_id, scheduled_on, activity, target_distance_m, status) "
            "SELECT p, DATE '2026-01-01' + ((d * 9) % 365), 'run', 5000, 'planned' "
            "FROM generate_series(1, :plans) AS p, generate_series(1, :per_plan) AS d"
        ),
        {"plans": plans, "per_plan": per_plan},
    )
    conn.execute(text("ANALYZE"))


def explain(conn: Connection, params: dict[str, object], runs: int) -> tuple[list[str], float]:
    """План виконання й медіана часу виконання за кількома запусками."""
    times: list[float] = []
    plan: list[str] = []
    for _ in range(runs):
        rows = conn.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + QUERY), params).scalars().all()
        plan = list(rows)
        line = next(r for r in rows if r.startswith("Execution Time"))
        times.append(float(line.split(":")[1].split()[0]))
    return plan, statistics.median(times)


def main() -> None:
    parser = argparse.ArgumentParser(description="EXPLAIN ANALYZE до і після індексу")
    parser.add_argument(
        "--database-url", default=os.environ.get("TRAINLOG_TEST_DATABASE_URL", DEFAULT_URL)
    )
    parser.add_argument("--plans", type=int, default=5000)
    parser.add_argument("--per-plan", type=int, default=40)
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--force", action="store_true", help="дозволити базу без суфікса _test")
    args = parser.parse_args()

    if not args.database_url.rsplit("/", 1)[-1].endswith("_test") and not args.force:
        sys.exit("скрипт очищає таблиці: вкажіть тестову базу (…_test) або --force")

    upgrade_head(args.database_url)
    engine = make_engine(args.database_url)
    params = {"plan_id": args.plans // 2, "date_from": "2026-03-01", "date_to": "2026-06-30"}
    with engine.begin() as conn:
        fill(conn, args.plans, args.per_plan)
        rows = conn.scalar(text("SELECT count(*) FROM planned_workouts"))

        conn.execute(text(f"DROP INDEX IF EXISTS {INDEX}"))
        conn.execute(text("ANALYZE planned_workouts"))
        before_plan, before_ms = explain(conn, params, args.runs)

        conn.execute(text(f"CREATE INDEX {INDEX} ON planned_workouts (plan_id, scheduled_on)"))
        conn.execute(text("ANALYZE planned_workouts"))
        after_plan, after_ms = explain(conn, params, args.runs)

        conn.execute(
            text("TRUNCATE users, training_plans, workouts, import_runs RESTART IDENTITY CASCADE")
        )

    print(f"Рядків у planned_workouts: {rows:,}".replace(",", " "))
    print(f"Медіана {args.runs} запусків: без індексу {before_ms:.3f} мс, ", end="")
    print(f"з індексом {after_ms:.3f} мс")
    print(f"Прискорення: ×{before_ms / after_ms:.0f}\n")
    print("Без індексу:\n```\n" + "\n".join(before_plan) + "\n```\n")
    print("З індексом:\n```\n" + "\n".join(after_plan) + "\n```")


if __name__ == "__main__":
    main()
