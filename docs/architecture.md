# Задание 1. Архитектура и структура данных

## Принципы

1. **Единые данные, а не единое приложение.** Ядро — нормализованная база учётных операций: товары, партии, продажи, возвраты, финансовые операции. Модули (аналитика, закупки, склад, ИИ-агенты) читают и пишут через неё и ничего не знают о форматах Ozon и WB.
2. **Операции — источник правды, отчёты — производные.** Себестоимость (FIFO), остатки и P&L не вводятся руками, а пересчитываются из операций. Если операция пришла задним числом, достаточно пересчитать.
3. **Идемпотентность по внешнему ID.** Каждая операция площадки однозначно определяется парой `(marketplace, external_id)`. Повторная загрузка обновляет запись, а не добавляет новую.
4. **Деньги хранятся в копейках (INTEGER).** Так нет ошибок округления float.

## Схема архитектуры

```mermaid
flowchart LR
    subgraph Sources["Источники"]
        OZ[Ozon Seller API]
        WB[Wildberries API]
        PUR[Закупки / 1С / ручной ввод]
    end

    subgraph Integration["Слой интеграций"]
        AOZ[OzonAdapter]
        AWB[WbAdapter]
        API_IN[REST: ручной ввод]
        RAW[(raw_imports<br/>сырые ответы)]
    end

    subgraph Core["Ядро: единые данные (SQLite → PostgreSQL)"]
        MD[(Справочники<br/>products · listings · marketplaces)]
        OPS[(Операции<br/>receipts · sales · returns · financial_operations)]
        FIFO[[FIFO-движок<br/>полный пересчёт]]
        ALLOC[(cogs_allocations<br/>продажа ↔ партия)]
    end

    subgraph Modules["Модули"]
        REP[Отчёты P&L<br/>pnl.sql · stock.sql]
        UI[Дашборд собственника]
        MCPS[MCP-сервер<br/>для ИИ-агентов]
        NEXT[Будущие: закупки, склад,<br/>алерты]
    end

    OZ --> AOZ
    WB --> AWB
    PUR --> API_IN
    AOZ --> RAW
    AWB --> RAW
    AOZ -->|NormalizedSale| OPS
    AWB -->|NormalizedSale| OPS
    API_IN --> OPS
    MD --- OPS
    OPS --> FIFO --> ALLOC
    OPS --> REP
    ALLOC --> REP
    REP --> UI
    REP --> NEXT
    REP --> MCPS
    MCPS -->|через сервисный слой| OPS
    OPS --> NEXT
```

## Структура БД

Полное SQL-описание лежит в [`app/schema.sql`](../app/schema.sql).

```mermaid
erDiagram
    products ||--o{ listings : "артикулы на площадках"
    marketplaces ||--o{ listings : ""
    products ||--o{ receipts : "партии"
    products ||--o{ sales : ""
    marketplaces ||--o{ sales : ""
    sales ||--o{ returns : ""
    sales ||--o{ financial_operations : "комиссия, логистика, реклама"
    products ||--o{ financial_operations : ""
    sales ||--o{ cogs_allocations : "FIFO"
    receipts ||--o{ cogs_allocations : "из какой партии"

    products {
        int id PK
        text sku UK
        text name
    }
    marketplaces {
        text code PK
        text name
    }
    listings {
        int id PK
        int product_id FK
        text marketplace FK
        text external_id "UK(marketplace, external_id)"
    }
    receipts {
        int id PK
        int product_id FK
        date date
        int qty
        int unit_cost_kop
        text source
        text external_id
    }
    sales {
        int id PK
        int product_id FK
        text marketplace FK
        date date
        int qty
        int unit_price_kop
        text external_id "UK(marketplace, external_id)"
    }
    returns {
        int id PK
        int sale_id FK
        date date
        int qty
    }
    financial_operations {
        int id PK
        text marketplace FK
        int product_id FK
        int sale_id FK "nullable"
        date date
        text type
        int amount_kop
        text external_id
    }
    cogs_allocations {
        int id PK
        int sale_id FK
        int receipt_id FK "NULL = нехватка"
        int qty
        int unit_cost_kop
    }
    raw_imports {
        int id PK
        text source
        text payload_hash
        text payload
    }
```

