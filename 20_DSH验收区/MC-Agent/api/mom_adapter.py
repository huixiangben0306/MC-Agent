"""中文母档适配器：把桌面四张真实业务 Excel 解析成引擎标准四表。

GUI「导入中文母档」与独立脚本共用同一套解析逻辑，避免两套口径。
解析规则已在「我的数据/母档导入计算.py」实机验证（30 订单 / 65 物料）。

母档固定结构：
  01-订单总表.xlsx         sheet「订单总表」+ 多个「BOM-xxxx」sheet，表头在第 3 行(0-based=2)
  02-实时原材料库存总表.xlsx sheet「库存总表」
  03-物料采购交易属性表.xlsx sheet「采购交易属性」
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime, date
from typing import Optional

from openpyxl import load_workbook

from core.models import BOMLine, Inventory, Material, Order
from database.db import DEFAULT_DB_PATH, init_db

F_ORDER = "01-订单总表.xlsx"
F_INV = "02-实时原材料库存总表.xlsx"
F_PUR = "03-物料采购交易属性表.xlsx"
F_PLAN = "04-生产计划表.xlsx"
HEADER_ROW = 2  # 0-based：前两行是标题与说明


def _check_files(mom_dir: str) -> None:
    missing = [f for f in (F_ORDER, F_INV, F_PUR, F_PLAN)
               if not os.path.isfile(os.path.join(mom_dir, f))]
    if missing:
        raise FileNotFoundError(
            f"母档文件夹缺少：{', '.join(missing)}\n"
            f"请选择包含这四张表的文件夹（含 04-生产计划表.xlsx）。")


def sheet_rows(path: str, sheet: str, header_row: int = HEADER_ROW) -> list[dict]:
    """读指定 sheet，返回 dict 列表（跳过空行）；表头按母档固定行取。"""
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb[sheet]
        raw = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if len(raw) <= header_row:
        raise ValueError(f"{os.path.basename(path)} 的 sheet「{sheet}」数据不足")
    hdr = [str(h).strip() if h is not None else "" for h in raw[header_row]]
    out = []
    for r in raw[header_row + 1:]:
        if all(v is None or str(v).strip() == "" for v in r):
            continue
        out.append({hdr[i]: r[i] for i in range(len(hdr)) if i < len(r)})
    return out


def to_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v).strip()[:10])


def num(v, default: float = 0.0) -> float:
    """母档含「不限量」「/」等文本占位，非数字按默认值处理。"""
    if v is None or str(v).strip() == "":
        return default
    try:
        return float(str(v).strip().replace(",", ""))
    except (ValueError, TypeError):
        return default


def parse_all(mom_dir: str) -> dict:
    """解析母档目录，返回 {'orders','bom','inventory','materials','warnings','plan_count'}。"""
    _check_files(mom_dir)
    f_order = os.path.join(mom_dir, F_ORDER)
    f_inv = os.path.join(mom_dir, F_INV)
    f_pur = os.path.join(mom_dir, F_PUR)
    f_plan = os.path.join(mom_dir, F_PLAN)

    # 先读生产计划表，建立 {对应订单号: 计划开工日期} 映射
    # R12 书面口径（放行单三.1 / 审计 v2 八）：有效行=对应订单号 SO- 前缀；
    # 「汇总」伪键行（对应订单号=「共 30 个订单排入」）与「AI生成」尾注行属文档尾注非实体
    plan_by_order: dict[str, date] = {}
    for r in sheet_rows(f_plan, "生产计划"):
        oid = str(r.get("对应订单号") or "").strip()
        if not oid.upper().startswith("SO-"):
            continue
        try:
            plan_by_order[oid] = to_date(r.get("计划开工日期"))
        except (ValueError, TypeError):
            pass  # 跳过无法解析日期的行

    # 订单：订单编号必须像 SO-xxx，过滤标题/合计/AI 生成尾行
    orders = []
    warnings: list[str] = []
    for r in sheet_rows(f_order, "订单总表"):
        oid = str(r.get("订单编号") or "").strip()
        if not oid.upper().startswith("SO-"):
            continue
        # 优先取生产计划表的计划开工日期，查不到才回退交货日期
        plan_date = plan_by_order.get(oid)
        if plan_date is not None:
            due_date = plan_date
        else:
            due_date = to_date(r.get("需求交货日期"))
            warnings.append(f"订单 {oid} 缺计划开工日期，已回退交货日 {due_date}")
        orders.append(Order(
            order_id=oid,
            product_id=str(r.get("产品编码") or "").strip(),
            qty=num(r.get("订单数量(台)")),
            due_date=due_date,
            customer=str(r.get("客户名称") or "").strip(),
        ))

    # BOM：从 01-订单总表.xlsx 的所有「BOM-xxxx」sheet 取
    wb = load_workbook(f_order, data_only=True, read_only=True)
    bom_sheets = [s for s in wb.sheetnames if s.startswith("BOM-")]
    wb.close()
    bom = []
    for sh in bom_sheets:
        product = "DM-EPS-" + sh.split("-")[-1]
        for r in sheet_rows(f_order, sh):
            child = str(r.get("物料编码") or "").strip()
            if not child or child.upper().startswith("AI"):
                continue
            bom.append(BOMLine(
                parent_id=product,
                child_id=child,
                qty_per=num(r.get("单台用量"), 1.0),
                scrap_rate=0.0,  # 规则8：损耗率=0
            ))

    # 库存
    inventory = []
    for r in sheet_rows(f_inv, "库存总表"):
        mid = str(r.get("物料编码") or "").strip()
        # R12 书面口径：02 表末「汇总」伪行（物料编码=「汇总」）非实体，过滤后库存收敛 55
        if not mid or mid.upper().startswith("AI") or mid == "汇总":
            continue
        inventory.append(Inventory(
            material_id=mid,
            on_hand=num(r.get("当前库存数量")),
            on_order=num(r.get("在途数量")),
            safety_stock=0.0,  # 规则8：安全库存=0
            unit=str(r.get("单位") or "").strip(),
        ))

    # 采购属性
    materials = []
    for r in sheet_rows(f_pur, "采购交易属性"):
        mid = str(r.get("物料编码") or "").strip()
        if not mid or mid.upper().startswith("AI"):
            continue
        materials.append(Material(
            material_id=mid,
            name=str(r.get("物料名称") or "").strip(),
            lead_time_days=int(num(r.get("采购周期(天)"))),
            moq=num(r.get("最低起订量MOQ")),
            mindel=num(r.get("最小送货量")),
            mult=num(r.get("送货批量倍数"), 1.0) or 1.0,
            scrap_rate=0.0,  # 规则8：损耗率=0
            unit=str(r.get("单位") or "件").strip(),
            category=str(r.get("类别") or "").strip(),
            supplier=str(r.get("供应商") or "").strip(),
            unit_price=num(r.get("含税单价(元)")),
        ))

    if not orders or not bom or not inventory or not materials:
        raise ValueError(
            f"母档解析结果为空：订单 {len(orders)} / BOM {len(bom)} / "
            f"库存 {len(inventory)} / 采购属性 {len(materials)}。请确认表头行未改动。")
    return {
        "orders": orders,
        "bom": bom,
        "inventory": inventory,
        "materials": materials,
        "warnings": warnings,
        "plan_count": len(plan_by_order),
    }


def backup_and_clear(db_path: Optional[str] = None) -> str:
    """备份数据库后清库，返回备份路径（无原库则标注新建）。"""
    path = db_path or DEFAULT_DB_PATH
    if os.path.exists(path):
        bak = path + ".bak_母档导入前"
        shutil.copy2(path, bak)
        note = bak
    else:
        note = "无原库，跳过备份"
    init_db(path)
    conn = sqlite3.connect(path)
    try:
        for t in ("orders", "bom_lines", "inventory", "materials", "calculation_history"):
            try:
                conn.execute(f"DELETE FROM {t}")
            except sqlite3.Error:
                pass
        conn.commit()
    finally:
        conn.close()
    return note
