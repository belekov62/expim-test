# EXPIM — прототип управленческой аналитики. План

**Goal:** рабочий прототип модуля «Товарный учёт + финансовая аналитика» (FIFO, P&L по товарам и площадкам, остатки, расшифровка показателей) + архитектура + ответы на задание 3.

**Architecture:** FastAPI + SQLite. Данные маркетплейсов приходят через адаптеры (имитация API Ozon/WB) → нормализованные таблицы (идемпотентный upsert по внешнему ID) → полный пересчёт FIFO в таблицу `cogs_allocations` → отчёты одним SQL (`app/sql/pnl.sql`) → одностраничный дашборд (vanilla JS, без сборки).

**Tech Stack:** Python 3.10+, FastAPI, sqlite3 (stdlib), pytest + httpx.

## Контрольные цифры (тестовые данные задания)
Выручка 6 900; себестоимость 4 000 (A-Ozon 1 800, A-WB 1 000, Б-Ozon 1 200); расходы 1 290; прибыль 1 610; маржа 23,3 %; остатки 2 800 (A 1×1000, Б 3×600).

## Задачи
1. **Схема и данные** — `app/schema.sql`, `app/db.py`, `mock_api/*.json`.
2. **FIFO** — `app/fifo.py`: `allocate(receipts, sales) -> (allocations, shortages)` (чистая функция) + `recalculate(conn)`. Тест: разбиение продаж по партиям на данных задания; нехватка остатка помечается.
3. **Импорт** — `app/importers.py`: `OzonAdapter`, `WbAdapter`, `import_all(conn)`; upsert по `(marketplace, external_id)`, сырой ответ в `raw_imports`. Тест: повторный импорт не дублирует.
4. **Отчёты** — `app/sql/pnl.sql`, `app/reports.py`: `dashboard(conn, date_from, date_to)`, `drilldown(...)`. Тест: контрольные цифры, фильтр периода.
5. **API** — `app/main.py`: GET dashboard/operations/drilldown/products, POST receipts/sales/reset/import. Тест: добавление продажи → пересчёт; поступление задним числом меняет FIFO.
6. **UI** — `app/static/index.html`.
7. **Документы** — `docs/architecture.md` (Mermaid), `docs/answers.md`, `README.md`.

## Review Focus
- Продажа больше остатка → не молча 0, а предупреждение «нехватка» на дашборде.
- Поступление задним числом → FIFO пересчитывается с нуля, себестоимость прошлых продаж меняется.
- Повторный импорт тех же операций → без дублей.
- Поступление и продажа в один день → поступление учитывается первым.
- Пустой период → нули, маржа без деления на ноль.