## Как связаны поступления, товары, продажи и финансы

- **Товар** — единая карточка компании. Через `listings` к ней привязаны артикулы каждой площадки: Ozon `offer_id` и WB `nmId`. Так решается условие «у товара разные идентификаторы на разных площадках».
- **Поступление** — это партия со своей ценой. Если товар закупали несколько раз по разным ценам, получается несколько партий.
- **Продажа** ссылается на товар и площадку. Возвраты уменьшают проданное количество (view `sales_net`).
- **Финансовая операция** — любой расход площадки: комиссия, логистика, реклама, хранение, штраф. Её можно привязать к продаже (`sale_id`) или только к товару и площадке. Например, реклама за день не относится к конкретному заказу.
- **`cogs_allocations`** — результат FIFO: какая продажа сколько штук списала из какой партии и по какой цене. На ней держатся себестоимость, остатки и расшифровка показателей. Каждый рубль прибыли можно отследить до продажи и партии.

## Интеграция с API Ozon и Wildberries

1. Для каждой площадки есть **адаптер** (`app/importers.py`). `fetch()` забирает данные из API (в прототипе читает JSON из `mock_api/`), `parse()` приводит ответ к `NormalizedSale` и расходам.
2. Сырой ответ сохраняется в `raw_imports` вместе с хэшем. Это нужно для аудита и повторной обработки без нового запроса к площадке.
3. Запись идёт через upsert по `(marketplace, external_id)`. Повторная загрузка ничего не дублирует, а исправления площадки обновляют запись.
4. После импорта FIFO пересчитывается целиком, поэтому изменения задним числом сразу попадают в себестоимость.
5. В рабочей версии: расписание (cron или очередь), загрузка «скользящим окном» за последние N дней, токены в секретах, ретраи с учётом лимитов API. Подробно — в [answers.md](answers.md).

## Как подключать новые модули без переделки основы

- **Новая площадка** (Яндекс Маркет, Мегамаркет): новый адаптер плюс строка в `marketplaces`. Таблицы, FIFO и отчёты не меняются.
- **Новый тип расхода** (хранение, штрафы, приёмка): новое значение `type` в `financial_operations`. Отчёт уже собирает их в «прочие».
- **Модуль закупок или склада:** пишет в `receipts`, со временем добавятся `suppliers`, `purchase_orders`, `warehouses` со ссылками на существующие `products`. Остатки уже считаются по партиям.
- **ИИ-ассистент или агенты:** уже подключаются через MCP-сервер (`app/mcp_server.py`), который вызывает тот же сервисный слой, что и REST API. Это пример модуля, добавленного без изменений в ядре. Расшифровка отдаёт агенту полную цепочку «продажа → партии → расходы», и его ответ можно проверить.
- **Тяжёлая аналитика:** витрины (materialized views или отдельная схема `mart_*`), которые строятся из тех же операций.

## Обоснование технических решений

| Решение | Почему |
|---|---|
| Python + FastAPI | Быстрая разработка, встроенная валидация (Pydantic), автодокументация `/docs`. Python также удобен для ИИ-агентов и анализа данных. |
| SQLite в прототипе, PostgreSQL в рабочей версии | Схема на стандартном SQL и переносится без изменений. SQLite не требует установки. |
| Полный пересчёт FIFO | Данные меняются задним числом, а инкрементальный FIFO при этом сложен и даёт ошибки. При тысячах продаж в день полный пересчёт по одному товару занимает миллисекунды. Масштабирование — пересчёт с даты изменения и только по затронутым товарам. |
| FIFO как чистая функция без БД | Тестируется отдельно, без базы. Тот же код можно взять для планирования закупок. |
| Отчёт одним SQL-запросом (`app/sql/pnl.sql`) | Запрос можно прочитать, проверить и перенести в BI или в витрину. |
| Сервисный слой отдельно от HTTP (`service.py`) | Одни и те же правила (проверки, пересчёт FIFO) используют FastAPI, браузерная демо-версия и в будущем ИИ-агенты и фоновые задачи. |
| Фронтенд — один HTML без сборки | Для прототипа быстрее и надёжнее, чем React со сборкой. Вся логика в API, так что интерфейс можно заменить. |
