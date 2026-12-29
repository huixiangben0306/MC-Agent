"""MCP 工具层测试：直接调用工具函数（验证通道转发正确，业务不在 MCP 层）。"""
from __future__ import annotations

import json

from mcp_server import server as mcp_server


def test_mcp_import_orders(tmp_path):
    db = str(tmp_path / "mcp.db")
    payload = json.dumps([{
        "order_id": "SO-1", "product_id": "P-1", "qty": 100,
        "due_date": "2026-12-25", "customer": "客户A"}])
    result = json.loads(mcp_server.import_orders(payload, db))
    assert result["imported"] == 1


def test_mcp_calculate_and_shortage(tmp_path):
    db = str(tmp_path / "mcp.db")
    mcp_server.import_orders(json.dumps([{
        "order_id": "SO-1", "product_id": "P-1", "qty": 100,
        "due_date": "2026-12-25"}]), db)
    mcp_server.import_bom(json.dumps([
        {"parent_id": "P-1", "child_id": "M-1", "qty_per": 2}]), db)
    mcp_server.import_inventory(json.dumps([
        {"material_id": "M-1", "on_hand": 50}]), db)
    mcp_server.import_materials(json.dumps([
        {"material_id": "M-1", "lead_time_days": 5, "moq": 100}]), db)

    result = json.loads(mcp_server.calculate_mrp("2026-12-20", db))
    assert result["order_count"] == 1
    m1 = next(d for d in result["details"] if d["material_id"] == "M-1")
    assert abs(m1["net_demand"] - 150.0) < 1e-6  # 毛需求 200 − 可用 50

    shortage = json.loads(mcp_server.get_shortage_list(db))
    assert len(shortage) == 1

    purchase = json.loads(mcp_server.get_purchase_suggestions(db))
    assert purchase[0]["material_id"] == "M-1"
    assert purchase[0]["planned_order_qty"] == 150.0  # max(150, MOQ 100)


def test_mcp_trace(tmp_path):
    db = str(tmp_path / "mcp.db")
    mcp_server.import_orders(json.dumps([{
        "order_id": "SO-1", "product_id": "P-1", "qty": 10,
        "due_date": "2026-12-25"}]), db)
    mcp_server.import_bom(json.dumps([
        {"parent_id": "P-1", "child_id": "M-1", "qty_per": 2}]), db)
    trace = json.loads(mcp_server.get_material_trace("M-1", db))
    assert trace["material_id"] == "M-1"
    assert len(trace["consumed_by_orders"]) == 1
    assert trace["direct_parents"][0]["parent_id"] == "P-1"


def test_mcp_stats(tmp_path):
    db = str(tmp_path / "mcp.db")
    stats = json.loads(mcp_server.get_stats(db))
    assert set(stats) == {"order_count", "material_count", "shortage_count", "purchase_count"}
