"""MRP 确定性引擎测试：批量结余滚存口径 + 回归基准 + 四项自检。"""
from __future__ import annotations

from datetime import date

from core import mrp_engine
from core.models import BOMLine, Inventory, Material, Order
from rules.config import Rules


def _orders():
    return [
        Order("SO-001", "P-100", 100, date(2026, 12, 25), "客户A"),
        Order("SO-002", "P-100", 50, date(2026, 12, 28), "客户B"),
    ]


def _bom():
    return [
        BOMLine("P-100", "M-100", 2, 0.05),
        BOMLine("P-100", "M-200", 1),
        BOMLine("M-100", "M-300", 4),
    ]


def test_gross_demand_per_material_per_date():
    """毛需求按（物料 × 需求日期）聚合，不再跨日期合并。"""
    demands = mrp_engine.explode_orders(_orders(), _bom(), date(2026, 12, 20))
    m100 = {d["demand_date"]: d["gross"] for d in demands["M-100"]}
    assert m100[date(2026, 12, 25)] == 210.0   # 100×2×1.05
    assert m100[date(2026, 12, 28)] == 105.0   # 50×2×1.05
    assert len(demands["M-100"]) == 2  # 两个需求日分开列示
    m300 = {d["demand_date"]: d["gross"] for d in demands["M-300"]}
    assert m300[date(2026, 12, 25)] == 840.0  # 210×4


# ---------------- 回归基准（用户指定，必须逐行过） ----------------

def _al2001():
    """AL-2001 转向器铝合金壳体：MOQ/最小送货 10,000，净需求 3,031 → 建议 10,000。"""
    orders = [
        Order("SO-A1", "P-AL", 2500, date(2026, 11, 11)),
        Order("SO-A2", "P-AL", 3000, date(2026, 11, 24)),
        Order("SO-A3", "P-AL", 300, date(2026, 12, 21)),
    ]
    bom = [BOMLine("P-AL", "AL-2001", 1)]
    inv = [Inventory("AL-2001", 2462, 307, 0, "件")]
    mats = [Material("AL-2001", "转向器壳体", 25, moq=10000, mindel=10000, mult=50)]
    return mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 11, 10))


def test_regression_al2001():
    result = _al2001()
    rows = [r for r in result.details if r.material_id == "AL-2001"]
    assert len(rows) == 3
    # 需求日升序：11-11 / 11-24 / 12-21
    assert [str(r.demand_date) for r in rows] == [
        "2026-11-11", "2026-11-24", "2026-12-21"]
    # 净需求 = 毛需求 − 扣库存 − 扣在途：0 / 2731 / 300，合计 3031
    assert [r.net_demand for r in rows] == [0.0, 2731.0, 300.0]
    # 滚存：首笔 10,000 下单，期末结余 7,269；末批由结余覆盖（cover=300）
    assert [r.planned_order_qty for r in rows] == [0.0, 10000.0, 0.0]
    assert [r.carry_after for r in rows] == [0.0, 7269.0, 6969.0]
    assert rows[2].buy_flag == "无需申购·上批结余覆盖"
    assert rows[1].buy_flag == "需申购（第1批）"
    # 汇总：建议采购量 10,000（不是旧算法的 20,000），1 张采购单
    s = next(m for m in result.material_summary if m.material_id == "AL-2001")
    assert s.planned_order_qty == 10000.0
    assert s.batch_count == 1
    assert s.net_demand == 3031.0


