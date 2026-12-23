"""MCP-сервер: доступ ИИ-агентов (Claude Desktop, Claude Code, Cursor и др.) к системе.

Агент работает через тот же сервисный слой, что и веб-интерфейс: те же проверки,
тот же пересчёт FIFO, та же база (EXPIM_DB). Поэтому агент не может «нарисовать»
цифры мимо учёта, а всё, что он добавил, сразу видно в дашборде.

Запуск (stdio):  python -m app.mcp_server
"""
from __future__ import annotations

import sqlite3
from typing import Callable, Literal, Optional

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import db, reports, service

INSTRUCTIONS = """Система управленческой аналитики компании, продающей товары на Ozon и Wildberries.
Суммы — в рублях. Себестоимость считается по FIFO (партии поступлений).
Чтобы ответить, «сколько заработали», используй get_dashboard; чтобы объяснить цифру —
explain_metric (покажет продажи, партии FIFO и расходы, из которых она сложилась).
Даты — в формате YYYY-MM-DD. Ссылайся на конкретные операции (номер продажи, дата партии)."""

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)


def build_server(get_conn: Callable[[], sqlite3.Connection]) -> MCPServer:
    mcp = MCPServer(name="expim-analytics", title="EXPIM — управленческая аналитика",
                    instructions=INSTRUCTIONS, version="0.1.0")

    def product_id(conn: sqlite3.Connection, product: str) -> int:
        """Товар можно указать названием, артикулом (sku) или id."""
        row = conn.execute("SELECT id FROM products WHERE lower(name) = lower(?) OR lower(sku) = lower(?) "
                           "OR CAST(id AS TEXT) = ?", (product, product, str(product))).fetchone()
        if row is None:
            names = ", ".join(p["name"] for p in service.products(conn))
            raise ToolError(f"Товар «{product}» не найден. Есть: {names}")
        return row[0]

    def guarded(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except service.ServiceError as e:
            raise ToolError(e.message) from None  # ожидаемая ошибка: текст уходит агенту

    @mcp.tool(annotations=READ)
    def get_dashboard(date_from: Optional[str] = None, date_to: Optional[str] = None) -> dict:
        """Ключевые показатели за период: выручка, себестоимость, расходы, прибыль, маржа, остатки;
        разбивка по товарам и маркетплейсам; предупреждения о проблемах в данных."""
        d = reports.dashboard(get_conn(), date_from, date_to)
        return {k: d[k] for k in ("period", "kpi", "kpi_prev", "by_product", "by_marketplace",
                                  "expense_structure", "warnings") if k in d}

    @mcp.tool(annotations=READ)
    def explain_metric(product: Optional[str] = None, marketplace: Optional[Literal["ozon", "wb"]] = None,
                       date_from: Optional[str] = None, date_to: Optional[str] = None) -> dict:
        """Из каких операций сложились выручка, себестоимость, расходы и прибыль:
        каждая продажа → списанные партии FIFO → расходы площадки. Фильтры необязательны."""
        conn = get_conn()
        pid = product_id(conn, product) if product else None
        return reports.drilldown(conn, date_from, date_to, pid, marketplace)

    @mcp.tool(annotations=READ)
    def list_products() -> list[dict]:
        """Товары и их идентификаторы на маркетплейсах."""
        return service.products(get_conn())

    @mcp.tool(annotations=READ)
    def get_stock(as_of: Optional[str] = None) -> list[dict]:
        """Остатки по товарам и партиям (FIFO) на дату и их стоимость по цене закупки."""
        return reports.stock(get_conn(), as_of)

    @mcp.tool(annotations=WRITE)
    def add_receipt(date: str, product: str, qty: int, unit_cost: float) -> dict:
        """Добавить поступление (партию) товара. Себестоимость всех продаж пересчитается по FIFO."""
        conn = get_conn()
        return guarded(service.add_receipt, conn, date=date, product_id=product_id(conn, product),
                       qty=qty, unit_cost=unit_cost)

    @mcp.tool(annotations=WRITE)
    def add_sale(date: str, product: str, marketplace: Literal["ozon", "wb"], qty: int, unit_price: float,
                 commission: float = 0, logistics: float = 0, advertising: float = 0) -> dict:
        """Добавить продажу с расходами площадки. Показатели пересчитаются автоматически."""
        conn = get_conn()
        return guarded(service.add_sale, conn, date=date, product_id=product_id(conn, product),
                       marketplace=marketplace, qty=qty, unit_price=unit_price,
                       commission=commission, logistics=logistics, advertising=advertising)

    return mcp


_conn: Optional[sqlite3.Connection] = None


def _default_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = db.connect()
        service.ensure_seeded(_conn)
    return _conn


server = build_server(_default_conn)

if __name__ == "__main__":
    server.run("stdio")
