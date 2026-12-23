"""MCP-сервер проверяем настоящим MCP-клиентом (в процессе, без сети)."""
import json

import pytest

pytest.importorskip("mcp")
from mcp import Client  # noqa: E402

from app import db, service  # noqa: E402
from app.mcp_server import build_server  # noqa: E402


@pytest.fixture
def server(tmp_path):
    conn = db.connect(tmp_path / "mcp.db")
    service.ensure_seeded(conn)
    return build_server(lambda: conn)


def payload(result):
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_agent_reads_dashboard_and_explains_profit(server):
    async with Client(server) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert {"get_dashboard", "explain_metric", "add_sale", "add_receipt"} <= names

        kpi = payload(await client.call_tool("get_dashboard", {}))["kpi"]
        assert (kpi["revenue"], kpi["profit"]) == (6900, 1610)

        dd = payload(await client.call_tool("explain_metric", {"product": "Товар А", "marketplace": "ozon"}))
        assert [p["unit_cost"] for p in dd["sales"][0]["cogs_parts"]] == [800, 1000]


@pytest.mark.anyio
async def test_agent_writes_go_through_business_rules(server):
    async with Client(server) as client:
        ok = await client.call_tool("add_sale", {"date": "2026-12-08", "product": "A", "marketplace": "wb",
                                                 "qty": 1, "unit_price": 1600})
        assert payload(ok)["shortages"] == []
        bad = await client.call_tool("add_receipt", {"date": "2026-12-08", "product": "Товар Х",
                                                     "qty": 1, "unit_cost": 100})
        assert bad.is_error and "не найден" in bad.content[0].text
