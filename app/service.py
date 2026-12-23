"""Сервисный слой: операции, которые меняют данные.

Его вызывают и HTTP API (app/main.py), и браузерная демо-версия (app/browser.py),
поэтому правила (проверки, пересчёт FIFO) живут в одном месте.
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import date as _date

from . import db
from .fifo import recalculate
from .importers import MOCK_DIR, NormalizedSale, import_all, upsert_sale

MARKETPLACES = ("ozon", "wb")
DATASETS = {
    "task": MOCK_DIR,                   # тестовые данные из задания
    "extended": MOCK_DIR / "extended",  # ~3 месяца, 6 товаров (scripts/generate_demo_data.py)
}


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _iso_date(value: str) -> str:
    try:
        return _date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ServiceError(422, f"Неверная дата: {value}") from None


def _positive_int(value, name: str) -> int:
    if int(value) != float(value) or int(value) <= 0:
        raise ServiceError(422, f"{name}: нужно целое число больше нуля")
    return int(value)


def _money(value, name: str) -> int:
    if float(value) < 0:
        raise ServiceError(422, f"{name}: не может быть отрицательной")
    return db.rub_to_kop(value)


def _check_product(conn: sqlite3.Connection, product_id: int) -> None:
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone():
        raise ServiceError(404, "Товар не найден")


def ensure_seeded(conn: sqlite3.Connection) -> None:
    """Первый запуск: загружаем тестовые данные через «API» площадок."""
    if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        import_all(conn)


def products(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""SELECT p.id, p.sku, p.name,
                                  GROUP_CONCAT(l.marketplace || ':' || l.external_id, ', ') AS listings
                           FROM products p LEFT JOIN listings l ON l.product_id = p.id
                           GROUP BY p.id ORDER BY p.name""")
    return [dict(r) for r in rows]


def add_receipt(conn: sqlite3.Connection, *, date: str, product_id: int, qty: int, unit_cost: float) -> dict:
    _check_product(conn, product_id)
    values = (product_id, _iso_date(date), _positive_int(qty, "Количество"), _money(unit_cost, "Цена закупки"))
    with conn:
        cur = conn.execute(
            "INSERT INTO receipts(product_id, date, qty, unit_cost_kop, source, external_id) "
            "VALUES (?,?,?,?, 'manual', ?)", (*values, str(uuid.uuid4())))
    return {"id": cur.lastrowid, "shortages": recalculate(conn)}


def add_sale(conn: sqlite3.Connection, *, date: str, product_id: int, marketplace: str, qty: int,
             unit_price: float, commission: float = 0, logistics: float = 0, advertising: float = 0) -> dict:
    if marketplace not in MARKETPLACES:
        raise ServiceError(422, f"Неизвестная площадка: {marketplace}")
    _check_product(conn, product_id)
    listing = conn.execute("SELECT external_id FROM listings WHERE product_id = ? AND marketplace = ?",
                           (product_id, marketplace)).fetchone()
    if listing is None:
        raise ServiceError(422, "Товар не привязан к этой площадке")
    sale = NormalizedSale(
        marketplace=marketplace, external_id=f"manual-{uuid.uuid4()}", listing_id=listing[0],
        date=_iso_date(date), qty=_positive_int(qty, "Количество"), unit_price_kop=_money(unit_price, "Цена"),
        expenses={"commission": _money(commission, "Комиссия"), "logistics": _money(logistics, "Логистика"),
                  "advertising": _money(advertising, "Реклама")})
    with conn:
        sale_id = upsert_sale(conn, sale)
    return {"id": sale_id, "shortages": recalculate(conn)}


def reimport(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT value FROM meta WHERE key = 'dataset'").fetchone()
    return import_all(conn, DATASETS[row[0] if row else "task"])


def reset(conn: sqlite3.Connection, dataset: str = "task") -> dict:
    """Очищает операции и загружает выбранный набор данных через адаптеры площадок."""
    if dataset not in DATASETS:
        raise ServiceError(422, f"Неизвестный набор данных: {dataset}")
    db.reset(conn)
    stats = import_all(conn, DATASETS[dataset])
    with conn:
        conn.execute("INSERT INTO meta(key, value) VALUES ('dataset', ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (dataset,))
    return stats
