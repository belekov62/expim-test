import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(str(tmp_path / "test.db")))


def by_name(rows, key, value):
    return next(r for r in rows if r[key] == value)


def test_dashboard_matches_hand_calculation(client):
    d = client.get("/api/dashboard").json()
    k = d["kpi"]
    assert (k["revenue"], k["cogs"], k["expenses"], k["profit"]) == (6900, 4000, 1290, 1610)
    assert k["margin"] == 23.3
    assert (k["stock_value"], k["stock_qty"]) == (2800, 4)  # 1×1000 (А) + 3×600 (Б)

    a = by_name(d["by_product"], "product", "Товар А")
    b = by_name(d["by_product"], "product", "Товар Б")
    assert (a["revenue"], a["cogs"], a["expenses"], a["profit"]) == (4500, 2800, 850, 850)
    assert (b["revenue"], b["cogs"], b["expenses"], b["profit"]) == (2400, 1200, 440, 760)

    ozon = by_name(d["by_marketplace"], "marketplace", "ozon")
    wb = by_name(d["by_marketplace"], "marketplace", "wb")
    assert (ozon["revenue"], ozon["profit"]) == (5400, 1410)
    assert (wb["revenue"], wb["profit"]) == (1500, 200)
    assert d["warnings"] == []


def test_period_filter(client):
    k = client.get("/api/dashboard", params={"date_from": "2026-12-06", "date_to": "2026-12-07"}).json()["kpi"]
    assert (k["revenue"], k["cogs"], k["expenses"], k["profit"]) == (3900, 2200, 740, 960)


def test_empty_period_has_no_division_by_zero(client):
    k = client.get("/api/dashboard", params={"date_from": "2025-01-01", "date_to": "2025-01-31"}).json()["kpi"]
    assert (k["revenue"], k["profit"], k["margin"]) == (0, 0, None)


def test_new_sale_triggers_recalculation(client):
    r = client.post("/api/sales", json={"date": "2026-12-08", "product_id": 1, "marketplace": "wb",
                                        "qty": 1, "unit_price": 1600, "commission": 160})
    assert r.status_code == 201
    k = client.get("/api/dashboard").json()["kpi"]
    assert (k["revenue"], k["cogs"], k["expenses"]) == (8500, 5000, 1450)
    assert (k["stock_value"], k["stock_qty"]) == (1800, 3)


def test_backdated_receipt_recalculates_fifo(client):
    client.post("/api/receipts", json={"date": "2026-12-02", "product_id": 1, "qty": 1, "unit_cost": 500})
    first_sale = client.get("/api/drilldown", params={"product_id": 1, "marketplace": "ozon"}).json()["sales"][0]
    assert [(p["unit_cost"], p["qty"]) for p in first_sale["cogs_parts"]] == [(800, 1), (500, 1)]
    assert client.get("/api/dashboard").json()["kpi"]["cogs"] == 3500


def test_reimport_is_idempotent(client):
    before = client.get("/api/dashboard").json()["kpi"]
    client.post("/api/import")
    client.post("/api/import")
    assert client.get("/api/dashboard").json()["kpi"] == before
    ops = client.get("/api/operations").json()
    assert (len(ops["receipts"]), len(ops["sales"])) == (3, 3)


def test_oversell_is_flagged(client):
    client.post("/api/sales", json={"date": "2026-12-09", "product_id": 2, "marketplace": "ozon",
                                    "qty": 10, "unit_price": 1200})
    d = client.get("/api/dashboard").json()
    assert d["warnings"] and "7 шт" in d["warnings"][0]


def test_drilldown_sums_to_kpi(client):
    dd = client.get("/api/drilldown").json()["totals"]
    k = client.get("/api/dashboard").json()["kpi"]
    assert dd == {"revenue": k["revenue"], "cogs": k["cogs"], "expenses": k["expenses"], "profit": k["profit"]}
