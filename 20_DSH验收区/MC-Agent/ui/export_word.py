"""MOQ / 结余交涉 Word 报告生成。

数据全部来自 core 计算结果（result.material_summary / result.details / result.verify），
禁止在报告生成层重算 MRP 数量、禁止大模型参与数值。

双轨口径：MOQ（下单门槛）与最小送货量（收货下限）是两个独立商务条款，
分别判定、分别列示、分别提出交涉主张，禁止合并为单一门槛。

排版规范：A4 横向、微软雅黑、冷色商务风、5 章结构。
"""
from __future__ import annotations

import json
import os
from datetime import date

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

# ── 颜色常量 ──
_C_DARK_BLUE = RGBColor(0x12, 0x39, 0x5C)
_C_RED = RGBColor(0xC0, 0x00, 0x00)
_C_GRAY = RGBColor(0x5A, 0x6B, 0x7B)
_C_BLACK = RGBColor(0x00, 0x00, 0x00)
_C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_C_SUB_BLUE = RGBColor(0x1F, 0x5C, 0x8B)

_FONT_NAME = "微软雅黑"
_VERSION = "v0.7.1"

# 作者署名（所有报告与表格输出统一备注，用户 2026-12-24 指定为实际制作者）
AUTHOR = "制作者：WorkBuddy"

_PARAMS_PATH = os.path.join(os.path.dirname(__file__), "..", "rules", "params.json")


