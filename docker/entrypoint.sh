#!/bin/sh
# Точка входу контейнера.
#   без аргументів — міграції, за потреби демо-дані, потім вебсервер;
#   з аргументами  — виконати команду, наприклад: docker compose run app trainlog report
set -eu

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

trainlog migrate

# Демо-дані на порожній базі (seed не дублює записів, тож перезапуск безпечний).
if [ "${TRAINLOG_SEED_DEMO:-false}" = "true" ]; then
    trainlog bootstrap --workers 1
fi

# --proxy-headers: за проксі Render застосунок бачить справжню схему https і IP клієнта.
exec uvicorn trainlog.api.app:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --proxy-headers \
    --forwarded-allow-ips="*" \
    --no-access-log
