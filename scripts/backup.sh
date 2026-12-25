#!/bin/sh
# Резервна копія бази у форматі pg_dump custom (-Fc): стиснена, відновлюється
# вибірково й у базу з іншою назвою.
#
#   scripts/backup.sh                    # локальний стек (docker compose)
#   PG_EXEC="" scripts/backup.sh         # інструменти PostgreSQL встановлено локально
#
# Копії лягають у backups/ (каталог виключено з git): у них персональні дані.
set -eu

PG="${PG_EXEC-docker compose exec -T db}"
DB_USER="${POSTGRES_USER:-trainlog}"
DB_NAME="${POSTGRES_DB:-trainlog}"
OUT_DIR="${BACKUP_DIR:-backups}"
KEEP="${BACKUP_KEEP:-7}"

mkdir -p "$OUT_DIR"
FILE="$OUT_DIR/$DB_NAME-$(date +%Y%m%d-%H%M%S).dump"

# shellcheck disable=SC2086 # PG навмисно розбивається на слова: "docker compose exec -T db"
$PG pg_dump -U "$DB_USER" -d "$DB_NAME" --format=custom --no-owner > "$FILE"

if [ ! -s "$FILE" ]; then
    echo "помилка: порожня резервна копія $FILE" >&2
    rm -f "$FILE"
    exit 1
fi
echo "резервна копія: $FILE ($(du -h "$FILE" | cut -f1))"

# Зберігаємо останні $KEEP копій, старіші видаляємо.
ls -1t "$OUT_DIR"/"$DB_NAME"-*.dump | tail -n +"$((KEEP + 1))" | while read -r old; do
    rm -f "$old"
    echo "видалено стару копію: $old"
done