def _load_params() -> dict:
    """读 rules/params.json 的 negotiation_thresholds。"""
    default = {
        "single_batch_amount_min": 20000,
        "carry_amount_min": 50000,
        "key_carry_amount_min": 200000,
        "key_repeat_batches": 3,
        "key_repeat_amount_min": 100000,
        "capital_days_min": 30,
        "bind_ratio_min": 0.10,
        "key_bind_ratio_min": 0.25,
        "carry_ratio_min": 0.20,
    }
    if os.path.exists(_PARAMS_PATH):
        try:
            with open(_PARAMS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            default.update(data.get("negotiation_thresholds", {}))
        except (OSError, json.JSONDecodeError):
            pass
    return default


# ── 双轨判定核心函数 ──

def _judge_dual_track(material_id, details, mat, price: float, params: dict) -> dict | None:
    """对单个物料执行双轨约束性判定。

    返回 dict 或 None（两项bind_count都为0，不进交涉清单）。
    """
    mat_details = [d for d in details
                   if d.material_id == material_id and not d.is_product and d.gap > 0]

    if not mat_details:
        return None

    moq = mat.moq if mat else 0
    mindel = mat.mindel if mat else 0

    # 双轨独立统计
    moq_bind_count = 0
    mindel_bind_count = 0
    moq_lift_qty = 0.0
    mindel_lift_qty = 0.0

    for d in mat_details:
        gap = d.gap
        if moq > gap:
            moq_bind_count += 1
            moq_lift_qty += max(moq - gap, 0)
        if mindel > gap:
            mindel_bind_count += 1
            mindel_lift_qty += max(mindel - gap, 0)

    if moq_bind_count == 0 and mindel_bind_count == 0:
        return None  # 两项都不卡，不进交涉清单

    # 代价量化
    moq_lift_amt = moq_lift_qty * price
    mindel_lift_amt = mindel_lift_qty * price

    # 提前占用天数 = (moq_lift_qty + mindel_lift_qty) ÷ 日均净需求（去重后抬高量）
    # 日均净需求 = 总净需求 / 需求天数跨度
    net_dates = [d.demand_date for d in mat_details if d.demand_date]
    total_net = sum(d.net_demand for d in mat_details)
    if net_dates and len(net_dates) > 1:
        span_days = (max(net_dates) - min(net_dates)).days
        daily_net = total_net / max(span_days, 1)
    else:
        daily_net = total_net  # 单批时日均=总净需求

    # 资金占用按每批真实多买量去重：同一批同时被 MOQ 与最小送货量卡住时，
    # 实际采购量由两者中较严者决定，不可把两轨抬高量相加重复计入。
    total_lift_qty = sum(
        max(max(moq, mindel) - d.gap, 0.0)
        for d in mat_details
        if moq > d.gap or mindel > d.gap
    )
    capital_days = total_lift_qty / daily_net if daily_net > 0 else 0

    return {
        "moq_bind_count": moq_bind_count,
        "mindel_bind_count": mindel_bind_count,
        "moq_lift_qty": moq_lift_qty,
        "mindel_lift_qty": mindel_lift_qty,
        "moq_lift_amt": moq_lift_amt,
        "mindel_lift_amt": mindel_lift_amt,
        "max_batch_moq_lift_amt": max((max(moq - d.gap, 0.0) * price for d in mat_details), default=0.0),
        "max_batch_mindel_lift_amt": max((max(mindel - d.gap, 0.0) * price for d in mat_details), default=0.0),
        "total_lift_qty": total_lift_qty,
        "capital_days": capital_days,
    }


def _is_slow_moving(carry_end: float, net_demand: float, carry_amt: float,
                    params: dict) -> bool:
    """是否构成库存偏大/呆滞风险：期末结余占比或金额达门槛。

    批量倍数取整形成的小额尾差在下期期初自动抵扣，不列为呆滞风险。
    """
    if carry_end <= 0:
        return False
    ratio = carry_end / net_demand if net_demand > 0 else 0.0
    return ratio >= params["carry_ratio_min"] or carry_amt >= params["carry_amount_min"]


def _max_single_batch_lift(material_id, details, mat) -> tuple[float, float, float]:
    """按双轨较严者取单批最大被迫多采量：(抬高件数, 单批缺口, 较严门槛)。

    风险量化基准必须是「门槛 − 单批缺口」，不得误用建议采购量（建议采购量还
    包含批量倍数向上取整等非卡点因素）。
    """
    threshold = max(mat.moq, mat.mindel) if mat else 0.0
    best = (0.0, 0.0, 0.0)
    for d in details:
        if d.material_id != material_id or d.is_product or d.gap <= 0:
            continue
        if threshold <= d.gap:
            continue
        lift_qty = threshold - d.gap
        if lift_qty > best[0]:
            best = (lift_qty, d.gap, threshold)
    return best


def _determine_negotiation_level(judge: dict, carry_amt: float, params: dict,
                                 bind_ratio: float = 0.0) -> str:
    """判定交涉等级：重点交涉 / 建议交涉。

    bind_ratio = max(MOQ, 最小送货量) / 本期净需求，用于约束「小额门槛因拆批细
    被累计金额误推上重点」的假阳性；未提供比值时跳过该项检查。
    """
    key = params
    # 重点交涉条件一：期末结余金额达重点门槛（绝对资金占压）
    if carry_amt >= key["key_carry_amount_min"]:
        return "重点交涉"
    # 重点交涉条件二：重复卡批 + 相对规模达门槛（条款对本期需求确有实质约束）
    if (judge["moq_bind_count"] + judge["mindel_bind_count"]) >= key["key_repeat_batches"] \
            and max(judge["moq_lift_amt"], judge["mindel_lift_amt"]) >= key["key_repeat_amount_min"] \
            and bind_ratio >= key["key_bind_ratio_min"]:
        return "重点交涉"
    return "建议交涉"


def _determine_bind_clause(judge: dict) -> str:
    """判定卡点条款。"""
    clauses = []
    if judge["moq_bind_count"] > 0:
        clauses.append("MOQ卡")
    if judge["mindel_bind_count"] > 0:
        clauses.append("最小送货量卡")
    return "／".join(clauses) if clauses else "无卡点"


def _should_enter_list(judge: dict, carry_amt: float, params: dict,
                       bind_ratio: float = 0.0) -> bool:
    """是否进入交涉清单。

    bind_ratio = max(MOQ, 最小送货量) / 本期净需求；低于 bind_ratio_min 时
    说明条款相对本期需求极小，属计划合并可内部消解，不进入供应商条款交涉清单。
    """
    k = params
    if bind_ratio > 0 and bind_ratio < k["bind_ratio_min"]:
        return False
    if judge["max_batch_moq_lift_amt"] >= k["single_batch_amount_min"]:
        return True
    if judge["max_batch_mindel_lift_amt"] >= k["single_batch_amount_min"]:
        return True
    if carry_amt >= k["carry_amount_min"]:
        return True
    if judge["capital_days"] >= k["capital_days_min"]:
        return True
    return False


# ── 排版辅助函数 ──

def _set_cell_shading(cell, color_hex: str):
    shading = cell._element.get_or_add_tcPr()
    shd = shading.makeelement(qn("w:shd"), {
        qn("w:fill"): color_hex, qn("w:val"): "clear",
    })
    shading.append(shd)


def _set_cell_borders(cell, sz: int = 4):
    tc = cell._element
    tcPr = tc.get_or_add_tcPr()
    borders = tcPr.makeelement(qn("w:tcBorders"), {})
    for edge in ("top", "left", "bottom", "right"):
        b = borders.makeelement(qn(f"w:{edge}"), {
            qn("w:val"): "single", qn("w:sz"): str(sz), qn("w:color"): "666666",
        })
        borders.append(b)
    tcPr.append(borders)


def _set_run_font(run, size: float, bold: bool = False, color=None):
    run.font.name = _FONT_NAME
    run.font.size = Pt(size)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = rPr.makeelement(qn("w:rFonts"), {})
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), _FONT_NAME)


