"""业务编排层（api/service.py）：组合 database 仓储 + core 引擎。

MCP 工具与 HTTP 路由都只调用本层，不重复实现业务逻辑。
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from core import mrp_engine
from core.models import BOMLine, Inventory, Material, MRPResult, Order
from database import repository
from database.db import init_db
from rules.config import load_rules


def _ensure_db(db_path: Optional[str] = None) -> None:
    init_db(db_path)


def import_orders(orders: list[Order], db_path: Optional[str] = None) -> dict:
    """订单导入：写入 SQLite，返回导入条数。"""
    _ensure_db(db_path)
    n = repository.upsert_orders(orders, db_path)
    return {"imported": n, "total_orders": len(orders)}


def import_bom(lines: list[BOMLine], db_path: Optional[str] = None) -> dict:
    """BOM 导入：写入 SQLite，返回导入条数。"""
    _ensure_db(db_path)
    n = repository.upsert_bom(lines, db_path)
    return {"imported": n, "total_bom_lines": len(lines)}


def import_inventory(items: list[Inventory], db_path: Optional[str] = None) -> dict:
    """库存导入：写入 SQLite，返回导入条数。"""
    _ensure_db(db_path)
    n = repository.upsert_inventory(items, db_path)
    return {"imported": n, "total_materials": len(items)}


def import_materials(items: list[Material], db_path: Optional[str] = None) -> dict:
    """物料采购属性导入（MOQ/最小送货/包装倍数/提前期参数化）。"""
    _ensure_db(db_path)
    n = repository.upsert_materials(items, db_path)
    return {"imported": n, "total_materials": len(items)}


def calculate_mrp(
    db_path: Optional[str] = None,
    rules_path: Optional[str] = None,
    today: Optional[date] = None,
) -> MRPResult:
    """MRP 需求计算（批量结余滚存口径）：读库 → core 引擎 → 落库历史。"""
    _ensure_db(db_path)
    orders = repository.load_orders(db_path)
    bom = repository.load_bom(db_path)
    inv = repository.load_inventory(db_path)
    mats = repository.load_materials(db_path)
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats,
                                      rules=load_rules(rules_path),
                                      today=today)
    result.computed_at = repository.now_str()
    repository.save_history(result, db_path)
    return result


def get_shortage_list(db_path: Optional[str] = None) -> list:
    """缺料预警：净需求>0 且下单逾期的物料清单。"""
    result = calculate_mrp(db_path=db_path)
    return mrp_engine.get_shortage_list(result)


def get_purchase_suggestions(db_path: Optional[str] = None) -> list:
    """采购建议：建议采购量>0 的物料清单（按最早下单日升序）。"""
    result = calculate_mrp(db_path=db_path)
    return mrp_engine.get_purchase_suggestions(result)


def get_material_trace(material_id: str, db_path: Optional[str] = None) -> dict:
    """物料追溯：哪些订单经 BOM 消耗该物料。"""
    _ensure_db(db_path)
    orders = repository.load_orders(db_path)
    bom = repository.load_bom(db_path)
    return mrp_engine.get_material_trace(material_id, orders, bom)


def get_history(limit: int = 50, db_path: Optional[str] = None) -> list[dict]:
    """历史计算记录。"""
    _ensure_db(db_path)
    return repository.load_history(limit, db_path)


def get_stats(db_path: Optional[str] = None) -> dict:
    """看板统计：待计算订单数、物料种类、缺料物料数、建议采购项目数。"""
    _ensure_db(db_path)
    result = calculate_mrp(db_path=db_path)
    return {
        "order_count": result.order_count,
        "material_count": result.material_count,
        "shortage_count": result.shortage_count,
        "purchase_count": result.purchase_count,
    }


def verify_mrp(db_path: Optional[str] = None) -> dict:
    """四项自检（净需求等式/结余平衡/抵扣合法性/逐期供给覆盖）。"""
    _ensure_db(db_path)
    result = calculate_mrp(db_path=db_path)
    return {k: len(v) for k, v in mrp_engine.verify_mrp(result).items()}


def parse_mom_dir(mom_dir: str) -> dict:
    """解析中文母档目录（只读，不写库），返回四组模型对象与行数。"""
    from api import mom_adapter
    data = mom_adapter.parse_all(mom_dir)
    return data


def import_mom_dir(mom_dir: str, db_path: Optional[str] = None) -> dict:
    """一键导入中文母档：备份→清库→导入四表→计算→返回统计。"""
    from api import mom_adapter
    data = mom_adapter.parse_all(mom_dir)
    backup = mom_adapter.backup_and_clear(db_path)
    import_orders(data["orders"], db_path)
    import_bom(data["bom"], db_path)
    import_inventory(data["inventory"], db_path)
    import_materials(data["materials"], db_path)
    result = calculate_mrp(db_path=db_path)
    return {
        "counts": {k: len(v) for k, v in data.items() if isinstance(v, list)},
        "warnings": data.get("warnings", []),
        "plan_count": data.get("plan_count", 0),
        "backup": backup,
        "order_count": result.order_count,
        "material_count": result.material_count,
        "shortage_count": result.shortage_count,
        "purchase_count": result.purchase_count,
        "verify": {k: len(v) for k, v in mrp_engine.verify_mrp(result).items()},
    }
