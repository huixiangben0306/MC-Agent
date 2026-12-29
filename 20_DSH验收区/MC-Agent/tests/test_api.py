"""FastAPI 标准接口测试（TestClient，不占端口）。"""
from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from api.server import app

client = TestClient(app)


def _seed(db_path):
    from api import service
    from core.models import BOMLine, Inventory, Material, Order
    service.import_orders(
        [Order("SO-1", "P-1", 100, date(2026, 12, 25), "客户A")], db_path)
    service.import_bom([BOMLine("P-1", "M-1", 2, 0.05)], db_path)
    service.import_inventory([Inventory("M-1", 50, 20, 10, "件")], db_path)
    service.import_materials([Material("M-1", "壳体", 5, moq=100)], db_path)


def test_import_endpoints(tmp_path):
    db = str(tmp_path / "api.db")
    r = client.post("/import/orders", json=[{
        "order_id": "SO-1", "product_id": "P-1", "qty": 100,
        "due_date": "2026-12-25", "customer": "客户A"}], params={"db_path": db})
    assert r.status_code == 200 and r.json()["imported"] == 1

    r = client.post("/import/bom", json=[
        {"parent_id": "P-1", "child_id": "M-1", "qty_per": 2, "scrap_rate": 0.05}],
        params={"db_path": db})
    assert r.status_code == 200

    r = client.post("/import/inventory", json=[
        {"material_id": "M-1", "on_hand": 50, "on_order": 20, "safety_stock": 10}],
        params={"db_path": db})
    assert r.status_code == 200

    r = client.post("/import/materials", json=[
        {"material_id": "M-1", "name": "壳体", "lead_time_days": 5, "moq": 100}],
        params={"db_path": db})
    assert r.status_code == 200


def test_calculate_and_shortages(tmp_path):
    db = str(tmp_path / "api.db")
    _seed(db)
    r = client.get("/mrp/calculate", params={"db_path": db, "today": "2026-12-20"})
    assert r.status_code == 200
    data = r.json()
    # 毛需求 210，可用（在库50−安全10=40）+在途20 → 净需求 150；MOQ 100 为下限 → 建议 150
    m1 = next(d for d in data["details"] if d["material_id"] == "M-1")
    assert abs(m1["gross_demand"] - 210.0) < 1e-6
    assert abs(m1["net_demand"] - 150.0) < 1e-6
    summary = next(s for s in data["material_summary"] if s["material_id"] == "M-1")
    assert summary["planned_order_qty"] == 150.0  # max(150, MOQ 100)
    assert summary["moq_display"] == "100→150"

    r = client.get("/mrp/shortages", params={"db_path": db})
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = client.get("/mrp/purchase-suggestions", params={"db_path": db})
    assert r.status_code == 200
    assert r.json()[0]["planned_order_qty"] == 150.0

    r = client.get("/mrp/verify", params={"db_path": db})
    assert r.status_code == 200
    assert sum(r.json().values()) == 0  # 四项自检全过


def test_trace_and_history(tmp_path):
    db = str(tmp_path / "api.db")
    _seed(db)
    r = client.get("/trace/M-1", params={"db_path": db})
    assert r.status_code == 200
    assert r.json()["material_id"] == "M-1"
    assert len(r.json()["consumed_by_orders"]) == 1

    client.get("/mrp/calculate", params={"db_path": db, "today": "2026-12-20"})
    r = client.get("/history", params={"db_path": db})
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = client.get("/stats", params={"db_path": db})
    assert r.status_code == 200
    assert r.json()["order_count"] == 1
