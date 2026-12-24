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
docker compose up -d db       # PostgreSQL на localhost:5432 (+ база trainlog_test)
```

## База з нуля однією командою

```bash
trainlog bootstrap --reset    # міграції + seed-дані + імпорт
```

Команда видаляє всі таблиці, застосовує міграції Alembic, створює
демонстраційних користувачів (тренер `coach@trainlog.dev`, спортсмени
`athlete1…5@trainlog.dev`, пароль — `TRAINLOG_SEED_PASSWORD`, за
замовчуванням `trainlog-demo`), два плани тренувань, генерує ~250
синтетичних файлів GPX/CSV у `data/imports/` та імпортує їх.

Окремі команди:

| Команда | Що робить |
|---|---|
| `trainlog migrate` | схема бази до останньої версії (`alembic upgrade head`) |
| `trainlog seed` | користувачі, плани й файли експорту |
| `trainlog import [DIR] [--workers N]` | імпорт GPX/CSV; повторний імпорт не дублює записів |
| `trainlog report` | підсумок по спортсменах: тренування, км, години, виконання плану |

Каталог імпорту: `data/imports/<email спортсмена>/*.gpx|*.csv`.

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
├── services/    # сценарії (імпорт, seed), протоколи портів, хешування паролів
├── sources/     # адаптери джерел: розбір GPX і CSV, каталог експортів
├── storage/     # таблиці SQLAlchemy, репозиторії, міграції Alembic
├── errors.py    # ієрархія винятків застосунку
├── config.py    # налаштування зі змінних середовища
└── cli.py       # інтерфейс командного рядка
tests/           # модульні, інтеграційні й наскрізні тести
docs/adr/        # архітектурні рішення
```

## Архітектурні рішення

- [ADR-001. PostgreSQL як основна СУБД](docs/adr/0001-postgresql.md)
- [ADR-002. Паралельний розбір файлів у процесах](docs/adr/0002-parallel-parsing-in-processes.md)

Межі шарів перевіряє `lint-imports`: точка входу → адаптери (sources, storage)
→ сервіси → домен; сервіси й домен не імпортують бібліотек бази, HTTP і форматів.
