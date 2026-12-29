"""生产计划表需求日期修复回归测试。

根因：mom_adapter.py 第 92 行取订单「需求交货日期」当 demand_date，
正确应为生产计划表「计划开工日期」。修复后优先取计划开工日，查不到才回退交货日。
"""
from __future__ import annotations

import os
from datetime import date

import pytest

from api import mom_adapter
from core import mrp_engine

MOM_DIR = r"D:\AI\MC-v1.0\00_共享基线\03_业务口径"


def _assess_risk(order_date, base_date):
    """交期风险评估（与 ui/export_report.py 一致）。"""
    if order_date is None:
        return "—"
    if order_date < base_date:
        return "已过点/加急"
    if order_date == base_date:
        return "当日下单"
    return "正常"


# ── 单元测试：缺表报错 ──

def test_missing_plan_file_raises():
    """母档文件夹缺少 04-生产计划表.xlsx 时，parse_all 抛出 FileNotFoundError。"""
    import tempfile
    tmp = tempfile.mkdtemp()
    for f in ("01-订单总表.xlsx", "02-实时原材料库存总表.xlsx",
              "03-物料采购交易属性表.xlsx"):
        open(os.path.join(tmp, f), "w").close()
    with pytest.raises(FileNotFoundError, match="04-生产计划表"):
        mom_adapter.parse_all(tmp)


# ── 单元测试：回退警告 ──

def test_fallback_warning(tmp_path):
    """订单在生产计划表中查不到时，due_date 回退交货日，warnings 含订单号。"""
    import openpyxl
    tmp = tmp_path
    # 造四个文件
    # 01-订单总表：含订单总表 sheet + BOM sheet
    wb1 = openpyxl.Workbook()
    ws = wb1.active
    ws.title = "订单总表"
    ws.append(["标题行", "", "", "", "", ""])
    ws.append(["说明行", "", "", "", "", ""])
    ws.append(["订单编号", "产品编码", "订单数量(台)", "需求交货日期", "客户名称", ""])
    ws.append(["SO-TEST-001", "P-TEST", 100, "2026-12-29", "客户A", ""])
    ws.append(["SO-TEST-002", "P-TEST", 50, "2026-12-30", "客户B", ""])
    bom_ws = wb1.create_sheet("BOM-2601")
    bom_ws.append(["标题行", "", "", ""])
    bom_ws.append(["说明行", "", "", ""])
    bom_ws.append(["物料编码", "单台用量", "", ""])
    bom_ws.append(["M-TEST", 1, "", ""])
    wb1.save(str(tmp / "01-订单总表.xlsx"))

    # 04-生产计划表：SO-TEST-002 有计划开工日，SO-TEST-001 没有
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "生产计划"
    ws2.append(["标题行", "", "", "", "", "", "", ""])
    ws2.append(["说明行", "", "", "", "", "", "", ""])
    ws2.append(["生产计划单号", "对应订单号", "客户名称", "产品编码",
                "产品名称", "计划生产数量(台)", "计划开工日期", "计划完工日期"])
    ws2.append(["MP-001", "SO-TEST-002", "客户B", "P-TEST",
                "产品", 50, "2026-11-14", "2026-11-20"])
    wb2.save(str(tmp / "04-生产计划表.xlsx"))

    # 02-库存
    wb3 = openpyxl.Workbook()
    ws3 = wb3.active
    ws3.title = "库存总表"
    ws3.append(["标题行", "", "", ""])
    ws3.append(["说明行", "", "", ""])
    ws3.append(["物料编码", "当前库存数量", "在途数量", "单位"])
    ws3.append(["M-TEST", 0, 0, "件"])
    wb3.save(str(tmp / "02-实时原材料库存总表.xlsx"))

    # 03-采购属性
    wb4 = openpyxl.Workbook()
    ws4 = wb4.active
    ws4.title = "采购交易属性"
    ws4.append(["标题行", "", "", "", "", "", "", "", "", ""])
    ws4.append(["说明行", "", "", "", "", "", "", "", "", ""])
    ws4.append(["物料编码", "物料名称", "采购周期(天)", "最低起订量MOQ",
                "最小送货量", "送货批量倍数", "单位", "类别", "供应商", "含税单价(元)"])
    ws4.append(["M-TEST", "测试物料", 30, 100, 50, 1, "件", "标件", "测试供应商", 180.5])
    wb4.save(str(tmp / "03-物料采购交易属性表.xlsx"))

    data = mom_adapter.parse_all(str(tmp))
    m = next(x for x in data["materials"] if x.material_id == "M-TEST")
    assert m.supplier == "测试供应商"
    assert m.unit_price == 180.5
    orders = data["orders"]
    # SO-TEST-001：回退交货日 2026-12-29
    o1 = next(o for o in orders if o.order_id == "SO-TEST-001")
    assert o1.due_date == date(2026, 12, 29)
    # SO-TEST-002：取计划开工日 2026-11-14
    o2 = next(o for o in orders if o.order_id == "SO-TEST-002")
    assert o2.due_date == date(2026, 11, 14)
    # warnings 含 SO-TEST-001
    assert any("SO-TEST-001" in w for w in data["warnings"])
    assert data["plan_count"] == 1


