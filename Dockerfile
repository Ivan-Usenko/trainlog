# Двоетапна збірка: на першому етапі — колеса пакета, на другому — лише
# встановлений застосунок без компілятора, кешу pip і вихідних файлів.
FROM python:3.14-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip wheel --wheel-dir /wheels .


FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TRAINLOG_LOG_FORMAT=json \
    TRAINLOG_IMPORTS_DIR=/tmp/trainlog-imports

COPY --from=build /wheels /wheels
RUN pip install /wheels/*.whl && rm -rf /wheels

# Застосунок працює не від root: зламаний процес не отримає прав на контейнер.
RUN useradd --create-home --uid 10001 app
COPY --chmod=755 docker/entrypoint.sh /usr/local/bin/entrypoint.sh
USER app
WORKDIR /home/app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/healthz', timeout=4)"

ENTRYPOINT ["entrypoint.sh"]
