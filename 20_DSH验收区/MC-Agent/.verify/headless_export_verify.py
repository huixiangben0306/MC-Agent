# -*- coding: utf-8 -*-
"""无头交付验收（C9 / DSH T1）：真实母档导入 → MRP → 5-sheet Excel + Word 交涉报告逐项核查。

判据（与 DSH 阶段 0 复核报告 T1 及四锚点口径一致）：
  1. 母档 = 00_共享基线\\03_业务口径 四张真实 Excel（R12 严格口径：订单 30 / plan_count 30 / 库存 55）
  2. 四项自检全 0（净需求等式 / 结余平衡 / 抵扣合法性 / 逐期供给覆盖）
  3. 回归基准：AL-2001、EL-4003 单批建议量各 10,000（批量结余滚存口径）
  4. 需求日口径：SO-202611-009 → 2026-11-14（计划开工日期）；最早需求日 = 2026-11-10
  5. 5-sheet《希望格式》：sheet 名序正确，Sheet2 非产品明细 = 822 行（用户实核基准）
  6. Word 交涉报告：产出成功，作者署名「制作者：WorkBuddy」（封面文本 + 文件属性），
     报告正文含 10,000 建议量数值
不碰仓库 database/mc_agent.db（独立临时库）；红线文件（export_report/export_word/core）只调用不修改。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api import service
from database import repository
from ui.export_report import export_excel
from ui.export_word import export_word_report

MOM_DIR = r"D:\AI\MC-v1.0\00_共享基线\03_业务口径"
TMP = os.path.join(tempfile.gettempdir(), "mc_verify_headless.db")
XLSX = os.path.join(tempfile.gettempdir(), "mc_verify_headless_导出.xlsx")
DOCX = os.path.join(tempfile.gettempdir(), "mc_verify_headless_交涉报告.docx")

checks: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    checks.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}")


if os.path.exists(TMP):
    os.remove(TMP)

print("== 1. import_mom_dir（共享基线母档） ==")
r = service.import_mom_dir(MOM_DIR, db_path=TMP)
counts = r["counts"]
print("counts:", counts, "| plan_count:", r["plan_count"],
      "| warnings:", len(r["warnings"]), "条")
check("订单=30", counts.get("orders") == 30, f"orders={counts.get('orders')}")
check("plan_count=30（R12）", r["plan_count"] == 30, f"plan_count={r['plan_count']}")
check("库存=55（R12）", counts.get("inventory") == 55,
      f"inventory={counts.get('inventory')}")

print("== 2. 四项自检 ==")
verify = r["verify"]
norm = {k: (len(v) if isinstance(v, list) else v) for k, v in verify.items()}
print("verify:", norm)
check("四项自检全 0", all(v == 0 for v in norm.values()) and len(norm) == 4,
      str(norm))

print("== 3. 计算结果锚点 ==")
result = service.calculate_mrp(db_path=TMP)
sug = {}
for d in result.details:
    if not d.is_product and d.planned_order_qty > 0:
        sug.setdefault(d.material_id, set()).add(d.planned_order_qty)
check("AL-2001 单批 10,000", sug.get("AL-2001") == {10000.0},
      f"AL-2001={sorted(sug.get('AL-2001', []))}")
check("EL-4003 单批 10,000", sug.get("EL-4003") == {10000.0},
      f"EL-4003={sorted(sug.get('EL-4003', []))}")

orders = repository.load_orders(TMP)
o = next((x for x in orders if x.order_id == "SO-202611-009"), None)
check("SO-202611-009 需求日=2026-11-14",
      o is not None and o.due_date.isoformat() == "2026-11-14",
      f"due_date={o.due_date if o else 'NOT FOUND'}")

from datetime import date
earliest = min(d.demand_date for d in result.details
               if not d.is_product and d.demand_date)
check("最早需求日=2026-11-10", earliest == date(2026, 11, 10), f"earliest={earliest}")

n_details = len([d for d in result.details if not d.is_product])
check("非产品明细=822 行", n_details == 822, f"details={n_details}")

print("== 4. 5-sheet Excel 导出核查 ==")
materials = repository.load_materials(TMP)
inventory = repository.load_inventory(TMP)
export_excel(result, orders, materials, inventory, XLSX)
from openpyxl import load_workbook
wb = load_workbook(XLSX, read_only=True)
expect = ["汇总与口径", "物料需求计划表", "物料汇总对照", "需申购清单", "异常与风险清单"]
check("5 sheet 名序正确", wb.sheetnames == expect, str(wb.sheetnames))
ws2 = wb["物料需求计划表"]
rows2 = [row for row in ws2.iter_rows(values_only=True)
         if any(v is not None and str(v).strip() != "" for v in row)]
# Sheet2 结构（export_report._write_sheet2）：第 1 行表头，数据行=非产品明细逐行
data2 = len(rows2) - 1  # 表头行
print(f"  物料需求计划表: 非空行 {len(rows2)}（含表头）")
check("Sheet2 数据行=822", data2 == 822, f"data_rows={data2}")
wb.close()

print("== 5. Word 交涉报告核查 ==")
export_word_report(result, materials, inventory, DOCX)
check("Word 产出成功", os.path.isfile(DOCX) and os.path.getsize(DOCX) > 10000,
      f"{os.path.getsize(DOCX)} bytes")
from docx import Document
doc = Document(DOCX)
props_author = str(doc.core_properties.author or "")
body = "\n".join(p.text for p in doc.paragraphs)
for tb in doc.tables:
    for row in tb.rows:
        body += "\n" + " | ".join(c.text for c in row.cells)
check("封面署名=制作者：WorkBuddy", "制作者：WorkBuddy" in body,
      f"props.author={props_author!r}")
check("文件属性 author 同步", props_author == "制作者：WorkBuddy",
      f"props.author={props_author!r}")
has_10k = ("10,000" in body) or ("10000" in body)
check("报告含 10,000 建议量数值", has_10k, "AL-2001/EL-4003 批量基准")

print("== RESULT ==")
fails = [c for c in checks if not c[1]]
print("ALL_EXPORT_CHECKS_OK" if not fails else f"FAILED {len(fails)}: {[c[0] for c in fails]}")
sys.exit(0 if not fails else 1)
