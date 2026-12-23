-- P&L по товарам и маркетплейсам за период.
-- Основной отчётный запрос: из него собираются KPI, таблица товаров, таблица площадок.
-- Выручка и себестоимость — по дате продажи; расходы — по дате финансовой операции.
-- Параметры: :date_from, :date_to (ISO-даты, включительно).
WITH lines AS (
    SELECT s.product_id,
           s.marketplace,
           s.net_qty                                  AS qty,
           s.net_qty * s.unit_price_kop               AS revenue,
           COALESCE((SELECT SUM(a.qty * a.unit_cost_kop)
                     FROM cogs_allocations a WHERE a.sale_id = s.id), 0) AS cogs,
           COALESCE((SELECT SUM(a.qty)
                     FROM cogs_allocations a WHERE a.sale_id = s.id AND a.receipt_id IS NULL), 0) AS shortage_qty,
           0 AS commission, 0 AS logistics, 0 AS advertising, 0 AS other_expenses
    FROM sales_net s
    WHERE s.date BETWEEN :date_from AND :date_to

    UNION ALL

    SELECT f.product_id,
           f.marketplace,
           0, 0, 0, 0,
           CASE WHEN f.type = 'commission'  THEN f.amount_kop ELSE 0 END,
           CASE WHEN f.type = 'logistics'   THEN f.amount_kop ELSE 0 END,
           CASE WHEN f.type = 'advertising' THEN f.amount_kop ELSE 0 END,
           CASE WHEN f.type NOT IN ('commission','logistics','advertising') THEN f.amount_kop ELSE 0 END
    FROM financial_operations f
    WHERE f.date BETWEEN :date_from AND :date_to
)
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
FROM lines l
JOIN products p     ON p.id = l.product_id
JOIN marketplaces m ON m.code = l.marketplace
GROUP BY p.id, m.code
ORDER BY profit DESC;
