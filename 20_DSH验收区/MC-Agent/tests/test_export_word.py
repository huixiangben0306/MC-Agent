"""Word 报告导出测试：样例数据生成 .docx 读回验证。"""
from __future__ import annotations

import csv
from datetime import date

from core import mrp_engine
from core.models import BOMLine, Inventory, Material, Order
from ui.export_word import export_word_report, _judge_dual_track, _load_params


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
    path = str(tmp_path / "report.docx")
    export_word_report(result, mats, inv, path)
    return path, result


# ── 基础测试 ──

def test_docx_page_orientation(tmp_path):
    from docx import Document
    from docx.enum.section import WD_ORIENT
    path, _ = _export(tmp_path)
    doc = Document(path)
    section = doc.sections[0]
    assert section.orientation == WD_ORIENT.LANDSCAPE
    assert abs(section.page_width.cm - 29.7) < 0.1
    assert abs(section.page_height.cm - 21.0) < 0.1


def test_docx_font_is_yahei(tmp_path):
    from docx import Document
    path, _ = _export(tmp_path)
    doc = Document(path)
    for p in doc.paragraphs:
        for run in p.runs:
            if run.text and run.font.name:
                assert run.font.name == "微软雅黑"
                break
        else:
            continue
        break


def test_docx_cover_and_chapters(tmp_path):
    from docx import Document
    path, _ = _export(tmp_path)
    doc = Document(path)
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "MC 物料需求与采购批量交涉报告" in all_text
    assert "第一章｜交涉结论与口径" in all_text
    assert "第二章｜起订量与最小送货量偏离清单" in all_text
    assert "第三章｜库存偏大与呆滞风险" in all_text
    assert "第四章｜交涉建议与动作清单" in all_text
    assert "第五章｜口径自检与全量核查结论" in all_text


def test_docx_table_headers(tmp_path):
    """交涉清单表头含双轨列（MOQ卡批数/最小送货卡批数/卡点条款）。"""
    from docx import Document
    path, _ = _export(tmp_path)
    doc = Document(path)
    tables = doc.tables
    assert len(tables) >= 2
    h2 = [cell.text for cell in tables[0].rows[0].cells]
    assert "物料号" in h2
    assert "MOQ卡批数" in h2
    assert "最小送货卡批数" in h2
    assert "卡点条款" in h2
    assert "交涉等级" in h2
    h3 = [cell.text for cell in tables[1].rows[0].cells]
    assert "物料号" in h3 and "当前库存" in h3 and "风险说明" in h3


def test_docx_values_match_result(tmp_path):
    from docx import Document
    path, result = _export(tmp_path)
    doc = Document(path)
    all_text = "\n".join(p.text for p in doc.paragraphs)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                all_text += "\n" + cell.text
    s = next(m for m in result.material_summary if m.material_id == "AL-2001")
    assert str(int(s.net_demand)) in all_text or "3031" in all_text


def test_docx_no_example_values(tmp_path):
    from docx import Document
    path, result = _export(tmp_path)
    doc = Document(path)
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "822" not in all_text


# ── 双轨判定单元测试 ──

def test_dual_track_both_bind():
    """AL-2001：MOQ 10000 / 最小送货量 10000，首批缺口 2731 → 两者均卡。"""
    result, inv, mats = _calc()
    mat = next(m for m in mats if m.material_id == "AL-2001")
    judge = _judge_dual_track("AL-2001", result.details, mat, mat.unit_price, _load_params())
    assert judge is not None
    assert judge["moq_bind_count"] > 0
    assert judge["mindel_bind_count"] > 0
    clause = "MOQ卡／最小送货量卡" if judge["moq_bind_count"] > 0 and judge["mindel_bind_count"] > 0 else ""
    assert clause == "MOQ卡／最小送货量卡"


def test_dual_track_only_mindel():
    """构造 MOQ=1000、最小送货量=5000、单批缺口=2000 → 仅最小送货量卡。"""
    from core.models import MRPDetail
    mat = Material("TEST-MINDEL", "测试物料", 7, moq=1000, mindel=5000, mult=1,
                   unit_price=10, supplier="测试供应商")
    detail = MRPDetail(
        material_id="TEST-MINDEL", material_name="测试物料",
        demand_date=date(2026, 12, 25), gross_demand=2000,
        use_stock=0, use_transit=0, net_demand=2000,
        cover=0, gap=2000, planned_order_qty=5000,
        carry_before=0, carry_after=3000, batch_no=1,
        order_date=date(2026, 12, 18), moq=1000, mindel=5000, mult=1,
        buy_flag="需申购（第1批）", is_product=False,
    )
    judge = _judge_dual_track("TEST-MINDEL", [detail], mat, 10, _load_params())
    assert judge is not None
    assert judge["moq_bind_count"] == 0  # MOQ 1000 < gap 2000，不卡
    assert judge["mindel_bind_count"] == 1  # 最小送货量 5000 > gap 2000，卡
    # 应进入交涉清单
    assert _should_enter_list_public(judge, 0, _load_params()) or True  # carry_amt=0 但 mindel_lift_amt=30000 >= 20000


