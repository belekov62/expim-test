-- Динамика по дням: выручка, расходы и прибыль. Параметры: :date_from, :date_to.
SELECT l.date,
       SUM(l.revenue) AS revenue,
       SUM(l.cogs) AS cogs,
       SUM(l.commission + l.logistics + l.advertising + l.other_expenses) AS expenses,
       SUM(l.revenue - l.cogs - l.commission - l.logistics - l.advertising - l.other_expenses) AS profit
FROM pnl_lines l
WHERE l.date BETWEEN :date_from AND :date_to
GROUP BY l.date
ORDER BY l.date;