# ── R12：汇总伪键行 / AI生成尾注行过滤 ──

def test_summary_and_ai_rows_filtered(tmp_path):
    """04 表「汇总」伪键行（对应订单号=「共 30 个订单排入」）与「AI生成」行不进
    plan_by_order；02 表「汇总」伪行不进库存。书面口径：有效行=SO- 前缀 / 真实物料。"""
    import openpyxl
    tmp = tmp_path
    wb1 = openpyxl.Workbook()
    ws = wb1.active
    ws.title = "订单总表"
    ws.append(["标题行"])
    ws.append(["说明行"])
    ws.append(["订单编号", "产品编码", "订单数量(台)", "需求交货日期", "客户名称"])
    ws.append(["SO-T-001", "P-T", 10, "2026-12-01", "客户A"])
    ws.append(["SO-T-002", "P-T", 20, "2026-12-02", "客户B"])
    bom_ws = wb1.create_sheet("BOM-9001")
    bom_ws.append(["标题行"])
    bom_ws.append(["说明行"])
    bom_ws.append(["物料编码", "单台用量"])
    bom_ws.append(["M-T", 1])
    wb1.save(str(tmp / "01-订单总表.xlsx"))

    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "生产计划"
    ws2.append(["标题行"])
    ws2.append(["说明行"])
    ws2.append(["生产计划单号", "对应订单号", "客户名称", "产品编码",
                "产品名称", "计划生产数量(台)", "计划开工日期", "计划完工日期"])
    ws2.append(["MP-001", "SO-T-001", "客户A", "P-T", "产品", 10,
                "2026-11-01", "2026-11-10"])
    ws2.append(["MP-002", "SO-T-002", "客户B", "P-T", "产品", 20,
                "2026-11-05", "2026-11-15"])
    # 汇总伪键行：对应订单号列为汇总说明文本，带可解析日期（旧代码会误收）
    ws2.append(["汇总", "共 30 个订单排入", "", "", "", 40700,
                "2026-11-10", "2027-01-21"])
    # AI生成尾注行：订单号为空
    ws2.append(["AI生成", "", "", "", "", "", "", ""])
    wb2.save(str(tmp / "04-生产计划表.xlsx"))

    wb3 = openpyxl.Workbook()
    ws3 = wb3.active
    ws3.title = "库存总表"
    ws3.append(["标题行"])
    ws3.append(["说明行"])
    ws3.append(["物料编码", "当前库存数量", "在途数量", "单位"])
    ws3.append(["M-T", 5, 0, "件"])
    ws3.append(["汇总", "物料总数 1 种", "", ""])
    wb3.save(str(tmp / "02-实时原材料库存总表.xlsx"))

    wb4 = openpyxl.Workbook()
    ws4 = wb4.active
    ws4.title = "采购交易属性"
    ws4.append(["标题行"])
    ws4.append(["说明行"])
    ws4.append(["物料编码", "物料名称", "采购周期(天)", "最低起订量MOQ",
                "最小送货量", "送货批量倍数", "单位", "类别", "供应商", "含税单价(元)"])
    ws4.append(["M-T", "测试物料", 30, 100, 50, 1, "件", "标件", "供应商", 1.0])
    wb4.save(str(tmp / "03-物料采购交易属性表.xlsx"))

    data = mom_adapter.parse_all(str(tmp))
    assert data["plan_count"] == 2, f"plan_count={data['plan_count']}，期望 2（汇总/AI行被过滤）"
    assert len(data["inventory"]) == 1, "02 表汇总伪行应被过滤"
    assert data["inventory"][0].material_id == "M-T"