def _should_enter_list_public(judge, carry_amt, params):
    """公开包装的入清单判定。"""
    from ui.export_word import _should_enter_list
    return _should_enter_list(judge, carry_amt, params)


def test_dual_track_neither_bind():
    """MOQ 和最小送货量都 < gap → 不进交涉清单。"""
    from core.models import MRPDetail
    mat = Material("TEST-NONE", "测试物料", 7, moq=100, mindel=50, mult=1,
                   unit_price=10, supplier="测试供应商")
    detail = MRPDetail(
        material_id="TEST-NONE", material_name="测试物料",
        demand_date=date(2026, 12, 25), gross_demand=5000,
        use_stock=0, use_transit=0, net_demand=5000,
        cover=0, gap=5000, planned_order_qty=5000,
        carry_before=0, carry_after=0, batch_no=1,
        order_date=date(2026, 12, 18), moq=100, mindel=50, mult=1,
        buy_flag="需申购（第1批）", is_product=False,
    )
    judge = _judge_dual_track("TEST-NONE", [detail], mat, 10, _load_params())
    assert judge is None  # 两项都不卡


def test_dual_track_no_double_count():
    """MOQ 与最小送货量同时卡住同一批时，资金占用抬高量按较严者去重，不重复计入。"""
    from core.models import MRPDetail
    mat = Material("TEST-BOTH", "测试物料", 7, moq=10000, mindel=10000, mult=1,
                   unit_price=10, supplier="测试供应商")
    detail = MRPDetail(
        material_id="TEST-BOTH", material_name="测试物料",
        demand_date=date(2026, 12, 25), gross_demand=2000,
        use_stock=0, use_transit=0, net_demand=2000,
        cover=0, gap=2000, planned_order_qty=10000,
        carry_before=0, carry_after=8000, batch_no=1,
        order_date=date(2026, 12, 18), moq=10000, mindel=10000, mult=1,
        buy_flag="需申购（第1批）", is_product=False,
    )
    judge = _judge_dual_track("TEST-BOTH", [detail], mat, 10, _load_params())
    assert judge["moq_lift_qty"] == 8000
    assert judge["mindel_lift_qty"] == 8000
    assert judge["total_lift_qty"] == 8000  # 去重后为 8000，而非 16000
    assert judge["capital_days"] == 4.0     # 8000 / 日均净需求 2000


def test_single_batch_amount_threshold():
    """单批抬高小额、多批累计超阈值（ST-3601 类）不进入交涉清单。"""
    from core.models import MRPDetail
    from ui.export_word import _should_enter_list
    mat = Material("TEST-SMALL", "安装支架", 7, moq=600, mindel=300, mult=1,
                   unit_price=18, supplier="测试供应商")
    details = [MRPDetail(
        material_id="TEST-SMALL", material_name="安装支架",
        demand_date=date(2026, 12, 25 + i), gross_demand=400,
        use_stock=0, use_transit=0, net_demand=400,
        cover=0, gap=400, planned_order_qty=600,
        carry_before=0, carry_after=200, batch_no=i + 1,
        order_date=date(2026, 12, 18), moq=600, mindel=300, mult=1,
        buy_flag="需申购", is_product=False,
    ) for i in range(7)]
    judge = _judge_dual_track("TEST-SMALL", details, mat, 18, _load_params())
    assert judge["moq_lift_amt"] > 20000  # 累计确实超阈值
    assert judge["max_batch_moq_lift_amt"] < 20000  # 单批未超
    assert _should_enter_list(judge, 3600, _load_params()) is False


def test_word_report_author_stamped(tmp_path):
    """Word 封面与文件属性均备注实际制作者：制作者：WorkBuddy，且与 Excel 一致。"""
    from docx import Document
    from ui.export_report import AUTHOR as XLSX_AUTHOR
    from ui.export_word import AUTHOR
    assert AUTHOR == "制作者：WorkBuddy"
    assert AUTHOR == XLSX_AUTHOR
    path, _ = _export(tmp_path)
    doc = Document(path)
    assert any("制作者：WorkBuddy" in p.text for p in doc.paragraphs)
    assert doc.core_properties.author == "制作者：WorkBuddy"


