from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, reports
from .fifo import recalculate
from .importers import NormalizedSale, import_all, upsert_sale

STATIC = Path(__file__).with_name("static")


class ReceiptIn(BaseModel):
    date: date
    product_id: int
    qty: int = Field(gt=0)
    unit_cost: float = Field(ge=0)

class SaleIn(BaseModel):
    date: date
    product_id: int
    marketplace: Literal["ozon", "wb"]
    qty: int = Field(gt=0)
    unit_price: float = Field(ge=0)
    commission: float = Field(0, ge=0)
    logistics: float = Field(0, ge=0)
    advertising: float = Field(0, ge=0)


def create_app(db_file: Optional[str] = None) -> FastAPI:
    app = FastAPI(title="EXPIM — управленческая аналитика", version="0.1.0")
    conn = db.connect(db_file)
    if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        import_all(conn)  # первый запуск: загружаем тестовые данные через «API» площадок

    def _check_product(product_id: int) -> None:
        if not conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone():
            raise HTTPException(404, "Товар не найден")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/products")
    def products():
        rows = conn.execute("""SELECT p.id, p.sku, p.name,
                                      GROUP_CONCAT(l.marketplace || ':' || l.external_id, ', ') AS listings
                               FROM products p LEFT JOIN listings l ON l.product_id = p.id
                               GROUP BY p.id ORDER BY p.name""")
        return [dict(r) for r in rows]

    @app.get("/api/dashboard")
    def dashboard(date_from: Optional[str] = None, date_to: Optional[str] = None):
        return reports.dashboard(conn, date_from, date_to)

    @app.get("/api/drilldown")
    def drilldown(date_from: Optional[str] = None, date_to: Optional[str] = None,
                  product_id: Optional[int] = None, marketplace: Optional[str] = None,
                  sale_id: Optional[int] = None):
        return reports.drilldown(conn, date_from, date_to, product_id, marketplace, sale_id)

    @app.get("/api/operations")
    def operations(date_from: Optional[str] = None, date_to: Optional[str] = None):
        return reports.operations(conn, date_from, date_to)

    @app.post("/api/receipts", status_code=201)
    def add_receipt(body: ReceiptIn):
        _check_product(body.product_id)
        with conn:
            cur = conn.execute(
                "INSERT INTO receipts(product_id, date, qty, unit_cost_kop, source, external_id) "
                "VALUES (?,?,?,?, 'manual', ?)",
                (body.product_id, body.date.isoformat(), body.qty, db.rub_to_kop(body.unit_cost), str(uuid.uuid4())))
        shortages = recalculate(conn)
        return {"id": cur.lastrowid, "shortages": shortages}

    @app.post("/api/sales", status_code=201)
    def add_sale(body: SaleIn):
        _check_product(body.product_id)
        listing = conn.execute("SELECT external_id FROM listings WHERE product_id = ? AND marketplace = ?",
                               (body.product_id, body.marketplace)).fetchone()
        if listing is None:
            raise HTTPException(422, "Товар не привязан к этой площадке")
        sale = NormalizedSale(
            marketplace=body.marketplace, external_id=f"manual-{uuid.uuid4()}", listing_id=listing[0],
            date=body.date.isoformat(), qty=body.qty, unit_price_kop=db.rub_to_kop(body.unit_price),
            expenses={"commission": db.rub_to_kop(body.commission), "logistics": db.rub_to_kop(body.logistics),
                      "advertising": db.rub_to_kop(body.advertising)})
        with conn:
            sale_id = upsert_sale(conn, sale)
        shortages = recalculate(conn)
        return {"id": sale_id, "shortages": shortages}

    @app.post("/api/import")
    def run_import():
        """Повторная загрузка из «API» площадок — проверка идемпотентности."""
        return import_all(conn)

    @app.post("/api/reset")
    def reset():
        db.reset(conn)
        return import_all(conn)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
