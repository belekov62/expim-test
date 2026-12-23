-- P&L по товарам и маркетплейсам за период.
-- Основной отчётный запрос: из него собираются KPI, таблица товаров, таблица площадок.
-- pnl_lines (см. schema.sql) — строки «продажа» (выручка, себестоимость FIFO) и «расход площадки».
-- Выручка и себестоимость — по дате продажи; расходы — по дате финансовой операции.
-- Параметры: :date_from, :date_to (ISO-даты, включительно).
SELECT p.id   AS product_id,
       p.name AS product,
       m.code AS marketplace,
       m.name AS marketplace_name,
       SUM(l.qty)            AS qty,
       SUM(l.revenue)        AS revenue,
       SUM(l.cogs)           AS cogs,
       SUM(l.commission)     AS commission,
       SUM(l.logistics)      AS logistics,
       SUM(l.advertising)    AS advertising,
       SUM(l.other_expenses) AS other_expenses,
       SUM(l.commission + l.logistics + l.advertising + l.other_expenses) AS expenses,
       SUM(l.revenue - l.cogs - l.commission - l.logistics - l.advertising - l.other_expenses) AS profit,
       SUM(l.shortage_qty)   AS shortage_qty
FROM pnl_lines l
JOIN products p     ON p.id = l.product_id
JOIN marketplaces m ON m.code = l.marketplace
WHERE l.date BETWEEN :date_from AND :date_to
GROUP BY p.id, m.code
ORDER BY profit DESC;
