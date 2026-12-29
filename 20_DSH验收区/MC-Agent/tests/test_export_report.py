"""5-sheet Excel 导出测试：用样例数据生成报告，验证 sheet 结构与关键值。"""
from __future__ import annotations

import csv
from datetime import date

from core import mrp_engine
from core.models import BOMLine, Inventory, Material, Order
from ui.export_report import export_excel, _compute_old_algorithm, _assess_risk


def _load_samples():
    base = "database/samples"
    orders = [Order(r["order_id"], r["product_id"], float(r["qty"]),
                    date.fromisoformat(r["due_date"][:10]), r.get("customer", ""))
              for r in csv.DictReader(open(f"{base}/orders.csv", encoding="utf-8-sig"))]
    bom = [BOMLine(r["parent_id"], r["child_id"], float(r["qty_per"]),
                   float(r.get("scrap_rate") or 0))
           for r in csv.DictReader(open(f"{base}/bom_lines.csv", encoding="utf-8-sig"))]
    inv = [Inventory(r["material_id"], float(r["on_hand"]),
                     float(r.get("on_order") or 0), float(r.get("safety_stock") or 0),
                     r.get("unit", ""))
           for r in csv.DictReader(open(f"{base}/inventory.csv", encoding="utf-8-sig"))]
    mats = [Material(r["material_id"], r.get("name", ""),
                     int(r.get("lead_time_days") or 0), float(r.get("moq") or 0),
                     float(r.get("min_delivery") or 0), float(r.get("mult") or 1),
                     float(r.get("scrap_rate") or 0), r.get("unit", ""),
                     r.get("category", ""), r.get("supplier", ""),
                     float(r.get("unit_price") or 0))
            for r in csv.DictReader(open(f"{base}/materials.csv", encoding="utf-8-sig"))]
    return orders, bom, inv, mats


def _calc():
    orders, bom, inv, mats = _load_samples()
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 12, 20))
    return result, inv, mats


def _export(tmp_path):
    result, inv, mats = _calc()
    orders, _, _, _ = _load_samples()
    path = str(tmp_path / "report.xlsx")
    export_excel(result, orders, mats, inv, path)
    return path, result


def test_export_creates_5_sheets(tmp_path):
    """导出文件含 5 个 sheet，名称正确。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    wb = load_workbook(path)
    assert wb.sheetnames == [
        "汇总与口径", "物料需求计划表", "物料汇总对照", "需申购清单", "异常与风险清单"
    ]


def test_sheet1_has_core_results(tmp_path):
    """Sheet1 含 21 行核心结果 + R1-R9 规则 + A1-A11 假设 + 四项自检。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    ws = load_workbook(path)["汇总与口径"]
    assert ws["A1"].value is not None
    assert "一、核心结果" in str(ws["A2"].value)
    assert ws["A4"].value == "订单总数"
    assert "二、计算口径与规则" in str(ws["A25"].value)
    assert ws["A27"].value == "R1 毛需求"
    assert ws["A35"].value == "R9 结余池化"
    assert "三、待我确认的假设" in str(ws["A36"].value)
    assert ws["A38"].value == "A1"
    assert ws["A48"].value == "A11"
    assert "四、四项自检" in str(ws["A49"].value)
    assert ws["A51"].value is not None
    assert ws["A55"].value is not None


def test_sheet2_columns_and_data(tmp_path):
    """Sheet2 有 27 列，数据行数 = 非产品明细行数。"""
    from openpyxl import load_workbook
    path, result = _export(tmp_path)
    ws = load_workbook(path)["物料需求计划表"]
    assert ws.max_column == 27
    n_details = len([d for d in result.details if not d.is_product])
    assert ws.max_row == n_details + 1
    assert ws.cell(2, 2).value is not None
    assert ws.cell(2, 5).value is not None
    assert str(ws.cell(2, 26).value).startswith("=")
    assert str(ws.cell(2, 27).value).startswith("=")


def test_sheet3_old_vs_new(tmp_path):
    """Sheet3 含修正前后对照值：AL-2001 修正前 20,000 → 修正后 10,000。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    ws = load_workbook(path)["物料汇总对照"]
    assert ws.max_column == 26
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 2).value == "AL-2001":
            assert ws.cell(r, 11).value == 20000
            assert ws.cell(r, 12).value == 10000
            assert ws.cell(r, 13).value == 10000
            assert "已修正" in str(ws.cell(r, 25).value)
            break
    else:
        raise AssertionError("AL-2001 not found")


def test_sheet4_only_purchase_rows(tmp_path):
    """Sheet4 仅含 sug>0 的行。"""
    from openpyxl import load_workbook
    path, result = _export(tmp_path)
    ws = load_workbook(path)["需申购清单"]
    purchase_count = sum(1 for d in result.details
                        if not d.is_product and d.planned_order_qty > 0)
    assert ws.max_row == purchase_count + 1
    for r in range(2, ws.max_row + 1):
        assert ws.cell(r, 11).value > 0


def test_sheet5_has_16_risks(tmp_path):
    """Sheet5 含 16 条风险（RK-01 到 RK-16）。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    ws = load_workbook(path)["异常与风险清单"]
    assert ws.max_row == 18
    assert ws.cell(3, 1).value == "RK-01"
    assert ws.cell(18, 1).value == "RK-16"


