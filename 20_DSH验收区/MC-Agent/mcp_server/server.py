"""MCP 工具层（仅通道）：把 MC 标准接口注册为 MCP 工具。

纪律：业务逻辑全部在 api/service.py + core/，本文件只做参数转发。
"""
from __future__ import annotations

import json
from datetime import date
from typing import Optional

from api import service
from core.models import BOMLine, Inventory, Material, Order

# 兼容 mcp 1.x（FastMCP）与 2.x（MCPServer 重命名）
try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as FastMCP

mcp = FastMCP("mc-agent")


def _dump(value) -> str:
    """把任意返回值序列化为 JSON 字符串（MCP 工具返回文本）。"""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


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


@mcp.tool()
def import_orders(payload: str, db_path: Optional[str] = None) -> str:
    """订单导入。payload 为 JSON 数组：[{"order_id","product_id","qty","due_date","customer"}]。"""
    items = json.loads(payload)
    return _dump(service.import_orders([_parse_order(i) for i in items], db_path))


@mcp.tool()
def import_bom(payload: str, db_path: Optional[str] = None) -> str:
    """BOM 导入。payload 为 JSON 数组：[{"parent_id","child_id","qty_per","scrap_rate"}]。"""
    items = json.loads(payload)
    return _dump(service.import_bom([_parse_bom(i) for i in items], db_path))


@mcp.tool()
def import_inventory(payload: str, db_path: Optional[str] = None) -> str:
    """库存导入。payload 为 JSON 数组：[{"material_id","on_hand","on_order","safety_stock","unit"}]。"""
    items = json.loads(payload)
    return _dump(service.import_inventory([_parse_inventory(i) for i in items], db_path))


@mcp.tool()
def import_materials(payload: str, db_path: Optional[str] = None) -> str:
    """物料主数据导入。payload 为 JSON 数组：[{"material_id","lead_time_days","batch_size","scrap_rate"}]。"""
    items = json.loads(payload)
    return _dump(service.import_materials([_parse_material(i) for i in items], db_path))


@mcp.tool()
def calculate_mrp(today: Optional[str] = None, db_path: Optional[str] = None) -> str:
    """MRP 需求计算，返回计算结果 JSON。today 可选，格式 YYYY-MM-DD。"""
    d = date.fromisoformat(today) if today else None
    return _dump(service.calculate_mrp(db_path=db_path, today=d).to_dict())


@mcp.tool()
def get_shortage_list(db_path: Optional[str] = None) -> str:
    """缺料预警：返回净需求>0 的物料清单。"""
    return _dump([x.to_dict() for x in service.get_shortage_list(db_path)])


@mcp.tool()
def get_purchase_suggestions(db_path: Optional[str] = None) -> str:
    """采购建议：返回计划下单量>0 的物料清单（按下单日期升序）。"""
    return _dump([x.to_dict() for x in service.get_purchase_suggestions(db_path)])


@mcp.tool()
def get_material_trace(material_id: str, db_path: Optional[str] = None) -> str:
    """物料追溯：返回消耗该物料的订单与 BOM 路径。"""
    return _dump(service.get_material_trace(material_id, db_path))


@mcp.tool()
def get_stats(db_path: Optional[str] = None) -> str:
    """看板统计：待计算订单数、物料种类、缺料物料数、建议采购项目数。"""
    return _dump(service.get_stats(db_path))


def run_mcp_server() -> None:
    """以 stdio 传输运行 MCP 服务。"""
    mcp.run()


if __name__ == "__main__":
    run_mcp_server()
