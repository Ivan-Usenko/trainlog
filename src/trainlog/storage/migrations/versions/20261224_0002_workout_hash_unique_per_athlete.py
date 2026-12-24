"""Відбиток тренування унікальний у межах спортсмена, а не всієї таблиці.

Раніше той самий запис (спільний заплив, переданий іншому файл) у другого
спортсмена вважався дублікатом і відкидався.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-24 19:39:48.417362
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("uq_workouts_source_hash"), "workouts", type_="unique")
    op.create_unique_constraint(
        op.f("uq_workouts_athlete_id_source_hash"), "workouts", ["athlete_id", "source_hash"]
    )


def downgrade() -> None:
    op.drop_constraint(op.f("uq_workouts_athlete_id_source_hash"), "workouts", type_="unique")
    op.create_unique_constraint(
        op.f("uq_workouts_source_hash"),
        "workouts",
        ["source_hash"],
        postgresql_nulls_not_distinct=False,
    )