def test_regression_el4003():
    """EL-4003 EPS 助力电机：MOQ/最小送货 10,000，净需求 2,721 → 建议 10,000。"""
    orders = [
        Order("SO-E1", "P-EL", 500, date(2026, 11, 11)),
        Order("SO-E2", "P-EL", 2500, date(2026, 11, 14)),
        Order("SO-E3", "P-EL", 400, date(2026, 11, 22)),
        Order("SO-E4", "P-EL", 800, date(2026, 11, 25)),
        Order("SO-E5", "P-EL", 400, date(2026, 11, 28)),
        Order("SO-E6", "P-EL", 500, date(2026, 12, 1)),
    ]
    bom = [BOMLine("P-EL", "EL-4003", 1)]
    inv = [Inventory("EL-4003", 428, 1951, 0, "件")]
    mats = [Material("EL-4003", "EPS助力电机", 40, moq=10000, mindel=10000)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 11, 10))
    rows = [r for r in result.details if r.material_id == "EL-4003"]
    assert [r.planned_order_qty for r in rows] == [0.0, 10000.0, 0.0, 0.0, 0.0, 0.0]
    assert [r.carry_after for r in rows] == [0.0, 9379.0, 8979.0, 8179.0, 7779.0, 7279.0]
    assert sum(r.net_demand for r in rows) == 2721.0
    s = next(m for m in result.material_summary if m.material_id == "EL-4003")
    assert s.planned_order_qty == 10000.0  # 不是 50,000
    assert s.batch_count == 1


def test_old_algorithm_would_double_moq():
    """反例自检：现实现 AL-2001 合计 10,000；按日重复取整的旧口径会重复触发 MOQ。"""
    rows = [r for r in _al2001().details if r.material_id == "AL-2001"]
    assert sum(r.planned_order_qty for r in rows) == 10000.0
    # 错误用法（按物料×日期逐行调用 lot_sizing）：每行都从满额库存重新起算，
    # 净需求合计塌陷（库存被重复抵扣）——这是调用契约禁止的模式
    wrong_net = sum(
        mrp_engine.lot_sizing("AL-2001", [{"demand_date": d, "gross": g, "sources": [], "level": 1}],
                              2462, 307, 10000, 10000, 50, 25)[0].net_demand
        for d, g in [(date(2026, 11, 11), 2500), (date(2026, 11, 24), 3000), (date(2026, 12, 21), 300)]
    )
    assert wrong_net < 3031  # 正确净需求合计 3,031；偏小即库存被重复抵扣


# ---------------- 四项自检等式 ----------------

def test_verify_equations_all_pass():
    """全量核查：净需求等式 / 结余平衡 / 抵扣合法性 / 逐期供给覆盖 全部为空。"""
    result = _al2001()
    issues = mrp_engine.verify_mrp(result)
    assert all(not v for v in issues.values()), issues
    orders = [
        Order("SO-X1", "P-X", 100, date(2026, 12, 1)),
        Order("SO-X2", "P-X", 200, date(2026, 12, 10)),
    ]
    bom = [BOMLine("P-X", "M-X", 1)]
    inv = [Inventory("M-X", 50, 0, 0)]
    mats = [Material("M-X", "X件", 5, moq=100)]
    result_x = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 11, 1))
    issues_x = mrp_engine.verify_mrp(result_x)
    assert all(not v for v in issues_x.values()), issues_x


# ---------------- 滚存场景 ----------------

def test_carryover_covers_later_batch():
    """前批多买量覆盖后批：MOQ 250 > 净需求 100，首笔多买 150 结余覆盖次批。"""
    orders = [
        Order("SO-C1", "P-C", 100, date(2026, 12, 1)),
        Order("SO-C2", "P-C", 100, date(2026, 12, 15)),
        Order("SO-C3", "P-C", 100, date(2026, 12, 29)),
    ]
    bom = [BOMLine("P-C", "M-C", 1)]
    inv = [Inventory("M-C", 0, 0, 0)]
    mats = [Material("M-C", "C件", 5, moq=250)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 11, 1))
    rows = [r for r in result.details if r.material_id == "M-C"]
    # 首批：net=100，缺口 100 → sug=max(100,250)=250；结余 150
    assert rows[0].planned_order_qty == 250.0 and rows[0].batch_no == 1
    # 次批：net=100，结余覆盖 100 → 无需申购
    assert rows[1].planned_order_qty == 0.0 and rows[1].cover == 100.0
    assert "上批结余覆盖" in rows[1].buy_flag
    # 三批：结余剩 50 覆盖 50，缺口 50 → 再触发一次（第 2 批）
    assert rows[2].planned_order_qty == 250.0 and rows[2].batch_no == 2
    # 汇总：两张采购单共 500，覆盖三个需求日
    s = next(m for m in result.material_summary if m.material_id == "M-C")
    assert s.planned_order_qty == 500.0
    assert s.batch_count == 2


