"""Таблиці бази даних (SQLAlchemy ORM).

Це опис зберігання, а не предметної області: доменні класи з
trainlog.domain про ці таблиці нічого не знають, перетворення між ними
робить репозиторій.
"""

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from trainlog.domain.models import ActivityType, PlannedStatus, Role

# Передбачувані назви обмежень: міграції Alembic тоді однакові на будь-якій машині.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _enum[E: (Role, ActivityType, PlannedStatus)](enum: type[E], name: str) -> Enum:
    """Перелік зберігається як рядок зі CHECK-обмеженням, а не як тип PostgreSQL.

    Додати нове значення тоді можна звичайною міграцією, без ALTER TYPE.
    """
    return Enum(
        enum,
        name=name,
        native_enum=False,
        length=16,
        values_callable=lambda members: [m.value for m in members],
        validate_strings=True,
        create_constraint=True,
    )


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[Role] = mapped_column(_enum(Role, "user_role"))
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# Звʼязок «багато-до-багатьох»: спортсмен може бути в кількох планах,
# план — у кількох спортсменів. Складений первинний ключ не дає
# додати ту саму пару двічі.
plan_members = Table(
    "plan_members",
    Base.metadata,
    Column("plan_id", ForeignKey("training_plans.id", ondelete="CASCADE"), primary_key=True),
    Column("athlete_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    # Первинний ключ (plan_id, athlete_id) не допомагає шукати плани спортсмена:
    # індекс працює лише з першого стовпця. Цей — для умови видимості планів.
    Index(None, "athlete_id"),
)


class TrainingPlanRow(Base):
    __tablename__ = "training_plans"
    __table_args__ = (CheckConstraint("ends_on >= starts_on", name="period"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImportRunRow(Base):
    """Один запуск імпорту: що прочитано, що записано, що відхилено."""

    __tablename__ = "import_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(500))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    files: Mapped[int] = mapped_column(Integer, default=0)
    records: Mapped[int] = mapped_column(Integer, default=0)
    imported: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)


class WorkoutRow(Base):
    __tablename__ = "workouts"
    __table_args__ = (
        # Те саме тренування, прийшле з GPX і з CSV, має інший відбиток,
        # але той самий час початку: дублікат ловить друге обмеження.
        UniqueConstraint("athlete_id", "started_at"),
        # Відбиток унікальний для спортсмена, а не для всієї таблиці: однаковий
        # запис (спільний заплив, переданий файл) може бути в кількох людей.
        UniqueConstraint("athlete_id", "source_hash"),
        CheckConstraint("duration_s > 0", name="duration_positive"),
        CheckConstraint("distance_m >= 0", name="distance_not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    athlete_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    activity: Mapped[ActivityType] = mapped_column(_enum(ActivityType, "activity_type"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_s: Mapped[int] = mapped_column(Integer)
    distance_m: Mapped[float] = mapped_column(Float)
    source_hash: Mapped[str] = mapped_column(String(64))
    import_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_runs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PlannedWorkoutRow(Base):
    __tablename__ = "planned_workouts"
    __table_args__ = (
        CheckConstraint(
            "target_distance_m IS NOT NULL OR target_duration_s IS NOT NULL", name="has_target"
        ),
        # Те саме правило, що й у домені: виконане ⇔ є посилання на тренування.
        CheckConstraint(
            "(status = 'completed') = (workout_id IS NOT NULL)", name="completed_has_workout"
        ),
        # Заплановані тренування плану за датами — найчастіший запит API.
        # PostgreSQL не індексує зовнішні ключі сам; вимір — у docs/performance.md.
        Index(None, "plan_id", "scheduled_on"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("training_plans.id", ondelete="CASCADE"))
    scheduled_on: Mapped[date] = mapped_column(Date)
    activity: Mapped[ActivityType] = mapped_column(_enum(ActivityType, "planned_activity"))
    target_distance_m: Mapped[float | None] = mapped_column(Float)
    target_duration_s: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[PlannedStatus] = mapped_column(
        _enum(PlannedStatus, "planned_status"), default=PlannedStatus.PLANNED
    )
    # unique: одне імпортоване тренування зараховується лише до одного пункту плану.
    workout_id: Mapped[int | None] = mapped_column(
        ForeignKey("workouts.id", ondelete="RESTRICT"), unique=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
