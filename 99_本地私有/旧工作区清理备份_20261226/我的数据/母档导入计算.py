"""母档适配器：把桌面「MC智能体测试母档」四张真实业务 Excel
转成引擎标准四表 -> 备份库 -> 清库导入 -> 计算 -> 导出需求表。

用法：
  python 母档导入计算.py

母档目录（可改 MOM_DIR）：
  C:/Users/xiaod/Desktop/MC智能体测试母档
    01-订单总表.xlsx       -> 订单 + 10个BOM sheet
    02-实时原材料库存总表.xlsx -> 库存
    03-物料采购交易属性表.xlsx -> 采购属性
    04-生产计划表.xlsx      -> 仅供参照，引擎暂不用

输出：同目录 母档_MC需求表.xlsx（两个 sheet：MC需求表 + 滚存明细）
备份：database/mc_agent.db.bak_母档导入前
"""
import os
import sys
import csv
import shutil
from datetime import datetime, date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from openpyxl import load_workbook
from api import service
from core.models import Order, BOMLine, Inventory, Material

MOM_DIR = "C:/Users/xiaod/Desktop/MC智能体测试母档"
DB = os.path.join(ROOT, "database", "mc_agent.db")
F_ORDER = os.path.join(MOM_DIR, "01-订单总表.xlsx")
F_INV = os.path.join(MOM_DIR, "02-实时原材料库存总表.xlsx")
F_PUR = os.path.join(MOM_DIR, "03-物料采购交易属性表.xlsx")
OUT = os.path.join(HERE, "母档_MC需求表.xlsx")


def sheet_rows(path, sheet, header_row):
    """读指定 sheet，header_row(0-based) 为表头行，返回 dict 列表（跳过空行/合计行）。"""
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb[sheet]
    raw = list(ws.iter_rows(values_only=True))
    wb.close()
    hdr = [str(h).strip() if h is not None else "" for h in raw[header_row]]
    out = []
    for r in raw[header_row + 1:]:
        if all(v is None or str(v).strip() == "" for v in r):
            continue
        d = {hdr[i]: r[i] for i in range(len(hdr)) if i < len(r)}
        out.append(d)
    return out


def to_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v).strip()[:10])


def num(v, default=0.0):
    """母档含「不限量」「/」等文本占位，非数字一律按默认值处理。"""
    if v is None or str(v).strip() == "":
        return default
    try:
        return float(str(v).strip().replace(",", ""))
    except (ValueError, TypeError):
        return default


def parse_orders():
    rows = sheet_rows(F_ORDER, "订单总表", 2)
    out = []
    for r in rows:
        oid = str(r.get("订单编号") or "").strip()
        # 过滤标题/合计/AI生成尾行：订单编号必须像 SO-xxx
        if not oid.upper().startswith("SO-"):
            continue
        out.append(Order(
            order_id=oid,
            product_id=str(r.get("产品编码") or "").strip(),
            qty=num(r.get("订单数量(台)")),
            due_date=to_date(r.get("需求交货日期")),
            customer=str(r.get("客户名称") or "").strip(),
        ))
    return out


def parse_bom():
    wb = load_workbook(F_ORDER, data_only=True, read_only=True)
    bom_sheets = [s for s in wb.sheetnames if s.startswith("BOM-")]
    wb.close()
    out = []
    for sh in bom_sheets:
        product = "DM-EPS-" + sh.split("-")[-1]
        for r in sheet_rows(F_ORDER, sh, 2):
            child = str(r.get("物料编码") or "").strip()
            if not child or child.upper().startswith("AI"):
                continue
            out.append(BOMLine(
                parent_id=product,
                child_id=child,
                qty_per=num(r.get("单台用量"), 1.0),
                scrap_rate=0.0,  # 规则8：损耗率=0
            ))
    return out


def parse_inventory():
    rows = sheet_rows(F_INV, "库存总表", 2)
    out = []
    for r in rows:
        mid = str(r.get("物料编码") or "").strip()
        if not mid or mid.upper().startswith("AI"):
            continue
        out.append(Inventory(
            material_id=mid,
            on_hand=num(r.get("当前库存数量")),
            on_order=num(r.get("在途数量")),
            safety_stock=0.0,  # 规则8：安全库存=0
            unit=str(r.get("单位") or "").strip(),
        ))
    return out


