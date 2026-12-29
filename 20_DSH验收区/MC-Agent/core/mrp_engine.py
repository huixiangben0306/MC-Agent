"""确定性 MRP 计算引擎（批量结余滚存口径）。

计算链（全部为纯 Python 确定性代码，禁止大模型参与任何数量计算）：
  1. BOM 多层展开 → 按（物料 × 需求日期）聚合毛需求
  2. 每个物料调用一次 lot_sizing（传入该物料全部需求），按需求日期升序滚存：
     a. 先扣可用库存与在途/在制 → 本批净需求
     b. 前批多买形成的结余抵扣本批净需求 → 本批新增缺口
     c. 缺口>0 才触发一次下单：max(缺口, MOQ, 最小送货) 再按包装倍数向上取整；
        缺口=0 则建议采购量记 0，标注「无需申购·上批结余覆盖」
     d. 本批多买量 = 建议量 − 新增缺口，滚存到后续批次
  3. 明细按需求日列示（列示批次），采购按物料汇总（一张采购单覆盖多个需求日）

纪律：MOQ/批量下限是「每次下单」的下限，绝不按需求日期重复适用，
也不把多需求日合并消解（合并会掩盖分批下单的真实节奏）。
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Optional

from core.models import BOMLine, Inventory, Material, MRPDetail, MRPResult, MaterialSummary, Order
from rules.config import Rules, load_rules

MAX_BOM_DEPTH = 10  # 防止 BOM 环状引用导致无限展开


def _r(value: float, digits: int = 6) -> float:
    """浮点修正，消除 0.1+0.2 类误差。"""
    return round(value, digits)


def explode_orders(
    orders: list[Order],
    bom_lines: list[BOMLine],
    today: Optional[date] = None,
) -> dict[str, list[dict]]:
    """BOM 多层展开，按（物料 × 需求日期）聚合毛需求。

    返回 {material_id: [ {demand_date, gross, sources, level}, ... ]}
    每个物料的 demands 必须完整（供 lot_sizing 一次调用）。
    """
    today = today or date.today()
    by_parent: dict[str, list[BOMLine]] = {}
    for line in bom_lines:
        by_parent.setdefault(line.parent_id, []).append(line)

    # material_id -> {date: {"gross": float, "sources": set, "level": int}}
    demands: dict[str, dict] = {}

    def ensure(material_id: str, demand_date: date, level: int) -> dict:
        bucket = demands.setdefault(material_id, {})
        entry = bucket.setdefault(demand_date, {"gross": 0.0, "sources": set(), "level": level})
        return entry

    def walk(parent_id: str, parent_qty: float, demand_date: date, level: int,
             path: set[str], source: str) -> None:
        if parent_id in path or level > MAX_BOM_DEPTH:
            return  # 环状引用或超深：跳过防死循环
        path.add(parent_id)
        for line in by_parent.get(parent_id, []):
            required = parent_qty * line.qty_per * (1.0 + line.scrap_rate)
            entry = ensure(line.child_id, demand_date, level + 1)
            entry["gross"] = _r(entry["gross"] + required)
            entry["sources"].add(source)
            walk(line.child_id, required, demand_date, level + 1, path,
                 f"{source}->{line.child_id}")
        path.discard(parent_id)

    for order in orders:
        root_entry = ensure(order.product_id, order.due_date, 0)
        root_entry["gross"] = _r(root_entry["gross"] + order.qty)
        root_entry["sources"].add(order.order_id)
        walk(order.product_id, order.qty, order.due_date, 0,
             set(), order.order_id)

    # 转成按日期升序的列表
    out: dict[str, list[dict]] = {}
    for mid, bucket in demands.items():
        rows = [
            {"demand_date": d, "gross": _r(e["gross"]),
             "sources": sorted(e["sources"]), "level": e["level"]}
            for d, e in sorted(bucket.items())
        ]
        out[mid] = rows
    return out


def _round_qty(qty: float, moq: float, mindel: float, mult: float) -> float:
    """纯函数：对一个已确认需要下单的缺口做批量取整。不可按需求日无条件调用。"""
    if qty <= 0:
        return 0.0
    floors = [x for x in (moq, mindel) if x > 0]
    cand = max([qty] + floors) if floors else qty
    if mult > 1:
        cand = math.ceil(cand / mult) * mult
    return _r(cand)


def lot_sizing(
    material_id: str,
    demands: list[dict],
    stock: float,
    transit: float,
    moq: float,
    mindel: float,
    mult: float,
    lead: int,
    material_name: str = "",
) -> list[MRPDetail]:
    """单个物料的批量结余滚存（每个物料只允许调用一次）。

    demands: [{demand_date, gross, sources, level}] —— 该物料的**全部**需求。
    stock: 可用库存 = max(0, 在库 − 安全库存)；transit: 在途/在制。
    """
    ds = sorted(demands, key=lambda x: x["demand_date"])
    stock_left, transit_left = float(stock), float(transit)
    carry = 0.0
    lot_no = 0
    rows: list[MRPDetail] = []

    for d in ds:
        gross = d["gross"]
        use_stock = min(stock_left, gross)
        stock_left -= use_stock
        rest = gross - use_stock

        use_transit = min(transit_left, rest)
        transit_left -= use_transit
        rest -= use_transit
        net = max(rest, 0.0)

        carry_before = carry
        cover = min(carry, net)
        carry -= cover
        gap = net - cover

        if gap > 0:
            sug = _round_qty(gap, moq, mindel, mult)
            lot_no += 1
            batch = lot_no
            order_date = d["demand_date"] - timedelta(days=lead) if lead > 0 else None
        else:
            sug, batch, order_date = 0.0, 0, None
        carry += sug - gap
        carry_after = carry

        if sug > 0:
            flag = f"需申购（第{batch}批）"
        elif cover > 0 and net > 0:
            flag = "无需申购·上批结余覆盖"
        else:
            flag = "无需申购·库存与在途已覆盖"

        rows.append(MRPDetail(
            material_id=material_id, material_name=material_name,
            demand_date=d["demand_date"], gross_demand=_r(gross),
            use_stock=_r(use_stock), use_transit=_r(use_transit),
            net_demand=_r(net), cover=_r(cover), gap=_r(gap),
            planned_order_qty=_r(sug), carry_before=_r(carry_before),
            carry_after=_r(carry_after), batch_no=batch,
            order_date=order_date, level=d["level"],
            sources=d["sources"], moq=moq, mindel=mindel, mult=mult,
            buy_flag=flag,
        ))
    return rows


def calculate_mrp(
    orders: list[Order],
    bom_lines: list[BOMLine],
    inventory: list[Inventory],
    materials: list[Material],
    rules: Optional[Rules] = None,
    today: Optional[date] = None,
) -> MRPResult:
    """执行完整 MRP 计算（批量结余滚存口径），返回 MRPResult。"""
    rules = rules or load_rules()
    today = today or date.today()

    demands_by_mat = explode_orders(orders, bom_lines, today)
    product_ids = {o.product_id for o in orders}
    mat_index = {m.material_id: m for m in materials}
    inv_index = {i.material_id: i for i in inventory}

    details: list[MRPDetail] = []
    for mid, demands in demands_by_mat.items():
        mat = mat_index.get(mid)
        inv = inv_index.get(mid)
        lead = mat.lead_time_days if mat and mat.lead_time_days > 0 else rules.default_lead_time_days
        moq = mat.moq if mat and mat.moq > 0 else rules.default_moq
        mindel = mat.mindel if mat and mat.mindel > 0 else rules.default_mindel
        mult = mat.mult if mat and mat.mult > 1 else rules.default_mult
        name = mat.name if mat else mid

        if mid in product_ids:
            # 订单根产品（MPS 层）：只列示，不参与采购滚存
            available = (max(0.0, inv.on_hand - inv.safety_stock)
                        if inv else -rules.default_safety_stock)
            for d in demands:
                net = max(0.0, d["gross"] - available)
                details.append(MRPDetail(
                    material_id=mid, material_name=name,
                    demand_date=d["demand_date"], gross_demand=d["gross"],
                    safety_stock=inv.safety_stock if inv else 0.0,
                    available=available, net_demand=_r(net),
                    planned_order_qty=_r(net), level=d["level"],
                    sources=d["sources"], is_product=True,
                ))
            continue

        stock = max(0.0, inv.on_hand - inv.safety_stock) if inv else 0.0
        transit = inv.on_order if inv else 0.0
        safety = inv.safety_stock if inv else rules.default_safety_stock
        details.extend(lot_sizing(mid, demands, stock, transit,
                                  moq, mindel, mult, lead, name))
        # 缺料判定：触发下单且下单日已过（含宽限）
        for row in details[-len(demands):]:
            if row.planned_order_qty > 0 and row.order_date is not None:
                if today > row.order_date + timedelta(days=rules.overdue_grace_days):
                    row.shortage = True
                    row.shortage_days = (today - row.order_date).days

    # 物料级汇总（需求表数据源；一张采购单覆盖多个需求日）
    summary: dict[str, MaterialSummary] = {}
    for row in details:
        s = summary.get(row.material_id)
        if s is None:
            s = MaterialSummary(material_id=row.material_id,
                                material_name=row.material_name,
                                moq=row.moq)
            summary[row.material_id] = s
        s.gross_demand = _r(s.gross_demand + row.gross_demand)
        s.net_demand = _r(s.net_demand + row.net_demand)
        s.planned_order_qty = _r(s.planned_order_qty + row.planned_order_qty)
        if row.planned_order_qty > 0:
            s.batch_count += 1
            if s.order_date is None or (row.order_date and row.order_date < s.order_date):
                s.order_date = row.order_date
        if row.shortage and row.shortage_days > s.shortage_days:
            s.shortage_days = row.shortage_days
            s.shortage = True
        s.carry_end = row.carry_after

    # MOQ 取整展示（如 5,000→10,000）
    for s in summary.values():
        if s.planned_order_qty > 0 and s.moq > 0:
            s.moq_display = f"{s.moq:g}→{s.planned_order_qty:g}"
        elif s.planned_order_qty > 0:
            s.moq_display = f"{s.planned_order_qty:g}"
        if s.net_demand > 0 and s.planned_order_qty == 0:
            s.buy_flag = "无需申购·库存与在途已覆盖"
        elif s.planned_order_qty > 0:
            s.buy_flag = f"需申购（{s.batch_count} 批）"
        else:
            s.buy_flag = "无需申购"

    proc_materials = [s for s in summary.values()
                      if s.material_id not in product_ids]
    result = MRPResult(
        details=details,
        material_summary=sorted(proc_materials,
                                key=lambda s: (s.order_date or date.max, s.material_id)),
        order_count=len(orders),
        material_count=len(summary),
        shortage_count=sum(1 for s in proc_materials if s.shortage),
        purchase_count=sum(1 for s in proc_materials if s.planned_order_qty > 0),
        product_ids=product_ids,
    )
    return result


def verify_mrp(result: MRPResult) -> dict[str, list[MRPDetail]]:
    """四项自检（全空即通过），返回 {检查项: [异常行]}。

    净需求等式：净需求 = 毛需求 − 扣库存 − 扣在途
    结余平衡：期初结余 + 本批采购 − 本批净需求 = 期末结余
    抵扣合法性：抵扣不超期初结余，期末结余 ≥ 0
    逐期供给覆盖：累计供给 − 累计净需求 = 期末结余（逐期供给覆盖累计净需求）
    """
    res: dict[str, list[MRPDetail]] = {
        "净需求等式": [], "结余平衡": [], "抵扣合法性": [], "逐期供给覆盖": [],
    }
    cum: dict[str, dict] = {}
    for row in result.details:
        if row.is_product:
            continue
        if abs(row.net_demand - (row.gross_demand - row.use_stock - row.use_transit)) > 1e-6:
            res["净需求等式"].append(row)
        if abs(row.carry_before + row.planned_order_qty - row.net_demand - row.carry_after) > 1e-6:
            res["结余平衡"].append(row)
        if row.cover > row.carry_before + 1e-6 or row.gap < -1e-6 or row.carry_after < -1e-6:
            res["抵扣合法性"].append(row)
        c = cum.setdefault(row.material_id, {"need": 0.0, "sup": 0.0})
        c["need"] += row.net_demand
        c["sup"] += row.planned_order_qty
        if c["sup"] - c["need"] - row.carry_after > 1e-6 or row.carry_after < -1e-6:
            res["逐期供给覆盖"].append(row)
    return res


def get_shortage_list(result: MRPResult) -> list[MaterialSummary]:
    """缺料预警：净需求>0 且触发下单已逾期的物料，按缺料天数降序。"""
    items = [s for s in result.material_summary
             if s.shortage or (s.net_demand > 0 and s.planned_order_qty > 0)]
    items.sort(key=lambda s: (-s.shortage_days, s.material_id))
    return items


def get_purchase_suggestions(result: MRPResult) -> list[MaterialSummary]:
    """采购建议：建议采购量>0 的物料，按最早下单日期升序（急的在前）。"""
    items = [s for s in result.material_summary if s.planned_order_qty > 0]
    items.sort(key=lambda s: (s.order_date or date.max, s.material_id))
    return items


def get_material_trace(
    material_id: str,
    orders: list[Order],
    bom_lines: list[BOMLine],
) -> dict:
    """物料追溯：给定物料，找出哪些订单经 BOM 消耗它（含层级路径）。"""
    incoming: dict[str, list[tuple[str, float, float]]] = {}
    for line in bom_lines:
        incoming.setdefault(line.child_id, []).append(
            (line.parent_id, line.qty_per, line.scrap_rate)
        )

    products = {o.product_id for o in orders}
    paths: list[dict] = []
    frontier: list[tuple[str, list[str]]] = [(material_id, [material_id])]
    visited = {material_id}
    while frontier:
        current, path = frontier.pop()
        if current in products:
            for order in orders:
                if order.product_id == current:
                    paths.append({
                        "order_id": order.order_id,
                        "product_id": current,
                        "qty": order.qty,
                        "due_date": order.due_date.isoformat(),
                        "bom_path": "->".join(reversed(path)),
                    })
            continue
        for parent_id, qty_per, scrap in incoming.get(current, []):
            if parent_id in visited:
                continue
            visited.add(parent_id)
            frontier.append((parent_id, path + [parent_id]))

    return {
        "material_id": material_id,
        "consumed_by_orders": paths,
        "direct_parents": [
            {"parent_id": p, "qty_per": q, "scrap_rate": s}
            for p, q, s in incoming.get(material_id, [])
        ],
    }
