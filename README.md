# trainlog — планувальник і журнал тренувань

Сервіс для тренера й спортсменів. Тренер складає плани тренувань і призначає
їх спортсменам; спортсмени імпортують виконані тренування з файлів GPX/CSV
фітнес-трекерів, а сервіс зараховує їх до запланованих.

> Курсовий проєкт з дисципліни «Python-програмування».
> Робоча версія: _посилання зʼявиться після розгортання_.

## Стек

Python 3.12+ · FastAPI · SQLAlchemy 2 + Alembic · PostgreSQL 17 · gpxpy ·
pytest · mypy (strict) · ruff · import-linter · Docker Compose · GitHub Actions

## Запуск для розробки

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install

cp .env.example .env          # і замініть TRAINLOG_JWT_SECRET
docker compose up -d db       # PostgreSQL на localhost:5432
```

## Перевірки (те саме запускає CI)

```bash
ruff check . && ruff format --check .
mypy
lint-imports
pytest --cov
```

## Структура

```
src/trainlog/
├── domain/      # моделі й правила предметної області (лише стандартна бібліотека)
├── errors.py    # ієрархія винятків застосунку
├── config.py    # налаштування зі змінних середовища
└── cli.py       # інтерфейс командного рядка
tests/           # модульні, інтеграційні й наскрізні тести
docs/adr/        # архітектурні рішення
```

## Архітектурні рішення

- [ADR-001. PostgreSQL як основна СУБД](docs/adr/0001-postgresql.md)