def _add_heading(doc, text, size, color, bold=True, align=WD_ALIGN_PARAGRAPH.LEFT):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    _set_run_font(run, size, bold, color)
    return p


def _add_body(doc, text, size=10.5, bold=False, color=None, space_after=4):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.3
    run = p.add_run(text)
    _set_run_font(run, size, bold, color)
    return p


def _add_table(doc, headers, rows, col_widths, highlight_rows=None, align_map=None):
    highlight_rows = highlight_rows or set()
    align_map = align_map or {}
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c, h in enumerate(headers):
        cell = table.cell(0, c)
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(str(h))
        _set_run_font(run, 9, bold=True, color=_C_WHITE)
        _set_cell_shading(cell, "12395C")
        _set_cell_borders(cell)
        cell.width = Cm(col_widths[c])
    for r_idx, row_data in enumerate(rows):
        for c_idx, val in enumerate(row_data):
            cell = table.cell(r_idx + 1, c_idx)
            cell.text = ""
            p = cell.paragraphs[0]
            if align_map.get(c_idx) == "right":
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            elif align_map.get(c_idx) == "center":
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            run = p.add_run(str(val))
            _set_run_font(run, 9, bold=False)
            _set_cell_borders(cell)
            cell.width = Cm(col_widths[c_idx])
            if r_idx in highlight_rows:
                _set_cell_shading(cell, "FFF2CC")
    doc.add_paragraph()
    return table


def _setup_page(doc):
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width = Cm(29.7)
    section.page_height = Cm(21.0)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.header_distance = Cm(1.27)
    section.footer_distance = Cm(1.27)


# ── 主入口 ──