def test_carryover_exhausted_triggers_new_lot():
    """结余真实耗尽后再次下单（第二次采购批次）。"""
    orders = [
        Order("SO-D1", "P-D", 100, date(2026, 12, 1)),
        Order("SO-D2", "P-D", 100, date(2026, 12, 15)),
        Order("SO-D3", "P-D", 100, date(2026, 12, 29)),
    ]
    bom = [BOMLine("P-D", "M-D", 1)]
    inv = [Inventory("M-D", 0, 0, 0)]
    mats = [Material("M-D", "D件", 5, moq=150)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 11, 1))
    rows = [r for r in result.details if r.material_id == "M-D"]
    assert rows[0].planned_order_qty == 150.0 and rows[0].batch_no == 1
    assert rows[1].planned_order_qty == 150.0 and rows[1].batch_no == 2  # 结余 50 耗尽再下单
    assert rows[2].planned_order_qty == 0.0                              # 末批被结余覆盖
    s = next(m for m in result.material_summary if m.material_id == "M-D")
    assert s.batch_count == 2


def test_net_demand_deducts_stock_transit_safety():
    """净需求 = 毛需求 − 可用库存 − 在途（安全库存先扣可用）。"""
    orders = [Order("SO-S", "P-S", 100, date(2026, 12, 25))]
    bom = [BOMLine("P-S", "M-S", 1)]
    inv = [Inventory("M-S", 60, 20, 10)]  # 可用 = 60−10 = 50
    mats = [Material("M-S", "S件", 5)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 12, 20))
    row = next(r for r in result.details if r.material_id == "M-S")
    assert row.use_stock == 50.0        # 只扣到可用量为止
    assert row.use_transit == 20.0
    assert row.net_demand == 30.0       # 100 − 50 − 20


def test_shortage_detection():
    """缺料：触发下单且下单日已过 → shortage=True + 逾期天数。"""
    orders = [Order("SO-5", "P-5", 10, date(2026, 12, 22))]
    bom = [BOMLine("P-5", "M-5", 1)]
    inv = [Inventory("M-5", 0, 0, 0)]
    mats = [Material("M-5", "传感器", 10)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 12, 20))
    row = next(r for r in result.details if r.material_id == "M-5")
    assert row.shortage is True and row.shortage_days == 8
    shortages = mrp_engine.get_shortage_list(result)
    assert shortages[0].material_id == "M-5"


def test_product_excluded_from_purchase():
    """订单根产品（MPS 层）不进采购/缺料清单。"""
    orders = [Order("SO-6", "P-6", 10, date(2026, 12, 25))]
    bom = [BOMLine("P-6", "M-6", 1)]
    inv = [Inventory("M-6", 0, 0, 0)]
    mats = [Material("M-6", "子件", 5)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 12, 20))
    assert result.purchase_count == 1          # 只有 M-6
    assert all(s.material_id != "P-6" for s in result.material_summary)
    purchases = mrp_engine.get_purchase_suggestions(result)
    assert purchases[0].material_id == "M-6"


def test_cyclic_bom_safe():
    """环状 BOM 不死循环。"""
    orders = [Order("SO-7", "P-7", 10, date(2026, 12, 25))]
    bom = [BOMLine("P-7", "M-7", 1), BOMLine("M-7", "P-7", 1)]
    inv = [Inventory("M-7", 0, 0, 0)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, [], today=date(2026, 12, 20))
    assert any(r.material_id == "M-7" for r in result.details)


def test_material_trace():
    """物料追溯：找到消耗该物料的订单与路径。"""
    trace = mrp_engine.get_material_trace("M-300", _orders(), _bom())
    assert len(trace["consumed_by_orders"]) == 2
    assert trace["direct_parents"][0]["parent_id"] == "M-100"


