# trainlog — планувальник і журнал тренувань

Сервіс для тренера й спортсменів. Тренер складає плани тренувань і призначає
їх спортсменам; спортсмени імпортують виконані тренування з файлів GPX/CSV
фітнес-трекерів, а сервіс зараховує їх до запланованих.

> Курсовий проєкт з дисципліни «Python-програмування».
> Робоча версія: _https://trainlog.onrender.com — замініть на своє посилання після розгортання_.

## Швидкий старт: усе в Docker

```bash
docker compose up -d --build     # PostgreSQL + застосунок, міграції й демо-дані
```

http://localhost:8000/docs — вхід `coach@trainlog.dev` або `athlete1@trainlog.dev`,
пароль `trainlog-demo`. Розгортання на Render (HTTPS) — [docs/deployment.md](docs/deployment.md).

## Стек

Python 3.12+ · FastAPI · SQLAlchemy 2.1 + Alembic · PostgreSQL 17 · PyJWT · Argon2 ·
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

## REST API

```bash
uvicorn trainlog.api.app:app --reload
```

Документація OpenAPI — http://127.0.0.1:8000/docs. Увійти: кнопка
**Authorize**, email у полі *username*, пароль демо-облікових записів —
`trainlog-demo`. Перевірка стану для платформи розгортання — `GET /healthz`.

| Ресурс | Методи | Хто |
|---|---|---|
| `/api/v1/auth/register` | POST | будь-хто (створює спортсмена) |
| `/api/v1/auth/token` | POST | вхід, повертає JWT |
| `/api/v1/users/me` | GET | будь-який користувач |
| `/api/v1/plans` | GET, POST | тренер — свої, спортсмен — де учасник |
| `/api/v1/plans/{id}` | GET, PATCH, DELETE | змінює лише автор-тренер |
| `/api/v1/plans/{id}/members/{athlete_id}` | PUT, DELETE | автор-тренер |
| `/api/v1/plans/{id}/workouts` | GET, POST | заплановані тренування плану |
| `/api/v1/planned-workouts/{id}` | GET, PATCH, DELETE | виконане змінити не можна (409) |
| `/api/v1/planned-workouts/{id}/completion` | POST | **ключова операція**: спортсмен зараховує своє тренування |
| `/api/v1/planned-workouts/{id}/skip` | POST | спортсмен позначає пропуск |
| `/api/v1/workouts` | GET | власні тренування: фільтри, сортування, пагінація |
| `/api/v1/workouts/{id}` | GET, DELETE | зараховане до плану видалити не можна (409) |
| `/api/v1/workouts/import` | POST | спортсмен завантажує GPX/CSV |

Чужий ресурс для всіх виглядає як неіснуючий — **404**; дія, на яку не
вистачає ролі, над видимим ресурсом — **403**. Помилки повертаються у
форматі `application/problem+json` (RFC 9457) зі стабільним полем `type`
(`…/problems/not-found`, `…/conflict`, `…/validation-error` тощо).

### Ключова операція

`POST /api/v1/planned-workouts/{id}/completion` з тілом `{"workout_id": 17}`
зараховує власне імпортоване тренування спортсмена до пункту плану.
Повтор того самого запиту повертає той самий результат з `"changed": false`
(ідемпотентність); інше тренування до вже виконаного пункту, пропущений пункт
або тренування, вже зараховане до іншого пункту, — 409; невідповідний вид чи
дата поза періодом плану — 422. З двох одночасних запитів виконується рівно
один: перехід робить умовний `UPDATE … WHERE status = 'planned'`, а унікальний
індекс на `workout_id` не дає зарахувати одне тренування двічі
(див. [ADR-004](docs/adr/0004-idempotent-completion-with-conditional-update.md)).

### Журнали

Кожен рядок журналу — JSON з полями `ts`, `level`, `logger`, `message` і
`request_id`. Ідентифікатор запиту повертається в заголовку `X-Request-ID`
і в тілі помилки (`request_id`), тож за відповіддю клієнта можна знайти всі
записи цього запиту. Безпечний `X-Request-ID` від проксі зберігається.
Паролі й токени в журнал не потрапляють. Для розробки зручніший текстовий
формат: `TRAINLOG_LOG_FORMAT=text`.

Тренера через API зареєструвати не можна — його створює адміністратор:

```bash
trainlog create-user --email head@example.com --name "Імʼя Прізвище" --role coach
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
├── api/         # FastAPI: маршрути, схеми, залежності, помилки problem+json
├── domain/      # моделі й правила предметної області (лише стандартна бібліотека)
├── services/    # сценарії й права доступу: плани, тренування, вхід, імпорт, seed
├── sources/     # адаптери джерел: розбір GPX і CSV, каталог експортів
├── storage/     # таблиці SQLAlchemy, репозиторії, міграції Alembic
├── errors.py    # ієрархія винятків застосунку
├── config.py    # налаштування зі змінних середовища
└── cli.py       # інтерфейс командного рядка
tests/           # модульні, інтеграційні й наскрізні тести
docs/adr/        # архітектурні рішення
```

## Резервні копії

```bash
scripts/backup.sh                                   # копія в backups/
scripts/restore_check.sh backups/trainlog-<дата>.dump  # відновити окремо й звірити
```

Процедура, розклад і журнал перевірки — [docs/backup.md](docs/backup.md).

## Продуктивність

Профілювання розбору GPX (×3,8 після заміни gpxpy власним потоковим розбором),
памʼять ледачого й жадібного імпорту (0,3 МБ проти 22,2 МБ) і `EXPLAIN` до й
після індексу (×142) — у [docs/performance.md](docs/performance.md). Скрипти
вимірів: `scripts/profile_import.py`, `scripts/memory_lazy_vs_eager.py`,
`scripts/explain_index.py`.

## Архітектурні рішення

- [ADR-001. PostgreSQL як основна СУБД](docs/adr/0001-postgresql.md)
- [ADR-002. Паралельний розбір файлів у процесах](docs/adr/0002-parallel-parsing-in-processes.md)
- [ADR-003. Автентифікація JWT і модель доступу «чуже — це 404»](docs/adr/0003-jwt-auth-and-access-model.md)
- [ADR-004. Ідемпотентність і паралельність ключової операції](docs/adr/0004-idempotent-completion-with-conditional-update.md)

Вимірювання індексів (`EXPLAIN ANALYZE` до і після) — у [docs/performance.md](docs/performance.md).

Межі шарів перевіряє `lint-imports`: точки входу (api, cli) → адаптери (sources, storage)
→ сервіси → домен; сервіси й домен не імпортують бібліотек бази, HTTP і форматів.
