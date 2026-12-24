# Бронирование билетов в кинотеатре

Учебный проект: афиша, расписание сеансов, схема зала, автоматический поиск свободных соседних мест в ряду, тарифы, создание и отмена бронирования, расчёт заполняемости и панель администратора.

## 1. Технологический стек

* **Язык программирования:** Python 3.10+
* **База данных:** PostgreSQL 16 (основной режим по проектной документации с транзакциями и блокировкой строк `SELECT ... FOR UPDATE`), а также встроенный локальный режим SQLite для автономного запуска без внешнего сервера БД
* **Веб-интерфейс:** Flask, HTML5, CSS3
* **Тестирование и контроль версий:** pytest / unittest, Git

## 2. Структура проекта

```text
cinema-booking-practice/
├── main.py                  # Веб-приложение Flask и точка входа CLI (--demo, --seed)
├── checkpoint1.py           # Автономная демонстрация первой контрольной точки
├── demo.py                  # Сквозные сценарии проверки и начальное заполнение БД (seed)
├── modules/
│   ├── __init__.py
│   ├── models.py            # Типизированные модели (Movie, Hall, Screening, Tariff, ScreeningSeat, Booking) и валидация
│   ├── movies.py            # Catalog: фильмы, залы, расписание, редактирование, архивирование и удаление
│   ├── seats.py             # Seats: сетка мест, тарифы, алгоритм поиска соседних мест, заполняемость
│   ├── bookings.py          # Bookings: транзакционное создание, поиск и отмена бронирований
│   ├── storage.py           # Storage и Transaction: подключение к PostgreSQL/SQLite, транзакции, rollback
│   └── schema.sql           # SQL-схема базы данных (6 таблиц, внешние ключи, ограничения целостности)
├── templates/               # HTML-шаблоны интерфейса (index, screening, booking, admin, error, base)
├── static/style.css         # Таблица стилей интерфейса
├── tests/                   # Автоматизированные тесты (test_checkpoint1, test_checkpoint2, test_checkpoint3, test_web)
├── docs/                    # Пояснительная записка и проектная документация
├── compose.yaml             # Конфигурация PostgreSQL в Docker
├── requirements.txt         # Зависимости проекта
├── TEST_REPORT.md           # Отчёт о результатах тестирования
└── CHANGELOG.md             # Журнал изменений по контрольным точкам
```

## 3. Порядок установки зависимостей

Откройте папку проекта в терминале и создайте виртуальное окружение (пример для Windows PowerShell):

```powershell
py -m venv .venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

На Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## 4. Настройка хранилища и запуск приложения

### Вариант А. Запуск с PostgreSQL (основной режим)

1. Запустите PostgreSQL через Docker Compose (или используйте локальный сервер PostgreSQL):

```powershell
$env:POSTGRES_PASSWORD = "cinema_password"
docker compose up -d --wait
$env:DATABASE_URL = "postgresql://cinema:$($env:POSTGRES_PASSWORD)@127.0.0.1:5433/cinema"
```

2. Инициализируйте таблицы из `modules/schema.sql`, заполните начальные данные и запустите сервер:

```powershell
.\venv\Scripts\python.exe main.py --seed
```

При повторном запуске флаг `--seed` можно не указывать: данные сохраняются в PostgreSQL.

### Вариант Б. Локальный запуск без установки PostgreSQL (SQLite)

Если переменная `DATABASE_URL` не задана, приложение автоматически создаст локальную базу `instance/cinema.sqlite3`:

```powershell
.\venv\Scripts\python.exe main.py --seed
```

После запуска откройте в браузере **http://127.0.0.1:8000/**.

## 5. Реализованный функционал

* **Афиша и расписание (`/`):** просмотр активных фильмов, поиск по названию или жанру, фильтрация сеансов по дате, отображение текущей заполняемости зала.
* **Схема зала и бронирование (`/screenings/<id>`):** визуальная сетка рядов и мест со статусами (свободно, забронировано, недоступно), автоматический подбор $N$ соседних свободных мест в ряду, расчёт стоимости по тарифу и оформление брони в одной транзакции.
* **Управление бронью (`/bookings/<id>`):** просмотр деталей заказа по номеру и отмена бронирования с возвратом мест в статус «свободно».
* **Панель администратора (`/admin`):** сводка заполняемости всех сеансов, добавление фильмов, залов, тарифов и сеансов, редактирование и архивирование фильмов и тарифов с соблюдением целостности данных.

## 6. Запуск тестов и демонстрации

```powershell
.\venv\Scripts\python.exe -m pytest -v
.\venv\Scripts\python.exe main.py --demo
.\venv\Scripts\python.exe checkpoint1.py
```

Подробные результаты проверок приведены в `TEST_REPORT.md`.

## 7. Рекомендации по фиксации коммитов в Git

Перед отправкой в репозиторий GitHub рекомендуется зафиксировать изменения тремя последовательными коммитами:

1. `KT3: add archiving/deletion and persistence checks for storage layer` (`modules/schema.sql`, `modules/storage.py`, `modules/models.py`, `modules/movies.py`, `modules/seats.py`, `modules/bookings.py`)
2. `KT4: refactor transaction helpers, error handling and add checkpoint3 tests` (`tests/test_checkpoint3.py`, `tests/test_web.py`, `TEST_REPORT.md`)
3. `KT5: add edit/archive controls in admin UI and update documentation` (`main.py`, `templates/admin.html`, `README.md`, `CHANGELOG.md`, `docs/`)

## Учётные записи по умолчанию (после `--seed`)
- `admin` / `admin123` (роль `admin`) — полный доступ к панели администратора, каталогу, ролям и аналитике
- `cashier` / `cashier123` (роль `cashier`) — оформление и отмена любых бронирований на кассе
- `viewer` / `viewer123` (роль `viewer`) — только просмотр афиши и аналитики (без создания/отмены броней)
- `user` / `user123` (роль `user`) — стандартный пользователь (свои бронирования)

## Новый функционал (Контрольная точка 4)
- **Импорт фильмов (`/admin/import`)**: загрузка файлов CSV (UTF-8, разделитель `;` или `,`) и JSON, проверка формата и обязательных полей (`title`, `genre`, `description`, `duration_min`, `age_rating`), проверка типов и бизнес-правил, обнаружение дубликатов (внутри файла и в БД), предпросмотр, подтверждение импорта и отчёт об ошибках по строкам. Примеры файлов находятся в папке `samples/`.
- **Массовые операции (`/admin`)**: массовое архивирование и восстановление фильмов, массовая отмена бронирований с выбором записей, счётчиком выбранных объектов, подтверждением операции, проверкой прав и записью в `audit_logs`.
- **Резервное копирование (`/admin/backups`)**: ручное создание резервной копии в `instance/backups/`, сохранение даты и времени, проверка целостности (SHA-256 и структура таблиц), восстановление из выбранной копии с подтверждением и автоматическим созданием страховочной копии `pre_restore_*.json`.
