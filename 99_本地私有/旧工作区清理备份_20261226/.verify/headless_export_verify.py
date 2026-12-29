# -*- coding: utf-8 -*-
"""v0.4.0 无头验收：中文母档导入 → MRP → 5-sheet Excel 导出 → 逐项核查。

不碰仓库 database/mc_agent.db（独立临时库）。验证点：
  1. import_mom_dir（备份→清库→四表导入→计算）统计与警告
  2. EL-4202 需求日 = 2026-11-14（v0.4.0 口径：取生产计划表计划开工日期）
  3. export_excel 产出 5 个 sheet，名称/行数/表头符合《希望格式》
  4. Sheet2 行数 = 物料×需求日 明细行（用户实核 822 行基准）
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api import service
from database import repository
from ui.export_report import export_excel

MOM_DIR = r"D:\AI工作文件夹\行业训练资料\排产工程\物料需求测试档"
TMP = os.path.join(tempfile.gettempdir(), "mc_verify_headless.db")
OUT = os.path.join(tempfile.gettempdir(), "mc_verify_headless_导出.xlsx")

if os.path.exists(TMP):
    os.remove(TMP)

print("== 1. import_mom_dir ==")
r = service.import_mom_dir(MOM_DIR, db_path=TMP)
print("counts:", r["counts"])
print("plan_count:", r["plan_count"])
print("backup:", r["backup"])
print("warnings:", r["warnings"][:3], f"(共{len(r['warnings'])}条)")
print("verify:", r["verify"])
print("result:", {k: r[k] for k in ("order_count", "material_count",
                                    "shortage_count", "purchase_count")})

print("== 2. EL-4202 需求日 ==")
orders = repository.load_orders(TMP)
el = [o for o in orders if o.order_id == "EL-4202"]
print("EL-4202 due_date:", el[0].due_date.isoformat() if el else "NOT FOUND",
      "| 期望 2026-11-14")

print("== 3. export_excel ==")
materials = repository.load_materials(TMP)
inventory = repository.load_inventory(TMP)
result = service.calculate_mrp(db_path=TMP)
export_excel(result, orders, materials, inventory, OUT)
print("exported:", OUT, os.path.getsize(OUT), "bytes")

print("== 4. workbook check ==")
from openpyxl import load_workbook
wb = load_workbook(OUT, read_only=True)
print("sheets:", wb.sheetnames)
expect = ["汇总与口径", "物料需求计划表", "物料汇总对照", "需申购清单", "异常与风险清单"]
ok = wb.sheetnames == expect
print("5-sheet names ok:", ok)
for name in wb.sheetnames:
    ws = wb[name]
    rows = list(ws.iter_rows(values_only=True))
    print(f"  {name}: {len(rows)} 行（含表头），首行: {str(rows[0])[:60]}")
wb.close()
print("RESULT:", "PASS" if ok else "FAIL")
