# -*- coding: utf-8 -*-
"""生成『我的数据.xlsx』模板：一个工作簿四个 sheet，表头与 CSV 一致。"""
import os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "我的数据.xlsx")

SHEETS = {
    "订单": ["order_id", "product_id", "qty", "due_date", "customer"],
    "BOM": ["parent_id", "child_id", "qty_per", "scrap_rate"],
    "库存": ["material_id", "on_hand", "on_order", "safety_stock", "unit"],
    "采购属性": ["material_id", "name", "lead_time_days", "moq",
              "min_delivery", "mult", "scrap_rate", "unit", "category"],
}

# 每列填一个示例值，方便用户看懂格式（用户填自己的数据时删掉示例行即可）
SAMPLES = {
    "订单": ["SO-001", "P-AL", "2500", "2026-11-11", "客户A"],
    "BOM": ["P-AL", "AL-2001", "1", "0"],
    "库存": ["AL-2001", "2462", "307", "0", "件"],
    "采购属性": ["AL-2001", "转向器铝合金壳体", "25", "10000", "10000", "50", "0", "件", "铸件"],
}

wb = Workbook()
wb.remove(wb.active)
head_fill = PatternFill("solid", fgColor="0EA5E9")
head_font = Font(color="FFFFFF", bold=True)
for name, headers in SHEETS.items():
    ws = wb.create_sheet(name)
    ws.append(headers)
    for c in ws[1]:
        c.fill = head_fill
        c.font = head_font
        c.alignment = Alignment(horizontal="center")
    ws.append(SAMPLES[name])
    for i, h in enumerate(headers, 1):
        ws.column_dimensions[chr(64 + i)].width = max(12, len(h) + 4)
    ws.freeze_panes = "A2"

# 说明 sheet
info = wb.create_sheet("填写说明", 0)
lines = [
    ["MC 智能体 · 数据填写说明"],
    [""],
    ["用法：填好下面四个 sheet，删掉示例行，保存。然后双击『一键导入计算.bat』，输入 yes 即可。"],
    ["脚本会自动读取本文件（优先于同目录的 CSV），完成清库→导入→计算→导出。"],
    [""],
    ["订单", "order_id=订单号(唯一)  product_id=产品编码(对应BOM父项)  qty=数量  due_date=需求日期(YYYY-MM-DD)  customer=客户(可空)"],
    ["BOM", "parent_id=父项  child_id=子项  qty_per=单套用量  scrap_rate=损耗率(小数,可空=0)；多层级靠子项又作为另一行父项体现"],
    ["库存", "material_id=物料编码  on_hand=在库  on_order=在途/在制(可空=0)  safety_stock=安全库存(可空=0)  unit=单位"],
    ["采购属性", "material_id=物料编码  name=名称  lead_time_days=提前期(天)  moq=最小起订量  min_delivery=最小送货量  mult=包装倍数  scrap_rate=损耗率  unit=单位  category=类别"],
    [""],
    ["口径：MOQ/最小送货量是每次下单下限，不按需求日重复适用；前批多买按需求日滚存抵扣。"],
    ["注意：导入是 upsert 不清库；一键脚本已内置清库，直接用脚本即可，勿在 GUI 里重复导入。"],
]
for r in lines:
    info.append(r)
info["A1"].font = Font(bold=True, size=14)
info.column_dimensions["A"].width = 16
info.column_dimensions["B"].width = 110
for row in info.iter_rows(min_row=5, max_row=8):
    for c in row:
        c.alignment = Alignment(wrap_text=True, vertical="top")

wb.save(OUT)
print("SAVED", OUT, os.path.getsize(OUT))
