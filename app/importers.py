"""Интеграции с маркетплейсами.

Каждая площадка — отдельный адаптер: он знает формат своего API и превращает
ответ в единые нормализованные записи (NormalizedSale + расходы). Ядро системы
про форматы Ozon/WB ничего не знает. Новая площадка (Яндекс Маркет и т.п.) =
новый адаптер, без изменений в таблицах и отчётах.

Сейчас адаптеры читают JSON из mock_api/ (имитация ответа API). В рабочей версии
`fetch()` будет ходить в API с токеном, а `parse()` останется тем же.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .db import ROOT, rub_to_kop
from .fifo import recalculate

MOCK_DIR = ROOT / "mock_api"


@dataclass
class NormalizedSale:
    marketplace: str
    external_id: str
    listing_id: str  # идентификатор товара на площадке
    date: str
    qty: int
    unit_price_kop: int
    expenses: dict[str, int] = field(default_factory=dict)  # type -> копейки


class OzonAdapter:
    code = "ozon"
    source_file = "ozon_postings.json"

    def parse(self, payload: dict) -> list[NormalizedSale]:
        out = []
        for p in payload["result"]:
            fin = p.get("financial_data", {})
            for i, item in enumerate(p["products"]):
                out.append(NormalizedSale(
                    marketplace=self.code,
                    external_id=p["posting_number"] if i == 0 else f'{p["posting_number"]}#{i}',
                    listing_id=item["offer_id"],
                    date=p["in_process_at"][:10],
                    qty=int(item["quantity"]),
                    unit_price_kop=rub_to_kop(item["price"]),
                    expenses={
                        "commission": rub_to_kop(fin.get("commission_amount", 0)),
                        "logistics": rub_to_kop(fin.get("logistics", 0)),
                        "advertising": rub_to_kop(fin.get("advertising", 0)),
                    } if i == 0 else {},
                ))
        return out


class WbAdapter:
    code = "wb"
    source_file = "wb_sales.json"

    def parse(self, payload: dict) -> list[NormalizedSale]:
        return [NormalizedSale(
            marketplace=self.code,
            external_id=row["srid"],
            listing_id=str(row["nm_id"]),
            date=row["sale_dt"][:10],
            qty=int(row["quantity"]),
            unit_price_kop=rub_to_kop(row["retail_price_withdisc_rub"]),
            expenses={
                "commission": rub_to_kop(row.get("ppvz_sales_commission", 0)),
                "logistics": rub_to_kop(row.get("delivery_rub", 0)),
                "advertising": rub_to_kop(row.get("advert_rub", 0)),
            },
        ) for row in payload["data"]]


ADAPTERS = [OzonAdapter(), WbAdapter()]


def _load(name: str, mock_dir: Path) -> dict:
    return json.loads((mock_dir / name).read_text(encoding="utf-8"))


def _store_raw(conn: sqlite3.Connection, source: str, payload: dict) -> None:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(text.encode()).hexdigest()
    conn.execute("INSERT OR IGNORE INTO raw_imports(source, payload_hash, payload) VALUES (?,?,?)",
                 (source, digest, text))


def import_catalog(conn: sqlite3.Connection, payload: dict) -> None:
    for p in payload["products"]:
        conn.execute("INSERT INTO products(sku, name) VALUES (?, ?) "
                     "ON CONFLICT(sku) DO UPDATE SET name = excluded.name", (p["sku"], p["name"]))
        pid = conn.execute("SELECT id FROM products WHERE sku = ?", (p["sku"],)).fetchone()[0]
        for mp, ext in p["listings"].items():
            conn.execute("INSERT INTO listings(product_id, marketplace, external_id) VALUES (?,?,?) "
                         "ON CONFLICT(marketplace, external_id) DO UPDATE SET product_id = excluded.product_id",
                         (pid, mp, str(ext)))


def import_purchases(conn: sqlite3.Connection, payload: dict) -> None:
    for d in payload["documents"]:
        pid = conn.execute("SELECT id FROM products WHERE sku = ?", (d["sku"],)).fetchone()[0]
        conn.execute(
            "INSERT INTO receipts(product_id, date, qty, unit_cost_kop, source, external_id) "
            "VALUES (?,?,?,?, 'purchases', ?) "
            "ON CONFLICT(source, external_id) DO UPDATE SET product_id=excluded.product_id, "
            "date=excluded.date, qty=excluded.qty, unit_cost_kop=excluded.unit_cost_kop",
            (pid, d["date"], d["qty"], rub_to_kop(d["unit_cost"]), d["doc_number"]))


def upsert_sale(conn: sqlite3.Connection, s: NormalizedSale) -> int:
    """Идемпотентная запись продажи: повторная загрузка той же операции обновляет её,
    а не создаёт дубль. Так же обрабатываются исправления задним числом."""
    row = conn.execute("SELECT product_id FROM listings WHERE marketplace = ? AND external_id = ?",
                       (s.marketplace, s.listing_id)).fetchone()
    if row is None:
        raise ValueError(f"Неизвестный товар {s.marketplace}:{s.listing_id} — нужна привязка в listings")
    conn.execute(
        "INSERT INTO sales(product_id, marketplace, date, qty, unit_price_kop, external_id) "
        "VALUES (?,?,?,?,?,?) ON CONFLICT(marketplace, external_id) DO UPDATE SET "
        "product_id=excluded.product_id, date=excluded.date, qty=excluded.qty, "
        "unit_price_kop=excluded.unit_price_kop, updated_at=datetime('now')",
        (row[0], s.marketplace, s.date, s.qty, s.unit_price_kop, s.external_id))
    sale_id = conn.execute("SELECT id FROM sales WHERE marketplace = ? AND external_id = ?",
                           (s.marketplace, s.external_id)).fetchone()[0]
    for kind, amount in s.expenses.items():
        if not amount:
            continue
        conn.execute(
            "INSERT INTO financial_operations(marketplace, product_id, sale_id, date, type, amount_kop, external_id) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(marketplace, external_id) DO UPDATE SET "
            "product_id=excluded.product_id, sale_id=excluded.sale_id, date=excluded.date, amount_kop=excluded.amount_kop",
            (s.marketplace, row[0], sale_id, s.date, kind, amount, f"{s.external_id}:{kind}"))
    return sale_id


def import_all(conn: sqlite3.Connection, mock_dir: Path = MOCK_DIR) -> dict:
    """Полный цикл: справочник → поступления → площадки → пересчёт FIFO."""
    stats = {}
    with conn:
        catalog = _load("catalog.json", mock_dir)
        _store_raw(conn, "catalog", catalog)
        import_catalog(conn, catalog)
        purchases = _load("purchases.json", mock_dir)
        _store_raw(conn, "purchases", purchases)
        import_purchases(conn, purchases)
        for adapter in ADAPTERS:
            payload = _load(adapter.source_file, mock_dir)
            _store_raw(conn, adapter.code, payload)
            rows = adapter.parse(payload)
            for s in rows:
                upsert_sale(conn, s)
            stats[adapter.code] = len(rows)
    stats["shortages"] = recalculate(conn)
    return stats