def test_purchase_ordering_by_order_date():
    """采购建议按最早下单日升序。"""
    orders = [
        Order("SO-101", "P-900", 10, date(2026, 12, 22)),
        Order("SO-102", "P-901", 10, date(2026, 12, 30)),
    ]
    bom = [BOMLine("P-900", "M-900", 1), BOMLine("P-901", "M-901", 1)]
    inv = [Inventory("M-900", 0, 0, 0), Inventory("M-901", 0, 0, 0)]
    mats = [Material("M-900", "A件", 10), Material("M-901", "B件", 2)]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 12, 20))
    purchases = mrp_engine.get_purchase_suggestions(result)
    assert purchases[0].material_id == "M-900"  # 下单日更早（12-12）的排最前
    assert purchases[1].material_id == "M-901"


def test_default_rules_fallback():
    """物料无采购属性时回退 rules 默认值。"""
    orders = [Order("SO-8", "P-8", 10, date(2026, 12, 25))]
    bom = [BOMLine("P-8", "M-8", 1)]
    inv = [Inventory("M-8", 0, 0, 0)]
    mats: list[Material] = []
    rules = Rules(default_safety_stock=5, default_lead_time_days=3, default_moq=100)
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, rules=rules,
                                      today=date(2026, 12, 20))
    row = next(r for r in result.details if r.material_id == "M-8")
    assert row.moq == 100.0
    assert row.planned_order_qty == 100.0       # max(10, 100)
    assert row.order_date == date(2026, 12, 22)


def test_full_scan_all_materials():
    """全量核查：多种物料混合数据，四项自检全过 + 修正前后对照可生成。"""
    orders = [
        Order("SO-F1", "P-F", 2500, date(2026, 11, 11)),
        Order("SO-F2", "P-F", 3000, date(2026, 11, 24)),
        Order("SO-F3", "P-F", 300, date(2026, 12, 21)),
        Order("SO-F4", "P-G", 500, date(2026, 11, 11)),
        Order("SO-F5", "P-G", 2500, date(2026, 11, 14)),
        Order("SO-F6", "P-G", 400, date(2026, 11, 22)),
        Order("SO-F7", "P-H", 30, date(2026, 12, 5)),
    ]
    bom = [
        BOMLine("P-F", "AL-2001", 1),
        BOMLine("P-G", "EL-4003", 1),
        BOMLine("P-H", "M-H", 1),
    ]
    inv = [
        Inventory("AL-2001", 2462, 307, 0),
        Inventory("EL-4003", 428, 1951, 0),
        Inventory("M-H", 0, 0, 0),
    ]
    mats = [
        Material("AL-2001", "转向器壳体", 25, moq=10000, mindel=10000, mult=50),
        Material("EL-4003", "EPS助力电机", 40, moq=10000, mindel=10000),
        Material("M-H", "H件", 7, moq=500),
    ]
    result = mrp_engine.calculate_mrp(orders, bom, inv, mats, today=date(2026, 11, 10))
    # 全量自检：全部物料、全部明细行
    issues = mrp_engine.verify_mrp(result)
    assert all(not v for v in issues.values()), issues
    # 修正对照：AL/EL 各 10,000（旧口径 20,000/50,000），M-H MOQ 500 强制取整
    by_id = {s.material_id: s for s in result.material_summary}
    assert by_id["AL-2001"].planned_order_qty == 10000.0
    assert by_id["EL-4003"].planned_order_qty == 10000.0
    assert by_id["M-H"].planned_order_qty == 500.0     # max(30, MOQ 500)
    assert by_id["M-H"].moq == 500.0
    # 期末结余：AL 6,969 / EL 8,979（三订单口径）/ M-H 470
    assert by_id["AL-2001"].carry_end == 6969.0
    assert by_id["EL-4003"].carry_end == 8979.0
    assert by_id["M-H"].carry_end == 470.0

