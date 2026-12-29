"""MC 物料需求智能体 - 核心数据模型（纯数据结构，不含业务逻辑）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional


@dataclass
class Order:
    """待计算销售订单。"""
    order_id: str
    product_id: str
    qty: float
    due_date: date
    customer: str = ""

    def to_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "product_id": self.product_id,
            "qty": self.qty,
            "due_date": self.due_date.isoformat(),
            "customer": self.customer,
        }


@dataclass
class BOMLine:
    """BOM 行：父件 -> 子件 的单层用量关系。"""
    parent_id: str
    child_id: str
    qty_per: float
    scrap_rate: float = 0.0  # 行级损耗率（0~1）

    def to_dict(self) -> dict:
        return {
            "parent_id": self.parent_id,
            "child_id": self.child_id,
            "qty_per": self.qty_per,
            "scrap_rate": self.scrap_rate,
        }


@dataclass
class Inventory:
    """物料库存快照。"""
    material_id: str
    on_hand: float
    on_order: float = 0.0  # 在途数量
    safety_stock: float = 0.0
    unit: str = ""

    def to_dict(self) -> dict:
        return {
            "material_id": self.material_id,
            "on_hand": self.on_hand,
            "on_order": self.on_order,
            "safety_stock": self.safety_stock,
            "unit": self.unit,
        }


@dataclass
class Material:
    """物料主数据：提前期、采购批量属性（MOQ/最小送货/包装倍数）、供应商与单价。"""
    material_id: str
    name: str = ""
    lead_time_days: int = 0
    moq: float = 0.0           # 最小订购量（每次下单下限）
    mindel: float = 0.0        # 最小送货量
    mult: float = 1.0          # 包装倍数（向上取整到倍数）
    scrap_rate: float = 0.0    # 物料级损耗率（0~1）
    unit: str = ""
    category: str = ""
    supplier: str = ""        # 供应商
    unit_price: float = 0.0   # 含税单价（元）

    def to_dict(self) -> dict:
        return {
            "material_id": self.material_id,
            "name": self.name,
            "lead_time_days": self.lead_time_days,
            "moq": self.moq,
            "mindel": self.mindel,
            "mult": self.mult,
            "scrap_rate": self.scrap_rate,
            "unit": self.unit,
            "category": self.category,
            "supplier": self.supplier,
            "unit_price": self.unit_price,
        }


@dataclass
class MRPDetail:
    """单个物料在单个需求日期上的 MRP 滚存明细行。

    批量滚存口径：MOQ/最小送货是「每次实际触发下单」的下限，
    前一批多采购量按需求日期升序滚存抵扣后续批次；结余耗尽才再次下单。
    """
    material_id: str
    material_name: str = ""
    demand_date: Optional[date] = None     # 需求日期（列示批次）
    gross_demand: float = 0.0              # 毛需求
    use_stock: float = 0.0                 # 本批扣减的在库
    use_transit: float = 0.0               # 本批扣减的在途/在制
    safety_stock: float = 0.0
    available: float = 0.0                 # 可用 = 在库 - 安全库存
    net_demand: float = 0.0                # 本批净需求 = 毛需求 - 扣库存 - 扣在途
    cover: float = 0.0                    # 上批结余抵扣量
    gap: float = 0.0                       # 本批新增缺口
    planned_order_qty: float = 0.0         # 本批建议采购量（0=无需申购）
    carry_before: float = 0.0              # 期初结余
    carry_after: float = 0.0               # 期末结余
    batch_no: int = 0                      # 采购批次号（0=未触发下单）
    order_date: Optional[date] = None      # 建议下单日期（仅 sug>0 时有值）
    shortage: bool = False                 # 是否缺料（下单日已过）
    shortage_days: int = 0
    level: int = 0                         # BOM 展开层级
    sources: list = field(default_factory=list)
    moq: float = 0.0
    mindel: float = 0.0
    mult: float = 1.0
    buy_flag: str = ""                     # 无需申购·上批结余覆盖 / 无需申购·库存与在途已覆盖 / 需申购（第N批）
    is_product: bool = False               # 订单根产品（MPS 层，不进采购清单）

    def to_dict(self) -> dict:
        return {
            "material_id": self.material_id,
            "material_name": self.material_name,
            "demand_date": self.demand_date.isoformat() if self.demand_date else None,
            "gross_demand": self.gross_demand,
            "use_stock": self.use_stock,
            "use_transit": self.use_transit,
            "safety_stock": self.safety_stock,
            "available": self.available,
            "net_demand": self.net_demand,
            "cover": self.cover,
            "gap": self.gap,
            "planned_order_qty": self.planned_order_qty,
            "carry_before": self.carry_before,
            "carry_after": self.carry_after,
            "batch_no": self.batch_no,
            "order_date": self.order_date.isoformat() if self.order_date else None,
            "shortage": self.shortage,
            "shortage_days": self.shortage_days,
            "level": self.level,
            "sources": self.sources,
            "moq": self.moq,
            "mindel": self.mindel,
            "mult": self.mult,
            "buy_flag": self.buy_flag,
            "is_product": self.is_product,
        }


@dataclass
class MaterialSummary:
    """物料级汇总（需求表一行 = 一个物料；一张采购单可覆盖多个需求日）。"""
    material_id: str
    material_name: str = ""
    gross_demand: float = 0.0
    on_hand: float = 0.0
    on_order: float = 0.0
    safety_stock: float = 0.0
    available: float = 0.0
    net_demand: float = 0.0
    planned_order_qty: float = 0.0   # 汇总建议采购量
    moq: float = 0.0
    moq_display: str = ""            # 如 "5,000→10,000"
    order_date: Optional[date] = None  # 最早建议下单日
    batch_count: int = 0             # 触发下单的批次/采购单数
    shortage: bool = False
    shortage_days: int = 0
    carry_end: float = 0.0           # 期末结余
    buy_flag: str = ""

    def to_dict(self) -> dict:
        return {
            "material_id": self.material_id,
            "material_name": self.material_name,
            "gross_demand": self.gross_demand,
            "on_hand": self.on_hand,
            "on_order": self.on_order,
            "safety_stock": self.safety_stock,
            "available": self.available,
            "net_demand": self.net_demand,
            "planned_order_qty": self.planned_order_qty,
            "moq": self.moq,
            "moq_display": self.moq_display,
            "order_date": self.order_date.isoformat() if self.order_date else None,
            "batch_count": self.batch_count,
            "shortage": self.shortage,
            "shortage_days": self.shortage_days,
            "carry_end": self.carry_end,
            "buy_flag": self.buy_flag,
        }


@dataclass
class MRPResult:
    """一次 MRP 计算的完整结果。"""
    details: list[MRPDetail]                 # 按（物料 × 需求日）的滚存明细行
    material_summary: list[MaterialSummary]  # 物料级汇总（需求表数据源）
    order_count: int
    material_count: int
    shortage_count: int
    purchase_count: int
    computed_at: str = ""
    product_ids: set = field(default_factory=set)

    def to_dict(self) -> dict:
        return {
            "details": [d.to_dict() for d in self.details],
            "material_summary": [m.to_dict() for m in self.material_summary],
            "order_count": self.order_count,
            "material_count": self.material_count,
            "shortage_count": self.shortage_count,
            "purchase_count": self.purchase_count,
            "computed_at": self.computed_at,
        }