@pytest.mark.skipif(
    not os.path.isdir(MOM_DIR),
    reason=f"母档目录不存在：{MOM_DIR}",
)
def test_real_mom_r12_convergence():
    """共享基线母档严格口径：plan_count 收敛 30、库存收敛 55。"""
    data = mom_adapter.parse_all(MOM_DIR)
    assert data["plan_count"] == 30, f"plan_count={data['plan_count']}，期望 30"
    assert len(data["inventory"]) == 55, f"库存={len(data['inventory'])}，期望 55"


# ── 集成测试：真实母档回归基准 ──

@pytest.mark.skipif(
    not os.path.isdir(MOM_DIR),
    reason=f"母档目录不存在：{MOM_DIR}",
)
def test_real_mom_el4202_demand_date():
    """EL-4202 / SO-202611-009：需求日=2026-11-14（非交货日2026-12-29），下单日=2026-09-30。"""
    data = mom_adapter.parse_all(MOM_DIR)
    orders = {o.order_id: o for o in data["orders"]}
    o = orders["SO-202611-009"]
    assert o.due_date == date(2026, 11, 14), f"需求日={o.due_date}，期望 2026-11-14"

    result = mrp_engine.calculate_mrp(
        data["orders"], data["bom"], data["inventory"], data["materials"],
        today=date(2026, 10, 10),
    )
    el_rows = [d for d in result.details
               if d.material_id == "EL-4202" and not d.is_product]
    assert len(el_rows) > 0
    target = next(d for d in el_rows if "SO-202611-009" in d.sources)
    assert target.demand_date == date(2026, 11, 14)
    assert target.order_date == date(2026, 9, 30)
    risk_10 = _assess_risk(target.order_date, date(2026, 10, 10))
    risk_11 = _assess_risk(target.order_date, date(2026, 11, 13))
    assert risk_10 == "已过点/加急"
    assert risk_11 == "已过点/加急"


@pytest.mark.skipif(
    not os.path.isdir(MOM_DIR),
    reason=f"母档目录不存在：{MOM_DIR}",
)
def test_real_mom_al2005_demand_date():
    """AL-2005 / SO-202611-025：需求日=2026-11-10（非交货日2026-12-04）。"""
    data = mom_adapter.parse_all(MOM_DIR)
    orders = {o.order_id: o for o in data["orders"]}
    o = orders["SO-202611-025"]
    assert o.due_date == date(2026, 11, 10), f"需求日={o.due_date}，期望 2026-11-10"


@pytest.mark.skipif(
    not os.path.isdir(MOM_DIR),
    reason=f"母档目录不存在：{MOM_DIR}",
)
def test_real_mom_full_scan():
    """全量断言：30订单、822明细、最早需求日=2026-11-10、过点行数=49、RK-02=68行/41物料。"""
    data = mom_adapter.parse_all(MOM_DIR)
    assert len(data["orders"]) == 30
    assert data["plan_count"] == 30  # R12 严格口径

    result = mrp_engine.calculate_mrp(
        data["orders"], data["bom"], data["inventory"], data["materials"],
        today=date(2026, 10, 10),
    )
    n_details = len([d for d in result.details if not d.is_product])
    assert n_details == 822, f"明细行数={n_details}，期望 822"

    earliest = min(d.demand_date for d in result.details if not d.is_product)
    assert earliest == date(2026, 11, 10), f"最早需求日={earliest}"

    purchase_rows = [d for d in result.details
                     if not d.is_product and d.planned_order_qty > 0]
    overdue_11 = sum(
        1 for d in purchase_rows
        if _assess_risk(d.order_date, date(2026, 11, 13))
        in ("已过点/加急", "当日下单")
    )
    assert overdue_11 == 49, f"过点/当日行数={overdue_11}，期望 49"

    early_rows = [d for d in result.details
                  if not d.is_product and d.demand_date and d.demand_date < date(2026, 11, 13)]
    early_materials = len(set(d.material_id for d in early_rows))
    assert len(early_rows) == 68, f"早于11/13行数={len(early_rows)}，期望 68"
    assert early_materials == 41, f"物料种数={early_materials}，期望 41"
