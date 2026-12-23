from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, reports, service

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


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.ServiceError as e:
        raise HTTPException(e.status, e.message) from None


def create_app(db_file: Optional[str] = None) -> FastAPI:
    """HTTP-слой: только маршруты и валидация запросов, вся логика — в service/reports."""
    app = FastAPI(title="EXPIM — управленческая аналитика", version="0.1.0")
    conn = db.connect(db_file)
    service.ensure_seeded(conn)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/products")
    def products():
        return service.products(conn)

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
        return _call(service.add_receipt, conn, **{**body.model_dump(), "date": body.date.isoformat()})

    @app.post("/api/sales", status_code=201)
    def add_sale(body: SaleIn):
        return _call(service.add_sale, conn, **{**body.model_dump(), "date": body.date.isoformat()})

    @app.post("/api/import")
    def run_import():
        """Повторная загрузка из «API» площадок — проверка идемпотентности."""
        return service.reimport(conn)

    @app.post("/api/reset")
    def reset(dataset: Literal["task", "extended"] = "task"):
        """Загрузить заново набор данных: task — из задания, extended — расширенный демо-набор."""
        return _call(service.reset, conn, dataset)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
