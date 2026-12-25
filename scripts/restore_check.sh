#!/bin/sh
# Перевірка відновлення: розгортає резервну копію в окрему базу й звіряє
# з робочою кількість рядків у кожній таблиці та версію схеми (Alembic).
# Робоча база при цьому не змінюється.
#
#   scripts/restore_check.sh backups/trainlog-20261224-210000.dump
#
# Запускайте одразу після backup.sh: якщо дані за цей час змінилися,
# кількості законно розійдуться.
set -eu

DUMP="${1:?використання: scripts/restore_check.sh <файл .dump>}"
PG="${PG_EXEC-docker compose exec -T db}"
DB_USER="${POSTGRES_USER:-trainlog}"
SOURCE_DB="${POSTGRES_DB:-trainlog}"
CHECK_DB="${SOURCE_DB}_restore_check"
TABLES="users training_plans plan_members planned_workouts workouts import_runs"

# shellcheck disable=SC2086
sql() { $PG psql -U "$DB_USER" -d "$1" -v ON_ERROR_STOP=1 -qtAc "$2"; }

# Два -c — дві окремі команди: DROP DATABASE не можна виконувати в транзакції.
# shellcheck disable=SC2086
$PG psql -U "$DB_USER" -d postgres -v ON_ERROR_STOP=1 -q \
    -c "SET client_min_messages = warning" -c "DROP DATABASE IF EXISTS $CHECK_DB"
sql postgres "CREATE DATABASE $CHECK_DB"
# shellcheck disable=SC2086
$PG pg_restore -U "$DB_USER" -d "$CHECK_DB" --no-owner --exit-on-error < "$DUMP"

status=0
# Заголовки латиницею: printf вирівнює за байтами, а кирилиця — два байти на літеру.
printf '%-18s %10s %10s\n' "table" "live" "restored"
for table in $TABLES; do
    source_rows=$(sql "$SOURCE_DB" "SELECT count(*) FROM $table")
    restored_rows=$(sql "$CHECK_DB" "SELECT count(*) FROM $table")
    mark=""
    if [ "$source_rows" != "$restored_rows" ]; then mark="  <- розбіжність"; status=1; fi
    printf '%-18s %10s %10s%s\n' "$table" "$source_rows" "$restored_rows" "$mark"
done

source_version=$(sql "$SOURCE_DB" "SELECT version_num FROM alembic_version")
restored_version=$(sql "$CHECK_DB" "SELECT version_num FROM alembic_version")
printf '%-18s %10s %10s\n' "alembic_version" "$source_version" "$restored_version"
[ "$source_version" = "$restored_version" ] || status=1

sql postgres "DROP DATABASE $CHECK_DB"
if [ "$status" -eq 0 ]; then
    echo "відновлення перевірено: усі таблиці й версія схеми збігаються"
else
    echo "відновлення НЕ пройшло перевірку" >&2
fi
exit "$status"
