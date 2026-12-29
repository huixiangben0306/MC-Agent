"""数据库仓储层测试：使用临时库文件，不污染真实数据。"""
from __future__ import annotations

from datetime import date

from core.models import BOMLine, Inventory, Material, Order, MRPDetail, MRPResult
from database import repository
from database.db import init_db


def test_orders_crud(tmp_path):
    db = str(tmp_path / "t.db")
    init_db(db)
    orders = [Order("SO-1", "P-1", 10, date(2026, 12, 25), "客户A"),
              Order("SO-2", "P-1", 20, date(2026, 12, 26))]
    assert repository.upsert_orders(orders, db) == 2
    loaded = repository.load_orders(db)
    assert len(loaded) == 2
    assert loaded[0].order_id == "SO-1"
    # 幂等更新
    orders[0].qty = 99
    repository.upsert_orders(orders, db)
    assert repository.load_orders(db)[0].qty == 99


def test_bom_crud(tmp_path):
    db = str(tmp_path / "t.db")
    init_db(db)
    lines = [BOMLine("P-1", "M-1", 2, 0.05)]
    repository.upsert_bom(lines, db)
    loaded = repository.load_bom(db)
    assert loaded[0].qty_per == 2.0
    assert loaded[0].scrap_rate == 0.05


def test_inventory_and_materials_crud(tmp_path):
    db = str(tmp_path / "t.db")
    init_db(db)
    repository.upsert_inventory([Inventory("M-1", 100, 20, 10, "件")], db)
    inv = repository.load_inventory(db)
    assert inv[0].on_hand == 100 and inv[0].safety_stock == 10

    repository.upsert_materials([Material("M-1", "物料A", 5, moq=100, mindel=50, mult=10, scrap_rate=0.02, unit="件", category="标件", supplier="供应商A", unit_price=12.5)], db)
    mats = repository.load_materials(db)
    assert mats[0].lead_time_days == 5 and mats[0].moq == 100
    assert mats[0].mindel == 50 and mats[0].mult == 10
    assert mats[0].supplier == "供应商A" and mats[0].unit_price == 12.5


def test_calculation_history(tmp_path):
    db = str(tmp_path / "t.db")
    init_db(db)
    result = MRPResult(
        details=[MRPDetail(material_id="M-1", net_demand=10, planned_order_qty=10)],
        material_summary=[],
        order_count=1, material_count=1, shortage_count=1, purchase_count=1,
        computed_at="2026-12-20 10:00:00",
    )
    hid = repository.save_history(result, db)
    assert hid >= 1
    hist = repository.load_history(db_path=db)
    assert len(hist) == 1
    assert hist[0]["shortage_count"] == 1
    import json
    assert json.loads(hist[0]["result_json"])["material_count"] == 1
