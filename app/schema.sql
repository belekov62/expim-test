-- EXPIM: ядро товарного учёта и финансовой аналитики.
-- Деньги храним в копейках (INTEGER), чтобы не было ошибок округления float.

PRAGMA foreign_keys = ON;

-- Справочники -----------------------------------------------------------------

CREATE TABLE IF NOT EXISTS marketplaces (
    code TEXT PRIMARY KEY,            -- 'ozon', 'wb'
    name TEXT NOT NULL
);

-- Единая карточка товара компании (мастер-данные).
CREATE TABLE IF NOT EXISTS products (
    id   INTEGER PRIMARY KEY,
    sku  TEXT NOT NULL UNIQUE,        -- внутренний артикул
    name TEXT NOT NULL
);

-- Один товар — разные идентификаторы на разных площадках.
CREATE TABLE IF NOT EXISTS listings (
    id          INTEGER PRIMARY KEY,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    marketplace TEXT    NOT NULL REFERENCES marketplaces(code),
    external_id TEXT    NOT NULL,     -- Ozon offer_id/sku, WB nmId
    UNIQUE (marketplace, external_id)
);

-- Учётные операции -------------------------------------------------------------

-- Поступление = партия товара. Каждая партия — отдельный слой FIFO.
CREATE TABLE IF NOT EXISTS receipts (
    id              INTEGER PRIMARY KEY,
    product_id      INTEGER NOT NULL REFERENCES products(id),
    date            TEXT    NOT NULL, -- ISO yyyy-mm-dd
    qty             INTEGER NOT NULL CHECK (qty > 0),
    unit_cost_kop   INTEGER NOT NULL CHECK (unit_cost_kop >= 0),
    source          TEXT    NOT NULL DEFAULT 'manual',
    external_id     TEXT,             -- номер документа поставки
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS sales (
    id              INTEGER PRIMARY KEY,
    product_id      INTEGER NOT NULL REFERENCES products(id),
    marketplace     TEXT    NOT NULL REFERENCES marketplaces(code),
    date            TEXT    NOT NULL,
    qty             INTEGER NOT NULL CHECK (qty > 0),
    unit_price_kop  INTEGER NOT NULL CHECK (unit_price_kop >= 0),
    external_id     TEXT    NOT NULL, -- Ozon posting_number, WB srid
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (marketplace, external_id) -- идемпотентность импорта
);

CREATE TABLE IF NOT EXISTS returns (
    id          INTEGER PRIMARY KEY,
    sale_id     INTEGER NOT NULL REFERENCES sales(id),
    date        TEXT    NOT NULL,
    qty         INTEGER NOT NULL CHECK (qty > 0),
    external_id TEXT    NOT NULL UNIQUE
);

-- Любые деньги, кроме выручки: комиссия, логистика, реклама, хранение, штрафы…
-- sale_id заполнен, если площадка относит расход к конкретной продаже.
CREATE TABLE IF NOT EXISTS financial_operations (
    id          INTEGER PRIMARY KEY,
    marketplace TEXT    NOT NULL REFERENCES marketplaces(code),
    product_id  INTEGER REFERENCES products(id),
    sale_id     INTEGER REFERENCES sales(id),
    date        TEXT    NOT NULL,
    type        TEXT    NOT NULL CHECK (type IN ('commission','logistics','advertising','storage','penalty','other')),
    amount_kop  INTEGER NOT NULL,     -- расход > 0
    external_id TEXT    NOT NULL,
    UNIQUE (marketplace, external_id)
);

-- Производные данные (пересчитываются, руками не редактируются) ---------------

-- Результат FIFO: какая продажа сколько штук списала из какой партии.
-- receipt_id IS NULL => товара не хватило (нехватка остатка, показатель неточен).
CREATE TABLE IF NOT EXISTS cogs_allocations (
    id            INTEGER PRIMARY KEY,
    sale_id       INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    receipt_id    INTEGER REFERENCES receipts(id),
    qty           INTEGER NOT NULL,
    unit_cost_kop INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_alloc_sale    ON cogs_allocations(sale_id);
CREATE INDEX IF NOT EXISTS ix_alloc_receipt ON cogs_allocations(receipt_id);

-- Интеграции --------------------------------------------------------------------

-- Сырые ответы API: аудит, повторная обработка без повторного запроса к площадке.
CREATE TABLE IF NOT EXISTS raw_imports (
    id           INTEGER PRIMARY KEY,
    source       TEXT NOT NULL,
    fetched_at   TEXT NOT NULL DEFAULT (datetime('now')),
    payload_hash TEXT NOT NULL,
    payload      TEXT NOT NULL,
    UNIQUE (source, payload_hash)
);

-- Продажа за вычетом возвратов.
CREATE VIEW IF NOT EXISTS sales_net AS
SELECT s.*,
       s.qty - COALESCE((SELECT SUM(r.qty) FROM returns r WHERE r.sale_id = s.id), 0) AS net_qty
FROM sales s;

-- Строки P&L: продажа (выручка, себестоимость FIFO) или финансовая операция (расход).
-- Из неё строятся все отчёты: по товарам, по площадкам, по дням.
CREATE VIEW IF NOT EXISTS pnl_lines AS
SELECT s.date, s.product_id, s.marketplace,
       s.net_qty                    AS qty,
       s.net_qty * s.unit_price_kop AS revenue,
       COALESCE((SELECT SUM(a.qty * a.unit_cost_kop) FROM cogs_allocations a WHERE a.sale_id = s.id), 0) AS cogs,
       COALESCE((SELECT SUM(a.qty) FROM cogs_allocations a WHERE a.sale_id = s.id AND a.receipt_id IS NULL), 0) AS shortage_qty,
       0 AS commission, 0 AS logistics, 0 AS advertising, 0 AS other_expenses
FROM sales_net s
UNION ALL
SELECT f.date, f.product_id, f.marketplace, 0, 0, 0, 0,
       CASE WHEN f.type = 'commission'  THEN f.amount_kop ELSE 0 END,
       CASE WHEN f.type = 'logistics'   THEN f.amount_kop ELSE 0 END,
       CASE WHEN f.type = 'advertising' THEN f.amount_kop ELSE 0 END,
       CASE WHEN f.type NOT IN ('commission','logistics','advertising') THEN f.amount_kop ELSE 0 END
FROM financial_operations f;

-- Служебные настройки (например, какой демо-набор загружен).
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE INDEX IF NOT EXISTS ix_sales_date    ON sales(date);
CREATE INDEX IF NOT EXISTS ix_receipts_prod ON receipts(product_id, date);
CREATE INDEX IF NOT EXISTS ix_finops_date   ON financial_operations(date);
CREATE INDEX IF NOT EXISTS ix_finops_sale   ON financial_operations(sale_id);