def parse_materials():
    rows = sheet_rows(F_PUR, "采购交易属性", 2)
    out = []
    for r in rows:
        mid = str(r.get("物料编码") or "").strip()
        if not mid or mid.upper().startswith("AI"):
            continue
        out.append(Material(
            material_id=mid,
            name=str(r.get("物料名称") or "").strip(),
            lead_time_days=int(num(r.get("采购周期(天)"))),
            moq=num(r.get("最低起订量MOQ")),
            mindel=num(r.get("最小送货量")),
            mult=num(r.get("送货批量倍数"), 1.0) or 1.0,
            scrap_rate=0.0,  # 规则8：损耗率=0
            unit=str(r.get("单位") or "件").strip(),
            category=str(r.get("类别") or "").strip(),
        ))
    return out


def backup_db():
    if os.path.exists(DB):
        bak = DB + ".bak_母档导入前"
        shutil.copy2(DB, bak)
        print("[备份] 数据库已备份 ->", bak)
    else:
        print("[备份] 无现有数据库，跳过")


def clear_db():
    import sqlite3
    conn = sqlite3.connect(DB)
    for t in ["orders", "bom_lines", "inventory", "materials", "calculation_history"]:
        try:
            conn.execute(f"DELETE FROM {t}")
        except Exception:
            pass
    conn.commit()
    conn.close()


def export(result):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "MC需求表"
    cols = ["物料编码", "物料名称", "毛需求", "在库", "在途/在制", "可用", "净需求",
            "建议采购量", "MOQ显示", "下单批次", "最早建议下单日", "期末结余", "缺料", "申购标记"]
    ws.append(cols)
    for s in result.material_summary:
        ws.append([
            s.material_id, s.material_name, s.gross_demand, s.on_hand, s.on_order,
            s.available, s.net_demand, s.planned_order_qty, s.moq_display,
            s.batch_count, s.order_date.isoformat() if s.order_date else "",
            s.carry_end, "是" if s.shortage else "", s.buy_flag,
        ])
    # 滚存明细（按物料×需求日）
    ws2 = wb.create_sheet("滚存明细")
    ws2.append(["物料编码", "物料名称", "需求日期", "毛需求", "扣在库", "扣在途", "净需求",
                "上批结余抵扣", "本批新增缺口", "建议采购量", "期初结余", "期末结余",
                "采购批次", "建议下单日", "申购标记"])
    for d in result.details:
        ws2.append([
            d.material_id, d.material_name,
            d.demand_date.isoformat() if d.demand_date else "",
            d.gross_demand, d.use_stock, d.use_transit, d.net_demand,
            d.cover, d.gap, d.planned_order_qty, d.carry_before, d.carry_after,
            d.batch_no, d.order_date.isoformat() if d.order_date else "", d.buy_flag,
        ])
    wb.save(OUT)
    print("[导出]", OUT)


def main():
    print("=" * 60)
    print("母档适配器 -> MC智能体")
    print("=" * 60)
    print("[读母档] 订单/BOM/库存/采购属性 ...")
    orders = parse_orders()
    bom = parse_bom()
    inv = parse_inventory()
    mats = parse_materials()
    print(f"  订单 {len(orders)} 行, BOM {len(bom)} 行, 库存 {len(inv)} 行, 采购属性 {len(mats)} 行")

    # 引用完整性自检
    pids = {o.product_id for o in orders}
    bom_parents = {b.parent_id for b in bom}
    missing_bom = sorted(pids - bom_parents)
    mids = {m.material_id for m in mats}
    bom_children = {b.child_id for b in bom}
    missing_mat = sorted(bom_children - mids)
    missing_inv = sorted(bom_children - {i.material_id for i in inv})
    print("[自检] 缺BOM的产品:", missing_bom or "无")
    print("[自检] BOM物料缺采购属性:", missing_mat or "无")
    print("[自检] BOM物料缺库存:", missing_inv or "无")

    ans = input("确认清库并导入以上母档数据？输入 yes 继续：").strip().lower()
    if ans != "yes":
        print("已取消，未改动数据库。")
        return

    backup_db()
    clear_db()
    service.import_orders(orders)
    service.import_bom(bom)
    service.import_inventory(inv)
    service.import_materials(mats)
    print("[导入] 完成")

    r = service.calculate_mrp()
    print("[计算] 订单=%d 物料=%d 缺料=%d 采购建议=%d" % (
        r.order_count, r.material_count, r.shortage_count, r.purchase_count))
    print("[核查] AL-2001 / EL-4003 建议下单量:")
    for s in r.material_summary:
        if s.material_id in ("AL-2001", "EL-4003"):
            print("  ", s.material_id, "建议下单=", s.planned_order_qty)
    export(r)
    print("=" * 60)
    print("完成。打开界面点「计算」即可看 BOM 树 + 五步计算链。")


if __name__ == "__main__":
    main()
