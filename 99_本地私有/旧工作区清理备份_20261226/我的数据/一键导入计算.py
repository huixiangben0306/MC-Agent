# -*- coding: utf-8 -*-
"""一键：清空样例数据 -> 导入我的数据 -> 计算 MRP -> 导出 Excel。

用法：
  python 一键导入计算.py

数据文件（二选一，优先 XLSX）：
  - 首选：同目录 我的数据.xlsx（四个 sheet：订单/BOM/库存/采购属性）
  - 备用：同目录 订单.csv / BOM.csv / 库存.csv / 采购属性.csv
输出：同目录 MC需求表_结果.xlsx（两个 sheet：MC需求表 + 滚存明细）
"""
import os
import sys
import sqlite3
from datetime import date

# 让脚本能 import 项目内的 api/service、core.models
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)          # D:\AI\MC-Agent
sys.path.insert(0, ROOT)

from api import service
from core.models import BOMLine, Inventory, Material, Order

DB = os.path.join(ROOT, "database", "mc_agent.db")
TABLES = ["orders", "bom_lines", "inventory", "materials", "calculation_history"]
XLSX = os.path.join(HERE, "我的数据.xlsx")
SHEET_MAP = {"订单": "订单", "BOM": "BOM", "库存": "库存", "采购属性": "采购属性"}
CSV_FILE = {"订单": "订单.csv", "BOM": "BOM.csv", "库存": "库存.csv", "采购属性": "采购属性.csv"}


def read_rows(name):
    """优先从 我的数据.xlsx 的对应 sheet 读；无 xlsx 则读 CSV。"""
    import csv
    if os.path.exists(XLSX):
        from openpyxl import load_workbook
        wb = load_workbook(XLSX, data_only=True, read_only=True)
        sheet = SHEET_MAP[name]
        if sheet not in wb.sheetnames:
            raise ValueError(f"Excel 缺少工作表「{sheet}」，现有：{wb.sheetnames}")
        ws = wb[sheet]
        rows = list(ws.iter_rows(values_only=True))
        wb.close()
        if not rows:
            return []
        headers = [str(h).strip() if h is not None else "" for h in rows[0]]
        out = []
        for r in rows[1:]:
            if all(v is None or str(v).strip() == "" for v in r):
                continue
            out.append({headers[i]: r[i] for i in range(len(headers)) if i < len(r)})
        return out
    path = os.path.join(HERE, CSV_FILE[name])
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    print("=" * 60)
    print("MC 智能体 · 一键导入计算")
    print("=" * 60)

    # 0. 先看当前数据
    conn = sqlite3.connect(DB)
    print("当前库数据：", end="")
    for t in TABLES:
        try:
            n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            print(f"{t}={n} ", end="")
        except Exception:
            pass
    print()
    conn.close()

    src = "我的数据.xlsx" if os.path.exists(XLSX) else "四张 CSV"
    ans = input(f"这将清空以上数据并导入你的 {src}，确认？输入 yes 继续：").strip().lower()
    if ans != "yes":
        print("已取消，未改动任何数据。")
        return

    # 1. 清库
    conn = sqlite3.connect(DB)
    for t in TABLES:
        try:
            conn.execute(f"DELETE FROM {t}")
        except Exception:
            pass
    conn.commit()
    conn.close()
    print("[1/4] 已清空样例数据。")

    # 2. 导入
    orders = [Order(
        order_id=r["order_id"].strip(), product_id=r["product_id"].strip(),
        qty=float(r["qty"]), due_date=date.fromisoformat(r["due_date"].strip()[:10]),
        customer=r.get("customer", "").strip(),
    ) for r in read_rows("订单")]
    bom = [BOMLine(
        parent_id=r["parent_id"].strip(), child_id=r["child_id"].strip(),
        qty_per=float(r["qty_per"]), scrap_rate=float(r.get("scrap_rate") or 0.0),
    ) for r in read_rows("BOM")]
    inv = [Inventory(
        material_id=r["material_id"].strip(), on_hand=float(r["on_hand"]),
        on_order=float(r.get("on_order") or 0.0),
        safety_stock=float(r.get("safety_stock") or 0.0),
        unit=r.get("unit", "").strip(),
    ) for r in read_rows("库存")]
    mats = [Material(
        material_id=r["material_id"].strip(), name=r.get("name", "").strip(),
        lead_time_days=int(r.get("lead_time_days") or 0),
        moq=float(r.get("moq") or 0.0),
        mindel=float(r.get("min_delivery") or r.get("mindel") or 0.0),
        mult=float(r.get("mult") or 1.0),
        scrap_rate=float(r.get("scrap_rate") or 0.0),
        unit=r.get("unit", "").strip(), category=r.get("category", "").strip(),
    ) for r in read_rows("采购属性")]

    service.import_orders(orders)
    service.import_bom(bom)
    service.import_inventory(inv)
    service.import_materials(mats)
    print(f"[2/4] 已导入：订单 {len(orders)} / BOM {len(bom)} / "
          f"库存 {len(inv)} / 采购属性 {len(mats)} 行。")

    # 3. 计算
    result = service.calculate_mrp()
    print(f"[3/4] MRP 计算完成：订单 {result.order_count} / 物料 {result.material_count} "
          f"/ 缺料 {result.shortage_count} / 采购建议 {result.purchase_count}。")

    # 4. 导出
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "MC需求表"
    ws.append(["物料编码", "物料名称", "毛需求", "库存", "在途", "净需求",
               "MOQ取整", "下单日", "状态", "期末结余", "采购批次"])
    for s in result.material_summary:
        ws.append([s.material_id, s.material_name, s.gross_demand, s.on_hand,
                   s.on_order, s.net_demand, s.moq_display or "",
                   s.order_date.isoformat() if s.order_date else "无需申购·上批结余覆盖",
                   "预警" if s.shortage else "正常", s.carry_end, s.batch_count])
    ws2 = wb.create_sheet("滚存明细")
    ws2.append(["物料", "需求日期", "毛需求", "扣库存", "扣在途", "净需求",
                "结余抵扣", "新增缺口", "建议采购量", "期初结余", "期末结余",
                "批次", "建议下单日", "状态"])
    for d in result.details:
        if d.is_product:
            continue
        ws2.append([d.material_id,
                    d.demand_date.isoformat() if d.demand_date else "",
                    d.gross_demand, d.use_stock, d.use_transit, d.net_demand,
                    d.cover, d.gap, d.planned_order_qty, d.carry_before,
                    d.carry_after, d.batch_no,
                    d.order_date.isoformat() if d.order_date else "", d.buy_flag])
    out = os.path.join(HERE, "MC需求表_结果.xlsx")
    wb.save(out)
    print(f"[4/4] 已导出：{out}")
    print("=" * 60)
    print("完成。现在打开 GUI（双击 D:\\MC智能体启动器.vbs），点「计算」即可看到计算过程可视化。")


if __name__ == "__main__":
    main()
