"""Отчёты для дашборда. Все суммы на выходе — в рублях."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

SQL_DIR = Path(__file__).with_name("sql")
PNL_SQL = (SQL_DIR / "pnl.sql").read_text(encoding="utf-8")
STOCK_SQL = (SQL_DIR / "stock.sql").read_text(encoding="utf-8")
DAILY_SQL = (SQL_DIR / "daily.sql").read_text(encoding="utf-8")

MIN_DATE, MAX_DATE = "0001-01-01", "9999-12-31"
MONEY = ("revenue", "cogs", "commission", "logistics", "advertising", "other_expenses", "expenses", "profit")


def rub(kop: int | None) -> float:
    return round((kop or 0) / 100, 2)


def margin(profit: float, revenue: float) -> float | None:
    return round(profit / revenue * 100, 1) if revenue else None


def _period(date_from: str | None, date_to: str | None) -> dict:
    return {"date_from": date_from or MIN_DATE, "date_to": date_to or MAX_DATE}


def _sum_rows(rows: list[dict], key: str | None) -> list[dict]:
    groups: dict = defaultdict(lambda: {k: 0 for k in MONEY + ("qty", "shortage_qty")})
    for r in rows:
        g = groups[r[key] if key else "total"]
        for k in MONEY + ("qty", "shortage_qty"):
            g[k] += r[k] or 0
        if key == "product_id":
            g.update(product_id=r["product_id"], product=r["product"])
        if key == "marketplace":
            g.update(marketplace=r["marketplace"], marketplace_name=r["marketplace_name"])
    out = []
    for g in groups.values():
        item = {k: (rub(v) if k in MONEY else v) for k, v in g.items()}
        item["margin"] = margin(item["profit"], item["revenue"])
        out.append(item)
    return sorted(out, key=lambda x: -x["profit"])


def stock(conn: sqlite3.Connection, as_of: str | None) -> list[dict]:
    batches = [dict(r) for r in conn.execute(STOCK_SQL, {"as_of": as_of or MAX_DATE})]
    by_product: dict = {}
    for b in batches:
        if b["left_qty"] <= 0:
            continue
        p = by_product.setdefault(b["product_id"], {"product_id": b["product_id"], "product": b["product"],
                                                    "qty": 0, "value": 0.0, "batches": []})
        value = rub(b["left_qty"] * b["unit_cost_kop"])
        p["qty"] += b["left_qty"]
        p["value"] = round(p["value"] + value, 2)
        p["batches"].append({"receipt_id": b["receipt_id"], "date": b["date"], "qty": b["left_qty"],
                             "unit_cost": rub(b["unit_cost_kop"]), "value": value})
    return sorted(by_product.values(), key=lambda x: -x["value"])


def _totals(conn: sqlite3.Connection, date_from: str | None, date_to: str | None) -> tuple[list[dict], dict]:
    rows = [dict(r) for r in conn.execute(PNL_SQL, _period(date_from, date_to))]
    total = _sum_rows(rows, None)
    return rows, (total[0] if total else {**{k: 0 for k in MONEY + ("qty", "shortage_qty")}, "margin": None})


def previous_period(date_from: str | None, date_to: str | None) -> tuple[str, str] | None:
    """Предыдущий период той же длины: 01.12–24.12 → 07.11–30.11."""
    if not (date_from and date_to):
        return None
    start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
    days = (end - start).days + 1
    return (start - timedelta(days=days)).isoformat(), (start - timedelta(days=1)).isoformat()


def daily(conn: sqlite3.Connection, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
    return [{"date": r["date"], **{k: rub(r[k]) for k in ("revenue", "cogs", "expenses", "profit")}}
            for r in conn.execute(DAILY_SQL, _period(date_from, date_to))]


def dashboard(conn: sqlite3.Connection, date_from: str | None = None, date_to: str | None = None) -> dict:
    rows, total = _totals(conn, date_from, date_to)
    prev = previous_period(date_from, date_to)
    kpi_prev = None
    if prev:
        _, p = _totals(conn, *prev)
        kpi_prev = {"from": prev[0], "to": prev[1],
                    **{k: p[k] for k in ("revenue", "cogs", "expenses", "profit", "margin", "qty")}}
    stock_rows = stock(conn, date_to)
    warnings = []
    if total["shortage_qty"]:
        warnings.append(f"Не хватает остатков на {total['shortage_qty']} шт.: продано больше, чем поступило. "
                        f"Себестоимость этих единиц не определена, прибыль завышена.")
    meta = conn.execute("SELECT value FROM meta WHERE key = 'dataset'").fetchone()
    return {
        "period": {"from": date_from, "to": date_to},
        "dataset": meta[0] if meta else "task",
        "kpi_prev": kpi_prev,
        "daily": daily(conn, date_from, date_to),
        "kpi": {
            **{k: total[k] for k in ("revenue", "cogs", "expenses", "profit", "margin", "qty")},
            "stock_value": round(sum(p["value"] for p in stock_rows), 2),
            "stock_qty": sum(p["qty"] for p in stock_rows),
        },
        "expense_structure": {k: total[k] for k in ("cogs", "commission", "logistics", "advertising", "other_expenses")},
        "by_product": _sum_rows(rows, "product_id"),
        "by_marketplace": _sum_rows(rows, "marketplace"),
        "by_product_marketplace": [
            {**{k: (rub(r[k]) if k in MONEY else r[k]) for k in r}, "margin": margin(rub(r["profit"]), rub(r["revenue"]))}
            for r in rows],
        "stock": stock_rows,
        "warnings": warnings,
    }


def drilldown(conn: sqlite3.Connection, date_from: str | None = None, date_to: str | None = None,
              product_id: int | None = None, marketplace: str | None = None,
              sale_id: int | None = None) -> dict:
    """Из каких операций сложились показатели: продажи → партии FIFO → расходы."""
    params = {**_period(date_from, date_to), "product_id": product_id, "marketplace": marketplace,
              "sale_id": sale_id}
    flt = "AND (:product_id IS NULL OR {t}.product_id = :product_id) AND (:marketplace IS NULL OR {t}.marketplace = :marketplace)" \
          " AND (:sale_id IS NULL OR {t}.{sid} = :sale_id)"
    sales = [dict(r) for r in conn.execute(
        f"""SELECT s.id, s.date, s.marketplace, s.external_id, p.name AS product, s.net_qty AS qty, s.unit_price_kop
            FROM sales_net s JOIN products p ON p.id = s.product_id
            WHERE s.date BETWEEN :date_from AND :date_to {flt.format(t='s', sid='id')} ORDER BY s.date, s.id""", params)]
    lines = []
    for s in sales:
        allocs = [dict(a) for a in conn.execute(
            """SELECT a.receipt_id, r.date AS receipt_date, a.qty, a.unit_cost_kop
               FROM cogs_allocations a LEFT JOIN receipts r ON r.id = a.receipt_id
               WHERE a.sale_id = ? ORDER BY a.id""", (s["id"],))]
        lines.append({
            "sale_id": s["id"], "date": s["date"], "marketplace": s["marketplace"], "external_id": s["external_id"],
            "product": s["product"], "qty": s["qty"], "unit_price": rub(s["unit_price_kop"]),
            "revenue": rub(s["qty"] * s["unit_price_kop"]),
            "cogs_parts": [{"receipt_id": a["receipt_id"], "receipt_date": a["receipt_date"], "qty": a["qty"],
                            "unit_cost": rub(a["unit_cost_kop"]), "amount": rub(a["qty"] * a["unit_cost_kop"]),
                            "shortage": a["receipt_id"] is None} for a in allocs],
            "cogs": rub(sum(a["qty"] * a["unit_cost_kop"] for a in allocs)),
        })
    expenses = [dict(r) for r in conn.execute(
        f"""SELECT f.id, f.date, f.marketplace, f.type, f.amount_kop, f.sale_id, f.external_id, p.name AS product
            FROM financial_operations f LEFT JOIN products p ON p.id = f.product_id
            WHERE f.date BETWEEN :date_from AND :date_to {flt.format(t='f', sid='sale_id')} ORDER BY f.date, f.id""", params)]
    for e in expenses:
        e["amount"] = rub(e.pop("amount_kop"))
    for line in lines:
        line["expenses"] = [e for e in expenses if e["sale_id"] == line["sale_id"]]
        line["expenses_total"] = round(sum(e["amount"] for e in line["expenses"]), 2)
        line["profit"] = round(line["revenue"] - line["cogs"] - line["expenses_total"], 2)
    unlinked = [e for e in expenses if e["sale_id"] not in {l["sale_id"] for l in lines}]
    revenue = round(sum(l["revenue"] for l in lines), 2)
    cogs = round(sum(l["cogs"] for l in lines), 2)
    exp_total = round(sum(e["amount"] for e in expenses), 2)
    return {"sales": lines, "unlinked_expenses": unlinked,
            "totals": {"revenue": revenue, "cogs": cogs, "expenses": exp_total,
                       "profit": round(revenue - cogs - exp_total, 2)}}


def operations(conn: sqlite3.Connection, date_from: str | None = None, date_to: str | None = None) -> dict:
    params = _period(date_from, date_to)
    receipts = [{**dict(r), "unit_cost": rub(r["unit_cost_kop"]), "total": rub(r["qty"] * r["unit_cost_kop"])}
                for r in conn.execute(
        """SELECT r.id, r.date, p.name AS product, r.qty, r.unit_cost_kop, r.source, r.external_id
           FROM receipts r JOIN products p ON p.id = r.product_id
           WHERE r.date BETWEEN :date_from AND :date_to ORDER BY r.date DESC, r.id DESC""", params)]
    sales = [{**dict(r), "unit_price": rub(r["unit_price_kop"]), "revenue": rub(r["net_qty"] * r["unit_price_kop"])}
             for r in conn.execute(
        """SELECT s.id, s.date, s.marketplace, p.name AS product, s.qty, s.net_qty, s.unit_price_kop, s.external_id
           FROM sales_net s JOIN products p ON p.id = s.product_id
           WHERE s.date BETWEEN :date_from AND :date_to ORDER BY s.date DESC, s.id DESC""", params)]
    for row in receipts + sales:
        row.pop("unit_cost_kop", None)
        row.pop("unit_price_kop", None)
    return {"receipts": receipts, "sales": sales}
