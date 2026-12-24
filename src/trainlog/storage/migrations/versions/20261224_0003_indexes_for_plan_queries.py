"""Індекси для запитів планів: пункти плану за датами й плани спортсмена.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-24 20:04:38.229112
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        op.f("ix_plan_members_athlete_id"), "plan_members", ["athlete_id"], unique=False
    )
    op.create_index(
        op.f("ix_planned_workouts_plan_id_scheduled_on"),
        "planned_workouts",
        ["plan_id", "scheduled_on"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_planned_workouts_plan_id_scheduled_on"), table_name="planned_workouts")
    op.drop_index(op.f("ix_plan_members_athlete_id"), table_name="plan_members")
