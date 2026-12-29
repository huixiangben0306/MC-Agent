"""样例数据测试：database/samples/ 四张 CSV → 引擎计算 → 回归值断言。

同时覆盖滚存场景：AL-2001 / EL-4003 多需求日 + MOQ 10,000，
前批多买量覆盖后批（供 Excel 对数验收）。
"""
from __future__ import annotations

import csv
from datetime import date

from core import mrp_engine
from core.models import BOMLine, Inventory, Material, Order


def _rows(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _load_samples():
    base = "database/samples"
    orders = [Order(r["order_id"], r["product_id"], float(r["qty"]),
                    date.fromisoformat(r["due_date"][:10]), r.get("customer", ""))
              for r in _rows(f"{base}/orders.csv")]
    bom = [BOMLine(r["parent_id"], r["child_id"], float(r["qty_per"]),
                   float(r.get("scrap_rate") or 0))
           for r in _rows(f"{base}/bom_lines.csv")]
    inv = [Inventory(r["material_id"], float(r["on_hand"]),
                     float(r.get("on_order") or 0), float(r.get("safety_stock") or 0),
                     r.get("unit", ""))
           for r in _rows(f"{base}/inventory.csv")]
    mats = [Material(r["material_id"], r.get("name", ""),
                     int(r.get("lead_time_days") or 0), float(r.get("moq") or 0),
                     float(r.get("min_delivery") or 0), float(r.get("mult") or 1),
                     float(r.get("scrap_rate") or 0), r.get("unit", ""),
                     r.get("category", ""))
            for r in _rows(f"{base}/materials.csv")]
    return orders, bom, inv, mats


def _calculate(today=date(2026, 12, 20)):
    orders, bom, inv, mats = _load_samples()
    return mrp_engine.calculate_mrp(orders, bom, inv, mats, today=today)


def test_samples_parse():
    orders, bom, inv, mats = _load_samples()
    assert len(orders) == 10
    assert len(bom) == 4
    assert len(inv) == 4
    assert len(mats) == 4
    assert mats[0].moq == 10000 and mats[0].mindel == 10000 and mats[0].mult == 50


def test_samples_al2001_carryover():
    """AL-2001：三个需求日，MOQ 10,000 → 首笔 10,000，末批上批结余覆盖。"""
    result = _calculate()
    rows = [r for r in result.details if r.material_id == "AL-2001"]
    assert [r.planned_order_qty for r in rows] == [0.0, 10000.0, 0.0]
    assert rows[2].buy_flag == "无需申购·上批结余覆盖"
    s = next(m for m in result.material_summary if m.material_id == "AL-2001")
    assert s.planned_order_qty == 10000.0
    assert s.net_demand == 3031.0


def test_samples_el4003_carryover():
    """EL-4003：六个需求日，MOQ 10,000 → 一笔 10,000 覆盖全部。"""
    result = _calculate()
    rows = [r for r in result.details if r.material_id == "EL-4003"]
    assert sum(r.planned_order_qty for r in rows) == 10000.0
    assert sum(1 for r in rows if r.planned_order_qty > 0) == 1
    s = next(m for m in result.material_summary if m.material_id == "EL-4003")
    assert s.net_demand == 2721.0


def test_samples_m1001_moq_rounding():
    """M-1001：毛需求 12,000，可用 4,500 → 净 7,500，MOQ 5,000/倍数 5,000 → 10,000。"""
    result = _calculate()
    s = next(m for m in result.material_summary if m.material_id == "M-1001")
    assert s.gross_demand == 12000.0
    assert s.net_demand == 7500.0
    assert s.planned_order_qty == 10000.0
    assert s.moq_display == "5000→10000"


def test_samples_full_verify():
    """全量核查：样例数据四项自检全过。"""
    result = _calculate()
    issues = mrp_engine.verify_mrp(result)
    assert all(not v for v in issues.values()), issues


def test_samples_report_table(capsys):
    """输出修正前后对照表（供交付报告引用）。"""
    result = _calculate()
    lines = ["物料净需求新建议旧口径批次期末结余结论"]
    for s in result.material_summary:
        old = sum(max(d.net_demand, s.moq) for d in result.details
                  if d.material_id == s.material_id and not d.is_product and d.gap > 0)
        concl = ("已修正" if s.planned_order_qty < old
                 else "无重复触发" if s.planned_order_qty == old else "无跨期问题")
        lines.append(f"{s.material_id} 净{s.net_demand:.0f} 新{s.planned_order_qty:.0f} "
                     f"旧{old:.0f} 批{s.batch_count} 结余{s.carry_end:.0f} {concl}")
    print("\n".join(lines))
    assert len(lines) == 5
