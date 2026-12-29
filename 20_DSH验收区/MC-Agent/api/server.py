"""FastAPI 服务层：MC 标准接口（REST 通道）。

接口清单：import_orders / import_bom / import_inventory /
calculate_mrp / get_shortage_list / get_purchase_suggestions / get_material_trace
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import FastAPI

from api import service
from core.models import BOMLine, Inventory, Material, Order

app = FastAPI(title="MC 物料需求智能体 API", version="0.8.0")


def _parse_order(item: dict) -> Order:
    return Order(
        order_id=str(item["order_id"]),
        product_id=str(item["product_id"]),
        qty=float(item["qty"]),
        due_date=date.fromisoformat(str(item["due_date"])[:10]),
        customer=str(item.get("customer", "")),
    )


def _parse_bom(item: dict) -> BOMLine:
    return BOMLine(
        parent_id=str(item["parent_id"]),
        child_id=str(item["child_id"]),
        qty_per=float(item["qty_per"]),
        scrap_rate=float(item.get("scrap_rate", 0.0)),
    )


def _parse_inventory(item: dict) -> Inventory:
    return Inventory(
        material_id=str(item["material_id"]),
        on_hand=float(item["on_hand"]),
        on_order=float(item.get("on_order", 0.0)),
        safety_stock=float(item.get("safety_stock", 0.0)),
        unit=str(item.get("unit", "")),
    )


def _parse_material(item: dict) -> Material:
    return Material(
        material_id=str(item["material_id"]),
        name=str(item.get("name", "")),
        lead_time_days=int(item.get("lead_time_days", 0)),
        moq=float(item.get("moq", 0.0)),
        mindel=float(item.get("mindel", 0.0)),
        mult=float(item.get("mult", 1.0)),
        scrap_rate=float(item.get("scrap_rate", 0.0)),
        unit=str(item.get("unit", "")),
        category=str(item.get("category", "")),
        supplier=str(item.get("supplier", "")),
        unit_price=float(item.get("unit_price", 0.0)),
    )


@app.post("/import/orders")
def api_import_orders(items: list[dict], db_path: Optional[str] = None):
    """订单导入。"""
    return service.import_orders([_parse_order(i) for i in items], db_path)


@app.post("/import/bom")
def api_import_bom(items: list[dict], db_path: Optional[str] = None):
    """BOM 导入。"""
    return service.import_bom([_parse_bom(i) for i in items], db_path)


@app.post("/import/inventory")
def api_import_inventory(items: list[dict], db_path: Optional[str] = None):
    """库存导入。"""
    return service.import_inventory([_parse_inventory(i) for i in items], db_path)


@app.post("/import/materials")
def api_import_materials(items: list[dict], db_path: Optional[str] = None):
    """物料主数据导入。"""
    return service.import_materials([_parse_material(i) for i in items], db_path)


@app.get("/mrp/calculate")
def api_calculate_mrp(db_path: Optional[str] = None,
                      today: Optional[str] = None):
    """MRP 需求计算。"""
    d = date.fromisoformat(today) if today else None
    return service.calculate_mrp(db_path=db_path, today=d).to_dict()


@app.get("/mrp/shortages")
def api_shortage_list(db_path: Optional[str] = None):
    """缺料预警。"""
    return [d.to_dict() for d in service.get_shortage_list(db_path)]


@app.get("/mrp/purchase-suggestions")
def api_purchase_suggestions(db_path: Optional[str] = None):
    """采购建议。"""
    return [d.to_dict() for d in service.get_purchase_suggestions(db_path)]


@app.get("/trace/{material_id}")
def api_material_trace(material_id: str, db_path: Optional[str] = None):
    """物料追溯。"""
    return service.get_material_trace(material_id, db_path)


@app.get("/mrp/verify")
def api_verify_mrp(db_path: Optional[str] = None):
    """四项自检（净需求等式/结余平衡/抵扣合法性/逐期供给覆盖）。"""
    return service.verify_mrp(db_path)


@app.get("/history")
def api_history(limit: int = 50, db_path: Optional[str] = None):
    """历史计算记录。"""
    return service.get_history(limit, db_path)


@app.get("/stats")
def api_stats(db_path: Optional[str] = None):
    """看板统计。"""
    return service.get_stats(db_path)