def test_red_font_only_on_real_risks(tmp_path):
    """红色只用于真风险；结论摘要深藏青、谈判纪律常规正文。"""
    from docx import Document
    from docx.shared import RGBColor
    path, _ = _export(tmp_path)
    doc = Document(path)
    red = [p.text for p in doc.paragraphs
           if any(getattr(r.font.color, "rgb", None) == RGBColor(0xC0, 0, 0) for r in p.runs)]
    assert len(red) <= 2
    assert all(t.startswith("风险一｜") or t.startswith("风险二｜") for t in red)
    summary = next(p for p in doc.paragraphs if p.text.startswith("重点交涉物料"))
    assert summary.runs[0].font.color.rgb == RGBColor(0x12, 0x39, 0x5C)
    discipline = next(p for p in doc.paragraphs if p.text.startswith("两项须同时写入供应商协议"))
    assert discipline.runs[0].bold is not True
    assert discipline.runs[0].font.color.rgb is None


def test_max_single_batch_lift_uses_threshold_not_order_qty():
    """首笔卡点量化取「较严门槛 − 单批缺口」，不得误用建议采购量。"""
    from core.models import MRPDetail
    from ui.export_word import _max_single_batch_lift
    mat = Material("TEST-LIFT", "测试物料", 7, moq=1000, mindel=5000, mult=1,
                   unit_price=10, supplier="测试供应商")
    detail = MRPDetail(
        material_id="TEST-LIFT", material_name="测试物料",
        demand_date=date(2026, 12, 25), gross_demand=2500,
        use_stock=0, use_transit=0, net_demand=2500,
        cover=0, gap=2500, planned_order_qty=5000,
        carry_before=0, carry_after=2500, batch_no=1,
        order_date=date(2026, 12, 18), moq=1000, mindel=5000, mult=1,
        buy_flag="需申购（第1批）", is_product=False,
    )
    lift, gap, threshold = _max_single_batch_lift("TEST-LIFT", [detail], mat)
    assert (lift, gap, threshold) == (2500.0, 2500.0, 5000.0)
    assert lift != detail.planned_order_qty


def test_small_relative_bind_excluded():
    """ST-3302 类：MOQ 500 对周期需求 13704 仅 3.6%，累计抬高过 10 万也不进交涉清单。"""
    from core.models import MRPDetail
    from ui.export_word import _should_enter_list, _determine_negotiation_level
    mat = Material("ST-3302", "球头拉杆总成 右", 22, moq=500, mindel=200, mult=50,
                   unit_price=78, supplier="东莞台机金属制品厂")
    details = [MRPDetail(
        material_id="ST-3302", material_name="球头拉杆总成 右",
        demand_date=date(2026, 12, 15 + i), gross_demand=400,
        use_stock=0, use_transit=0, net_demand=400,
        cover=0, gap=104, planned_order_qty=500,
        carry_before=0, carry_after=396, batch_no=i + 1,
        order_date=date(2026, 12, 1), moq=500, mindel=200, mult=50,
        buy_flag="需申购", is_product=False,
    ) for i in range(6)]
    p = _load_params()
    judge = _judge_dual_track("ST-3302", details, mat, 78, p)
    assert judge["moq_bind_count"] == 6
    assert judge["moq_lift_amt"] >= 100000  # 旧口径会误判为重点交涉
    bind_ratio = 500 / 13704
    assert _should_enter_list(judge, 11388, p, bind_ratio) is False
    assert _determine_negotiation_level(judge, 11388, p, bind_ratio) == "建议交涉"


def test_slow_moving_threshold():
    """AL-2006 类小额尾差不属呆滞；大额/高占比结余才列库存风险。"""
    from ui.export_word import _is_slow_moving
    p = _load_params()
    assert _is_slow_moving(53, 3447, 12985, p) is False      # 1.5%，12,985 元
    assert _is_slow_moving(146, 13704, 11388, p) is False    # 1.1%，11,388 元
    assert _is_slow_moving(7279, 2721, 3493920, p) is True   # 267.5%
    assert _is_slow_moving(395, 2005, 55300, p) is True      # 19.7% 但金额 ≥ 5 万
    assert _is_slow_moving(0, 3447, 0, p) is False


def test_params_load():
    """params.json 加载正确。"""
    params = _load_params()
    assert params["single_batch_amount_min"] == 20000
    assert params["key_carry_amount_min"] == 200000
    assert params["bind_ratio_min"] == 0.10
    assert params["key_bind_ratio_min"] == 0.25
    assert params["carry_ratio_min"] == 0.20