def export_word_report(result, materials, inventory, path: str) -> str:
    doc = Document()
    _setup_page(doc)

    mat_lookup = {m.material_id: m for m in materials}
    inv_lookup = {i.material_id: i for i in inventory}
    params = _load_params()

    summaries = result.material_summary
    details = result.details

    # ── 封面 ──
    for _ in range(6):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p.add_run("MC 物料需求与采购批量交涉报告"), 26, bold=True, color=_C_DARK_BLUE)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p.add_run("—— MOQ／最小送货量偏离与期末结余分析 ——"), 13, color=_C_GRAY)
    doc.add_paragraph()
    today_str = date.today().strftime("%Y年%m月%d日")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p.add_run(f"版本 {_VERSION}  |  生成日期 {today_str}  |  数据来源：core 确定性引擎"), 9, color=_C_GRAY)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(60)
    _set_run_font(p.add_run(AUTHOR), 11)
    doc.add_page_break()

    # ── 第一章｜交涉结论与口径 ──
    _add_heading(doc, "第一章｜交涉结论与口径", 15, _C_DARK_BLUE)

    # 双轨判定所有物料
    negotiation_items = []  # (s, mat, judge, carry_amt, level, clause)
    for s in summaries:
        mat = mat_lookup.get(s.material_id)
        if not mat or s.net_demand <= 0:
            continue
        judge = _judge_dual_track(s.material_id, details, mat, mat.unit_price, params)
        if judge is None:
            continue
        carry_amt = s.carry_end * mat.unit_price
        bind_ratio = max(mat.moq, mat.mindel) / s.net_demand if s.net_demand > 0 else 0.0
        if not _should_enter_list(judge, carry_amt, params, bind_ratio):
            continue
        level = _determine_negotiation_level(judge, carry_amt, params, bind_ratio)
        clause = _determine_bind_clause(judge)
        negotiation_items.append((s, mat, judge, carry_amt, level, clause))

    key_count = sum(1 for _, _, _, _, lv, _ in negotiation_items if lv == "重点交涉")
    total_carry = sum(ca for _, _, _, ca, _, _ in negotiation_items)
    max_lift = max((max(j["moq_lift_amt"], j["mindel_lift_amt"])
                    for _, _, j, _, _, _ in negotiation_items), default=0)

    # 结论摘要用深藏青加粗，不与风险同级标红；明确标注统计范围与双轨不叠加口径
    _add_body(doc,
              f"重点交涉物料 {key_count} 种（共 {len(negotiation_items)} 种进入交涉清单），"
              f"交涉清单 {len(negotiation_items)} 种物料期末结余金额合计 {total_carry:,.0f} 元，"
              f"最大单轨抬高金额 {max_lift:,.0f} 元"
              f"（MOQ 与最小送货量同值时两轨不叠加）。"
              f"MOQ（下单门槛）与最小送货量（收货下限）为两个独立商务条款，分别判定、分别列示、"
              f"分别提出交涉主张，不得合并为单一门槛。",
              size=10.5, bold=True, color=_C_DARK_BLUE)

    _add_body(doc,
              "口径规则：MOQ卡批数 = 满足 MOQ > 单批缺口的批次数；最小送货量卡批数 = 满足最小送货量 > 单批缺口的批次数。"
              "MOQ抬高金额 = Σ max(MOQ − 缺口, 0) × 含税单价；最小送货量抬高金额同理。"
              f"结余金额 = 期末结余 × 含税单价。相对规模门槛：max(MOQ, 最小送货量) / 本期净需求 < {params['bind_ratio_min'] * 100:.0f}% "
              f"不进交涉清单，重点交涉重复卡批另需 ≥ {params['key_bind_ratio_min'] * 100:.0f}%；"
              "数值全部联动 core 确定性引擎，报告不重算。",
              size=10.5, color=_C_GRAY)

    # ── 第二章｜起订量与最小送货量偏离清单 ──
    _add_heading(doc, "第二章｜起订量与最小送货量偏离清单", 15, _C_DARK_BLUE)

    headers2 = ["物料号", "品名规格", "供应商", "净需求", "MOQ", "最小送货量",
                "批量倍数", "建议采购量", "MOQ卡批数", "最小送货卡批数",
                "卡点条款", "MOQ抬高金额(元)", "最小送货抬高金额(元)",
                "结余金额(元)", "交涉等级"]
    widths2 = [2.0, 3.8, 3.2, 1.8, 1.8, 1.8, 1.5, 2.0, 1.5, 1.7, 2.0, 2.2, 2.4, 2.2, 1.8]
    align2 = {3: "right", 4: "right", 5: "right", 6: "right", 7: "right",
              8: "right", 9: "right", 11: "right", 12: "right", 13: "right"}

    # 按 MOQ抬高金额+最小送货抬高金额 降序
    negotiation_items.sort(key=lambda x: -(x[2]["moq_lift_amt"] + x[2]["mindel_lift_amt"]))

    rows2 = []
    highlight2 = set()
    for idx, (s, mat, judge, carry_amt, level, clause) in enumerate(negotiation_items):
        rows2.append([
            s.material_id, s.material_name, mat.supplier,
            f"{s.net_demand:.0f}", f"{mat.moq:.0f}", f"{mat.mindel:.0f}",
            f"{mat.mult:.0f}", f"{s.planned_order_qty:.0f}",
            f"{judge['moq_bind_count']}", f"{judge['mindel_bind_count']}",
            clause,
            f"{judge['moq_lift_amt']:,.0f}", f"{judge['mindel_lift_amt']:,.0f}",
            f"{carry_amt:,.0f}", level,
        ])
        if level == "重点交涉":
            highlight2.add(idx)

    if rows2:
        _add_table(doc, headers2, rows2, widths2, highlight2, align2)
        _add_body(doc,
                  "两项条款分别判定、分别列示，不得合并为单一门槛。"
                  "MOQ卡批数 = MOQ > 单批缺口的批次数；最小送货卡批数同理。"
                  "卡点条款列标注实际卡住的条款（MOQ卡／最小送货量卡／两者均卡）。"
                  "浅色标注行为重点交涉。", size=10.5, color=_C_GRAY)
    else:
        _add_body(doc, "本期无 MOQ/最小送货量偏离物料，0 项异常，仅作核查留痕。", size=10.5, color=_C_GRAY)

    # ── 第三章｜库存偏大与呆滞风险 ──
    _add_heading(doc, "第三章｜库存偏大与呆滞风险", 15, _C_DARK_BLUE)

    headers3 = ["物料号", "品名规格", "当前库存", "净需求", "期末结余", "结余金额(元)", "单位", "风险说明"]
    widths3 = [2.2, 4.5, 2.5, 2.0, 2.2, 2.8, 1.5, 7.6]
    align3 = {2: "right", 3: "right", 4: "right", 5: "right"}

    carry_items = []
    carry_ratio_min = params["carry_ratio_min"]
    carry_amount_min = params["carry_amount_min"]
    for s in summaries:
        mat = mat_lookup.get(s.material_id)
        if not mat or s.carry_end <= 0:
            continue
        carry_amt = s.carry_end * mat.unit_price
        carry_ratio = s.carry_end / s.net_demand if s.net_demand > 0 else 0.0
        if _is_slow_moving(s.carry_end, s.net_demand, carry_amt, params):
            carry_items.append((s, mat, carry_amt, carry_ratio))
    carry_items.sort(key=lambda x: -x[2])

    rows3 = []
    for s, mat, carry_amt, carry_ratio in carry_items:
        inv = inv_lookup.get(s.material_id)
        on_hand = inv.on_hand if inv else 0
        rows3.append([
            s.material_id, s.material_name, f"{on_hand:.0f}",
            f"{s.net_demand:.0f}", f"{s.carry_end:.0f}", f"{carry_amt:,.0f}",
            mat.unit, f"期末结余占本期净需求 {carry_ratio * 100:.1f}%（{carry_amt:,.0f} 元），"
                      f"须结转下期期初可用并评估消化能力，否则下期重复申购形成呆滞",
        ])

    if rows3:
        _add_table(doc, headers3, rows3, widths3, align_map=align3)
        _add_body(doc,
                  f"按结余金额降序排列；仅列期末结余占本期净需求 ≥ {carry_ratio_min * 100:.0f}% "
                  f"或结余金额 ≥ {carry_amount_min:,.0f} 元的物料（共 {len(rows3)} 种）。"
                  f"低于上述门槛的结余属批量倍数取整尾差，在下期期初自动抵扣，不列为呆滞风险。",
                  size=10.5, color=_C_GRAY)
    else:
        _add_body(doc, "本期无期末结余呆滞物料，0 项异常，仅作核查留痕。", size=10.5, color=_C_GRAY)

    # ── 第四章｜交涉建议与动作清单 ──
    _add_heading(doc, "第四章｜交涉建议与动作清单", 15, _C_DARK_BLUE)

    _add_body(doc, "① 谈 MOQ（下单门槛）：按实际单批缺口协商降低 MOQ、或按季度框架锁定浮动 MOQ、或首笔豁免。",
              size=10.5)
    _add_body(doc, "② 谈最小送货量（收货下限）：协商按实际需求拆批送货、允许多批次拼车/寄售补货、或下调单次最小送货量。",
              size=10.5)
    # 谈判纪律属动作提示，不是风险，按常规正文处理
    _add_body(doc, "两项须同时写入供应商协议；仅谈成一项，另一项仍会卡住采购。",
              size=10.5)
    _add_body(doc, "③ 送货批量倍数属标准化包装，走计划合并或规格优化，不向供应商提 MOQ 交涉。",
              size=10.5, color=_C_GRAY)

    # 真正需要标红的风险：① 双轨卡点造成的首笔大额交付；② 结余资金占压
    if negotiation_items:
        lift_rank = []
        for s, mat, j, carry_amt, level, clause in negotiation_items:
            lq, gap, threshold = _max_single_batch_lift(s.material_id, details, mat)
            if lq > 0:
                lift_rank.append((lq, gap, threshold, s.material_id, s.material_name, clause))
        lift_rank.sort(key=lambda x: -x[0])
        if lift_rank:
            lq, gap, threshold, mid, mname, clause = lift_rank[0]
            _add_body(doc,
                      f"风险一｜首笔大额卡点交付：{mid}（{mname}）属{clause}，单批缺口 {gap:,.0f} 件，"
                      f"受 MOQ／最小送货量较严者 {threshold:,.0f} 件约束，单批被迫多采 {lq:,.0f} 件；"
                      f"供应商一次性交付能力不足或首批延误，将导致同一采购单覆盖的多个后续需求日同时缺料。",
                      size=10.5, bold=True, color=_C_RED)

        by_carry = sorted(negotiation_items, key=lambda x: -x[3])
        top2_amt = sum(x[3] for x in by_carry[:2])
        share = top2_amt / total_carry * 100 if total_carry > 0 else 0
        top2_desc = "、".join(f"{x[0].material_id}（{x[3]:,.0f} 元）" for x in by_carry[:2])
        _add_body(doc,
                  f"风险二｜资金占压：交涉清单期末结余合计 {total_carry:,.0f} 元，"
                  f"其中 {top2_desc} 两项合计 {top2_amt:,.0f} 元、占 {share:.1f}%；"
                  f"须在 ERP 中结转下期期初可用库存并评估消化能力，否则下期重复申购形成呆滞。",
                  size=10.5, bold=True, color=_C_RED)
    else:
        _add_body(doc, "本期无交涉风险。", size=10.5, color=_C_GRAY)

    # ── 第五章｜口径自检与全量核查结论 ──
    _add_heading(doc, "第五章｜口径自检与全量核查结论", 15, _C_DARK_BLUE)

    from core import mrp_engine
    verify = mrp_engine.verify_mrp(result)

    checks = [
        ("净需求等式：净需求 = 毛需求 − 可用库存 − 在途/在制", len(verify.get("净需求等式", []))),
        ("结余平衡：期初结余 + 本批采购 − 本批净需求 = 期末结余", len(verify.get("结余平衡", []))),
        ("抵扣合法性：上批结余抵扣 ≤ 期初结余、缺口 ≥ 0、期末结余 ≥ 0", len(verify.get("抵扣合法性", []))),
        ("逐期供给覆盖：累计采购 − 累计净需求 = 期末结余 ≥ 0", len(verify.get("逐期供给覆盖", []))),
    ]
    for name, cnt in checks:
        _add_body(doc, f"{name}：异常 {cnt} 行（应为 0）", size=10.5)

    from ui.export_report import _compute_old_algorithm, _summary_sug
    old_data = _compute_old_algorithm(result, inventory)
    corrected = sum(1 for mid in old_data if old_data[mid]["old_sug"] > _summary_sug(result, mid))
    total = len(summaries)
    _add_body(doc, f"全量扫描结论：{corrected} 种已修正，{total - corrected} 种无重复触发（结余真实耗尽/无跨期问题）。",
              size=10.5)

    _add_body(doc, "待确认假设：损耗率=0；安全库存=0；在途全额抵扣按首期前到齐；WIP=0；"
              "替代料未定义不顶替；需求日期=计划开工日期；批量滚存与列示解耦；提前期按自然日。",
              size=10.5, color=_C_GRAY)

    doc.core_properties.author = AUTHOR
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc.save(path)
    return path
