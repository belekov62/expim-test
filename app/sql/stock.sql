-- Остатки по партиям на дату :as_of (FIFO): поступило − списано продажами до этой даты.
SELECT r.id AS receipt_id,
       r.product_id,
       p.name AS product,
       r.date,
       r.qty AS received_qty,
       r.unit_cost_kop,
       r.qty - COALESCE((SELECT SUM(a.qty) FROM cogs_allocations a
                         JOIN sales s ON s.id = a.sale_id
                         WHERE a.receipt_id = r.id AND s.date <= :as_of), 0) AS left_qty
FROM receipts r
JOIN products p ON p.id = r.product_id
WHERE r.date <= :as_of
ORDER BY p.name, r.date, r.id;
