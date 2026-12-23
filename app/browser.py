"""Точка входа для демо-версии в браузере (Pyodide, без сервера).

Тот же код ядра (FIFO, SQL-отчёты, адаптеры площадок) работает внутри вкладки
браузера: фронтенд вместо fetch('/api/...') вызывает handle(). Используется
для статического хостинга (Netlify), где нельзя запустить Python-сервер.
"""
from __future__ import annotations

import json

from . import db, reports, service

_conn = None


def _db():
    global _conn
    if _conn is None:
        _conn = db.connect()
        service.ensure_seeded(_conn)
    return _conn


def _opt_int(v):
    return int(v) if v not in (None, "") else None


ROUTES = {
    ("GET", "/api/products"): lambda c, p, b: service.products(c),
    ("GET", "/api/dashboard"): lambda c, p, b: reports.dashboard(c, p.get("date_from"), p.get("date_to")),
    ("GET", "/api/operations"): lambda c, p, b: reports.operations(c, p.get("date_from"), p.get("date_to")),
    ("GET", "/api/drilldown"): lambda c, p, b: reports.drilldown(
        c, p.get("date_from"), p.get("date_to"), _opt_int(p.get("product_id")),
        p.get("marketplace") or None, _opt_int(p.get("sale_id"))),
    ("POST", "/api/receipts"): lambda c, p, b: service.add_receipt(c, **b),
    ("POST", "/api/sales"): lambda c, p, b: service.add_sale(c, **b),
    ("POST", "/api/import"): lambda c, p, b: service.reimport(c),
    ("POST", "/api/reset"): lambda c, p, b: service.reset(c, p.get("dataset") or "task"),
}


def handle(method: str, path: str, params_json: str = "{}", body_json: str | None = None) -> str:
    """Возвращает JSON-строку: {"ok": true, "data": ...} или {"ok": false, "status": ..., "error": ...}."""
    route = ROUTES.get((method.upper(), path))
    if route is None:
        return json.dumps({"ok": False, "status": 404, "error": f"Нет маршрута {method} {path}"})
    try:
        body = json.loads(body_json) if body_json else {}
        data = route(_db(), json.loads(params_json or "{}"), body)
        return json.dumps({"ok": True, "data": data}, ensure_ascii=False)
    except service.ServiceError as e:
        return json.dumps({"ok": False, "status": e.status, "error": e.message}, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        return json.dumps({"ok": False, "status": 422, "error": str(e)}, ensure_ascii=False)