def test_old_algorithm_computation():
    """修正前算法：AL-2001 旧口径 20,000（2 批），EL-4003 旧口径 50,000（5 批）。"""
    result, inv, _ = _calc()
    old = _compute_old_algorithm(result, inv)
    assert old["AL-2001"]["old_sug"] == 20000
    assert old["AL-2001"]["old_batches"] == 2
    assert old["EL-4003"]["old_sug"] == 50000
    assert old["EL-4003"]["old_batches"] == 5


def test_risk_assessment():
    """交期风险评估函数。"""
    assert _assess_risk(None, date(2026, 10, 10)) == "—"
    assert _assess_risk(date(2026, 10, 9), date(2026, 10, 10)) == "已过点/加急"
    assert _assess_risk(date(2026, 10, 10), date(2026, 10, 10)) == "当日下单"
    assert _assess_risk(date(2026, 10, 11), date(2026, 10, 10)) == "正常"


def test_styles_freeze_panes_and_filter(tmp_path):
    """5 个 sheet 的冻结窗格与自动筛选。"""
    from openpyxl import load_workbook
    path, result = _export(tmp_path)
    wb = load_workbook(path)
    # 冻结窗格
    assert wb["汇总与口径"].freeze_panes == "A2"
    assert wb["物料需求计划表"].freeze_panes == "O2"
    assert wb["物料汇总对照"].freeze_panes == "C2"
    assert wb["需申购清单"].freeze_panes == "D2"
    assert wb["异常与风险清单"].freeze_panes == "A3"
    # 自动筛选（按实际数据行数，不写死）
    n_s2 = len([d for d in result.details if not d.is_product])
    assert wb["物料需求计划表"].auto_filter.ref == f"A1:AA{n_s2 + 1}"
    assert wb["物料汇总对照"].auto_filter.ref == f"A1:Z{len(result.material_summary) + 1}"
    n_purchase = sum(1 for d in result.details
                     if not d.is_product and d.planned_order_qty > 0)
    assert wb["需申购清单"].auto_filter.ref == f"A1:U{n_purchase + 1}"
    assert wb["异常与风险清单"].auto_filter.ref == "A2:F18"


def test_styles_header_font_fill(tmp_path):
    """表头：填充 FF4472C4、等线 12pt 粗体白字。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    wb = load_workbook(path)
    # Sheet2 表头 A1
    ws2 = wb["物料需求计划表"]
    cell = ws2.cell(1, 1)
    assert cell.font.name == "等线"
    assert cell.font.size == 12
    assert cell.font.bold is True
    assert cell.font.color.rgb in ("FFFFFFFF", "00FFFFFF")
    # 填充色（openpyxl 可能读为 00FF4472C4 或 FF4472C4）
    fill_rgb = cell.fill.start_color.rgb
    assert "4472C4" in str(fill_rgb), f"fill_rgb={fill_rgb}"
    # Sheet1 标题 A1
    ws1 = wb["汇总与口径"]
    title_cell = ws1["A1"]
    assert title_cell.font.name == "等线"
    assert title_cell.font.size == 16
    assert title_cell.font.bold is True
    assert "2F5597" in str(title_cell.fill.start_color.rgb)


def test_styles_column_widths(tmp_path):
    """Sheet2 C 列列宽 = 39.6。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    wb = load_workbook(path)
    ws2 = wb["物料需求计划表"]
    assert ws2.column_dimensions["C"].width == 39.6
    # Sheet1 列宽
    ws1 = wb["汇总与口径"]
    assert ws1.column_dimensions["A"].width == 41.6
    assert ws1.column_dimensions["D"].width == 58.6


def test_styles_data_font(tmp_path):
    """数据行字体：等线 10.5pt。"""
    from openpyxl import load_workbook
    path, _ = _export(tmp_path)
    wb = load_workbook(path)
    ws2 = wb["物料需求计划表"]
    cell = ws2.cell(2, 2)  # 数据行
    assert cell.font.name == "等线"
    assert cell.font.size == 10.5


def test_author_stamped_on_all_outputs(tmp_path):
    """所有表格输出备注作者：Sheet1 作者行 + 5 个 sheet 页脚 + 工作簿属性。"""
    from openpyxl import load_workbook
    from ui.export_report import AUTHOR
    path, _ = _export(tmp_path)
    wb = load_workbook(path)
    assert AUTHOR == "制作者：WorkBuddy"
    assert wb.properties.creator == "制作者：WorkBuddy"
    assert any(str(c.value or "") == AUTHOR for row in wb["汇总与口径"].iter_rows() for c in row)
    for ws in wb.worksheets:
        assert AUTHOR in (ws.oddFooter.left.text or ""), ws.title
