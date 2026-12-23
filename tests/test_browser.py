"""Демо-версия для браузера (Pyodide) вызывает app.browser.handle — проверяем её на обычном Python."""
import json

import pytest

from app import browser


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("EXPIM_DB", str(tmp_path / "browser.db"))
    monkeypatch.setattr(browser, "_conn", None)


def call(method, path, params=None, body=None):
    return json.loads(browser.handle(method, path, json.dumps(params or {}), json.dumps(body) if body else None))


def test_browser_entry_gives_same_numbers_as_api():
    k = call("GET", "/api/dashboard")["data"]["kpi"]
    assert (k["revenue"], k["cogs"], k["expenses"], k["profit"], k["stock_value"]) == (6900, 4000, 1290, 1610, 2800)


def test_browser_entry_adds_sale_and_validates():
    ok = call("POST", "/api/sales", body={"date": "2026-12-08", "product_id": 1, "marketplace": "wb",
                                         "qty": 1, "unit_price": 1600})
    assert ok["ok"] and call("GET", "/api/dashboard")["data"]["kpi"]["revenue"] == 8500
    bad = call("POST", "/api/receipts", body={"date": "2026-12-08", "product_id": 1, "qty": 0, "unit_cost": 1})
    assert (bad["ok"], bad["status"]) == (False, 422)
